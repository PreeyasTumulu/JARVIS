package io.github.preeyastumulu.jarvis.phone

import android.app.ActivityManager
import android.app.DownloadManager
import android.content.Context
import android.net.Uri
import android.os.Build
import com.google.ai.edge.litertlm.Backend
import com.google.ai.edge.litertlm.Contents
import com.google.ai.edge.litertlm.Conversation
import com.google.ai.edge.litertlm.ConversationConfig
import com.google.ai.edge.litertlm.Engine
import com.google.ai.edge.litertlm.EngineConfig
import com.google.ai.edge.litertlm.SamplerConfig
import io.github.preeyastumulu.jarvis.core.Brain
import io.github.preeyastumulu.jarvis.core.BrainError
import io.github.preeyastumulu.jarvis.core.sha256
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/** The file of the phone's own model. Android's download manager fetches it, over Wi-Fi only, and
 *  goes on after a break. It is used only when its checksum is right. */
class OwnFile(private val context: Context, private val store: Store) {
    enum class State { NONE, COMING, CHECKING, READY }

    data class Now(val state: State, val words: String)

    private val manager = context.getSystemService(DownloadManager::class.java)
    val file: File? get() = context.getExternalFilesDir(null)?.let { File(it, NAME) }
    private val part: File? get() = context.getExternalFilesDir(null)?.let { File(it, PART) }
    val isReady: Boolean get() = file?.length() == SIZE // it gets this name only after the check

    /** Why this phone can't have it, or null. */
    fun problem(): String? {
        val memory = ActivityManager.MemoryInfo().also { context.getSystemService(ActivityManager::class.java).getMemoryInfo(it) }.totalMem
        val free = context.getExternalFilesDir(null)?.usableSpace ?: return "This phone's storage is not there now."
        return when {
            Build.SUPPORTED_64_BIT_ABIS.isEmpty() -> "It needs a 64-bit phone, and this one isn't."
            memory < MEMORY -> "It needs a phone with 6 GB of memory. This one has ${gigabytes(memory)}."
            free < SIZE + SPARE -> "It needs ${gigabytes(SIZE + SPARE)} of free space. This phone has ${gigabytes(free)}."
            else -> null
        }
    }

    fun fetch() {
        part?.delete()
        store.trouble = ""
        store.download = manager.enqueue(
            DownloadManager.Request(Uri.parse(ADDRESS))
                .setTitle("The phone's own model for Jarvis")
                .setAllowedOverMetered(false)
                .setAllowedOverRoaming(false)
                .setDestinationInExternalFilesDir(context, null, PART),
        )
    }

    fun remove() {
        if (store.download != 0L) manager.remove(store.download)
        store.download = 0
        store.trouble = ""
        part?.delete()
        file?.delete()
    }

    /** How far it is. A finished download is checked from here, once. */
    fun now(): Now {
        if (isReady) return Now(State.READY, "This phone has its own model. It answers when nothing else can be reached.")
        if (store.download == 0L) return Now(State.NONE, store.trouble)
        manager.query(DownloadManager.Query().setFilterById(store.download)).use { row ->
            if (row == null || !row.moveToFirst()) return ended("") // stopped in Android's own list
            fun number(column: String) = row.getLong(row.getColumnIndexOrThrow(column))
            val come = number(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR)
            return when (number(DownloadManager.COLUMN_STATUS).toInt()) {
                DownloadManager.STATUS_SUCCESSFUL -> {
                    check()
                    Now(State.CHECKING, "All of it is here. Checking that it is the right one...")
                }
                DownloadManager.STATUS_FAILED -> ended("The download stopped (reason ${number(DownloadManager.COLUMN_REASON)}). Try again.")
                DownloadManager.STATUS_RUNNING -> Now(State.COMING, "Coming: ${come * 100 / SIZE} percent of 2.5 GB.")
                else -> Now(State.COMING, "Waiting for Wi-Fi. ${come * 100 / SIZE} percent of 2.5 GB is here.")
            }
        }
    }

    private fun ended(why: String): Now {
        remove()
        store.trouble = why
        return Now(State.NONE, why)
    }

    private fun check() {
        if (!checking.compareAndSet(false, true)) return
        Thread({
            try {
                val come = part
                val target = file
                if (come == null || target == null || sha256(come) != SHA256 || !come.renameTo(target)) {
                    ended("What came was not the right file, so I removed it. Try again.")
                } else {
                    manager.remove(store.download) // takes it off Android's list; the file has its new name
                    store.download = 0
                }
            } catch (e: java.io.IOException) {
                ended("I couldn't read what came: ${e.message}. Try again.")
            } finally {
                checking.set(false)
            }
        }, "jarvis-check").start()
    }

    companion object {
        // One exact version, so that nobody can change what runs here after the fact.
        private const val ADDRESS = "https://huggingface.co/litert-community/gemma-4-E2B-it-litert-lm/resolve/" +
            "c6a1202a829ddd234650c1adaebfa7215c935c8b/gemma-4-E2B-it.litertlm"
        private const val SHA256 = "3bbd6af6e175fec302cf1a0ebbbf13a0dd15a446215e20abec980042d9f27415"
        private const val NAME = "gemma-4-E2B-it.litertlm"
        private const val PART = "$NAME.part"
        const val SIZE = 2_481_831_936L
        private const val SPARE = 500_000_000L
        private const val MEMORY = 5_000_000_000L // what Android reports on a phone sold with 6 GB
        private val checking = AtomicBoolean()

        private fun gigabytes(bytes: Long) = "%.1f GB".format(bytes / 1e9)
    }
}

/** Gemma on the phone's own processor. It takes about 2 GB of memory, so it goes when it is idle. */
class OwnModel(private val file: File, private val cache: File) : Brain {
    private var engine: Engine? = null
    private var leaving: ScheduledFuture<*>? = null
    private val clock = Executors.newSingleThreadScheduledExecutor { Thread(it, "jarvis-own-model").apply { isDaemon = true } }

    @Volatile
    private var talking: Conversation? = null

    @Synchronized
    override fun reply(system: String, user: String): String {
        leaving?.cancel(false)
        try {
            val now = ConversationConfig(
                systemInstruction = Contents.of(system),
                samplerConfig = SamplerConfig(topK = 10, topP = 0.95, temperature = 0.1),
            )
            return ready().createConversation(now).use {
                talking = it
                it.sendMessage(user).toString()
            }
        } catch (e: RuntimeException) {
            throw BrainError("The phone's own model stopped: ${e.message}")
        } catch (e: LinkageError) {
            throw BrainError("The phone's own model doesn't run on this phone.")
        } finally {
            talking = null
            leaving = clock.schedule(::close, IDLE_MINUTES, TimeUnit.MINUTES)
        }
    }

    private fun ready(): Engine = engine ?: run {
        // ponytail: the processor only. The graphics chip is faster on some phones and crashes on others.
        val made = Engine(EngineConfig(modelPath = file.path, backend = Backend.CPU(), cacheDir = cache.path))
        try {
            made.initialize()
        } catch (e: RuntimeException) {
            made.close()
            throw e
        }
        made.also { engine = it }
    }

    /** You pressed stop: what it was writing is no longer wanted. */
    fun stop() {
        talking?.cancelProcess()
    }

    @Synchronized
    fun close() {
        engine?.close()
        engine = null
    }

    private companion object {
        const val IDLE_MINUTES = 3L
    }
}
