package io.github.preeyastumulu.jarvis.core

import java.io.File
import java.security.MessageDigest

/** What the phone's own small model is asked, and what it is not trusted with. */
object Alone {
    val RULES = """
        You are Jarvis, a voice assistant on the user's phone. You can't look anything up now.
        Answer from what you know, in one or two short spoken sentences, without lists or markup.
        If you are not sure, or the answer changes over time, say that you don't know.
    """.trimIndent()

    private val yours = Regex(
        "^(?:remember|forget)\\b|\\b(?:my|mine|our)\\b|" +
            "^(?:when |where |who |what )?(?:do|did|have|had|am|was|will|are|were) (?:i|we)\\b",
    )
    private val fresh = Regex(
        "\\b(?:weather|rain|news|latest|scores?|prices?|traffic|open now|today|tonight|tomorrow|yesterday|right now|currently|this (?:week|month|year))\\b",
    )

    /** Why it must not answer this, or null. A small model would make something up. */
    fun cannot(said: String): String? {
        val low = said.lowercase()
        return when {
            yours.containsMatchIn(low) -> "Only your PC knows that, and I can't reach it now."
            fresh.containsMatchIn(low) -> "I can't look that up without your PC. Say \"search for\" and what you want, and I open the web."
            else -> null
        }
    }
}

/** The first brain, and your phone's own when that one can't be reached. */
class Backup(private val first: Brain, private val own: Brain, private val away: () -> Boolean = { false }) : Brain {
    private var gone = false

    override fun reply(system: String, user: String): String {
        if (!gone && !away()) {
            try {
                return first.reply(system, user)
            } catch (_: Unreachable) {
                gone = true // for the rest of this task
            }
        }
        return own.reply(system, user)
    }
}

fun sha256(file: File): String {
    val digest = MessageDigest.getInstance("SHA-256")
    file.inputStream().use { input ->
        val some = ByteArray(1 shl 20)
        while (true) {
            val count = input.read(some)
            if (count < 0) break
            digest.update(some, 0, count)
        }
    }
    return digest.digest().joinToString("") { "%02x".format(it) }
}
