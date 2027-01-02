package io.github.preeyastumulu.jarvis

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.AccessibilityServiceInfo
import android.app.UiAutomation
import android.content.Intent
import android.graphics.Bitmap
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

    private fun remember() {
        val card = drawn().mapNotNull { it.text?.toString() }.filter { it !in listOf("Stop", "Yes", "No") }.joinToString(": ").take(160)
        if (card.isNotEmpty() && card != cards.lastOrNull()) cards += card
    }

    protected fun <T : Any> wait(what: String, seconds: Int = 20, look: () -> T?): T {
        val end = System.currentTimeMillis() + seconds * 1000
        do {
            look()?.let { return it }
            remember()
            // The emulator is slow, and Android offers to close whatever did not answer in time.
            seen().firstOrNull { it.isClickable && it.text?.toString() == "Wait" }?.performAction(AccessibilityNodeInfo.ACTION_CLICK)
            Thread.sleep(200)
        } while (System.currentTimeMillis() < end)
        picture("failed-" + doing.filter { it.isLetterOrDigit() || it == ' ' }.replace(' ', '-'))
        throw AssertionError("$what did not happen. On the screen: ${words().take(12)}. Jarvis's card before: ${cards.takeLast(5)}")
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

    protected fun say(text: String) = instrumentation.runOnMainSync { JarvisService.running!!.command(text) }

    protected fun home() = ui.performGlobalAction(AccessibilityService.GLOBAL_ACTION_HOME)

    protected fun open(): MainActivity {
        val page = instrumentation.startActivitySync(
            Intent(app, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        ) as MainActivity
        wait("the app", 60) { words().firstOrNull { it == "Link with your PC" } }
        return page
    }

    /** Jarvis's own page, whatever was there before. From outside, as your finger does it: a page
     *  that lies below other apps may not bring itself to the front. */
    protected fun front(): MainActivity {
        shell("am start -n ${app.packageName}/${MainActivity::class.java.name}")
        return wait("Jarvis's page", 60) {
            var page: MainActivity? = null
            instrumentation.runOnMainSync {
                page = ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED).filterIsInstance<MainActivity>().firstOrNull()
            }
            page
        }
    }

    protected fun start(): MainActivity {
        for (one in listOf("CAMERA", "RECORD_AUDIO", "READ_CONTACTS")) shell("pm grant ${app.packageName} android.permission.$one")
        return open()
    }

    protected fun turnOn() {
        shell("settings put secure enabled_accessibility_services ${app.packageName}/${app.packageName}.phone.JarvisService")
        shell("settings put secure accessibility_enabled 1")
        wait("the service", 60) { JarvisService.running }
        home()
    }

    /** What the camera gives back when it has read the code, and your yes. */
    protected fun link(page: MainActivity) {
        instrumentation.runOnMainSync { page.invited(code) }
        wait("the question") { words().firstOrNull { it.startsWith("Link with") && it.endsWith("?") } }
        press("Link")
        wait("the link") { Store(app).link }
        wait("its answer") { words().firstOrNull { it.contains("answers. Questions go there") } }
    }
}
