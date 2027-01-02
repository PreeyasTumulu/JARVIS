package io.github.preeyastumulu.jarvis

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.AccessibilityServiceInfo
import android.app.UiAutomation
import android.content.Intent
import android.graphics.Bitmap
import android.os.Looper
import android.os.ParcelFileDescriptor
import android.util.Base64
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import io.github.preeyastumulu.jarvis.phone.JarvisService
import io.github.preeyastumulu.jarvis.phone.Store
import io.github.preeyastumulu.jarvis.ui.MainActivity
import java.io.File
import java.util.concurrent.CopyOnWriteArrayList

/** What a test on a phone needs: to look at the screen, to press, and to talk to Jarvis. */
abstract class PhoneTest {
    protected val instrumentation = InstrumentationRegistry.getInstrumentation()
    protected val app = instrumentation.targetContext

    /** What the PC's code says, from scripts/phone_check.py. */
    protected val code get() = String(Base64.decode(InstrumentationRegistry.getArguments().getString("code"), Base64.URL_SAFE))

    // Without this flag Android turns every accessibility service off while a test looks at the screen.
    protected val ui = instrumentation.getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES).apply {
        serviceInfo = serviceInfo.apply { flags = flags or AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS }
    }

    protected fun shell(command: String) =
        ParcelFileDescriptor.AutoCloseInputStream(ui.executeShellCommand(command)).use { String(it.readBytes()) }

    private fun nodes(from: AccessibilityNodeInfo?): List<AccessibilityNodeInfo> =
        if (from == null) emptyList() else listOf(from) + (0 until from.childCount).flatMap { nodes(from.getChild(it)) }

    protected fun seen() = ui.windows.flatMap { nodes(it.root) }

    /** Jarvis's orb and card. */
    protected fun drawn() = ui.windows.filter { it.type == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY }.flatMap { nodes(it.root) }

    protected fun words() = seen().mapNotNull { it.text?.toString() }

    /** What is being tried now, for the name of the picture when it fails. */
    protected var doing = ""

    /** Everything that was on Jarvis's card, in order: it tells what went wrong long before. */
    protected val cards = ArrayList<String>()

    /** How many cards there were when you spoke last. */
    private var before = 0

    private class Said(val text: String, val at: Long)

    /** What Jarvis said since you spoke, as the app itself tells it. */
    private val said = CopyOnWriteArrayList<Said>()

    init {
        JarvisService.told = { said += Said(it, System.currentTimeMillis()) }
    }

    private fun remember() {
        val card = drawn().mapNotNull { it.text?.toString() }.filter { it !in listOf("Stop", "Yes", "No") }.joinToString(": ")
        if (card.isNotEmpty() && card != cards.lastOrNull()) cards += card
    }

    /** What Jarvis says or said since you spoke: a short answer can come and go between two looks. */
    protected fun answers() = drawn().mapNotNull { it.text?.toString() } + cards.drop(before).map { it.substringAfter(": ") }

    /** What was said, but not seen: while a big app starts, a slow phone shows a test nothing for longer
     *  than a card stays. */
    protected fun unseen() = said.filter { System.currentTimeMillis() - it.at > 6000 }.map { it.text }

    /** What keeps the app from answering, or nothing when it waits for you. */
    private fun busy(): String {
        val at = Looper.getMainLooper().thread.stackTrace
        return if (at.isEmpty() || at[0].methodName == "nativePollOnce") "" else " Jarvis is busy with: ${at.take(14).joinToString(" < ")}"
    }

    protected fun <T : Any> wait(what: String, seconds: Int = 20, look: () -> T?): T {
        val began = System.currentTimeMillis()
        var looked = began
        do {
            look()?.let { return it }
            remember()
            // The emulator is slow, and Android offers to close whatever did not answer in time. Not at
            // once: to read an app that is just starting takes seconds, and a card is gone by then.
            if (System.currentTimeMillis() - looked > 5000) {
                seen().firstOrNull { it.isClickable && it.text?.toString() == "Wait" }?.performAction(AccessibilityNodeInfo.ACTION_CLICK)
                looked = System.currentTimeMillis()
            }
            Thread.sleep(100)
        } while (System.currentTimeMillis() < began + seconds * 1000)
        picture("failed-" + doing.filter { it.isLetterOrDigit() || it == ' ' }.replace(' ', '-'))
        throw AssertionError("$what did not happen. On the screen: ${words().take(12).map { it.take(40) }}. Jarvis's card before: ${cards.takeLast(6).map { it.take(120) }}. It said: ${said.map { it.text.take(60) }}${busy()}")
    }

    protected fun press(label: String) = wait("a button \"$label\"") {
        seen().firstOrNull { it.isClickable && it.text?.toString().equals(label, ignoreCase = true) }
    }.performAction(AccessibilityNodeInfo.ACTION_CLICK)

    protected fun picture(name: String) {
        Thread.sleep(1000) // let it settle
        val shot = ui.takeScreenshot() ?: return
        val small = Bitmap.createScaledBitmap(shot, 480, 480 * shot.height / shot.width, true)
        File(app.getExternalFilesDir(null), "$name.jpg").outputStream().use { small.compress(Bitmap.CompressFormat.JPEG, 85, it) }
    }

    protected fun say(text: String) {
        before = cards.size
        said.clear()
        instrumentation.runOnMainSync { JarvisService.running!!.command(text) }
    }

    protected fun home() = ui.performGlobalAction(AccessibilityService.GLOBAL_ACTION_HOME)

    protected fun open(): MainActivity {
        val page = instrumentation.startActivitySync(
            Intent(app, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        ) as MainActivity
        wait("the app", 60) { words().firstOrNull { it == "Link with your PC" } }
        return page
    }

    /** Jarvis's own page, whatever was there before. From outside, as your finger does it: a page
     *  that lies below other apps may not bring itself to the front. More than once, because what was
     *  asked for before may still be on its way and cover it. */
    protected fun front(): MainActivity {
        var asked = 0L
        return wait("Jarvis's page", 60) {
            if (System.currentTimeMillis() - asked > 8000) {
                ask()
                asked = System.currentTimeMillis()
            }
            var page: MainActivity? = null
            instrumentation.runOnMainSync {
                page = ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED).filterIsInstance<MainActivity>().firstOrNull()
            }
            page
        }
    }

    private fun ask() = shell("am start -n ${app.packageName}/${MainActivity::class.java.name}")

    protected fun start(): MainActivity {
        for (one in listOf("CAMERA", "RECORD_AUDIO", "READ_CONTACTS")) shell("pm grant ${app.packageName} android.permission.$one")
        return open()
    }

    /** Off first, as you would do it: a test that begins or ends kills the app, and Android does not
     *  bind a service again that it saw die. Android 10 now and then needs it twice. */
    protected fun turnOn() {
        var asked = 0L
        wait("the service", 120) {
            if (System.currentTimeMillis() - asked > 30_000) {
                shell("settings delete secure enabled_accessibility_services")
                Thread.sleep(2000)
                shell("settings put secure enabled_accessibility_services ${app.packageName}/${app.packageName}.phone.JarvisService")
                shell("settings put secure accessibility_enabled 1")
                asked = System.currentTimeMillis()
            }
            JarvisService.running
        }
        home()
    }

    /** What the camera gives back when it has read the code, and your yes. */
    protected fun link(page: MainActivity) {
        instrumentation.runOnMainSync { page.invited(code) }
        var asked = System.currentTimeMillis()
        wait("the question", 60) {
            if (System.currentTimeMillis() - asked > 8000) { // the home screen came late and covers it
                ask()
                asked = System.currentTimeMillis()
            }
            words().firstOrNull { it.startsWith("Link with") && it.endsWith("?") }
        }
        press("Link")
        wait("the link") { Store(app).link }
        wait("its answer") { words().firstOrNull { it.contains("answers. Questions go there") } }
    }
}
