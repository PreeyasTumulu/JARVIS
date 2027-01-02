package io.github.preeyastumulu.jarvis

import android.accessibilityservice.AccessibilityService
import android.content.Intent
import io.github.preeyastumulu.jarvis.phone.Store
import io.github.preeyastumulu.jarvis.ui.MainActivity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * The app on a phone, with a PC beside it: scripts/phone_check.py starts this and plays the PC,
 * with the server that the real one runs.
 */
class OnAPhoneTest : PhoneTest() {
    /** With its own model and in airplane mode. The download is the real one, 2.5 GB. */
    @Test
    fun alone() {
        val notes = ArrayList<String>()
        fun <T : Any> timed(what: String, seconds: Int, look: () -> T?): T {
            val began = System.currentTimeMillis()
            return wait(what, seconds, look).also { notes += "$what after ${(System.currentTimeMillis() - began) / 1000.0} s: $it" }
        }
        try {
            start()
            press("Get the model (2.5 GB)")
            timed("the first part", 60) { words().firstOrNull { it.startsWith("Coming: ") || it.contains("is here") } }
            picture("1-coming")
            timed("the model", 900) { words().firstOrNull { it.startsWith("This phone has its own model") } }
            picture("2-ready")
            turnOn()
            shell("cmd connectivity airplane-mode enable")
            Thread.sleep(3000)
            notes += "airplane mode: ${shell("cmd connectivity airplane-mode").trim()}"

            say("open Settings")
            timed("Settings", 20) { if (ui.windows.any { it.root?.packageName == "com.android.settings" }) "open" else null }
            home()
            Thread.sleep(2000)
            say("what is the capital of France")
            timed("the first answer", 240) { words().firstOrNull { it.contains("Paris") } }
            picture("3-answer")
            say("how many legs does a spider have")
            timed("the second answer", 120) { words().firstOrNull { Regex("(?i)\\b(?:8|eight)\\b").containsMatchIn(it) } }
            say("where do I live")
            timed("what it does not know", 20) { words().firstOrNull { it.startsWith("Only your PC") } }

            // What a model this small makes of a task is written down, not required.
            say("open Settings and tell me which Android version this phone has")
            Thread.sleep(1000)
            val end = System.currentTimeMillis() + 400_000
            val seen = LinkedHashSet<String>()
            while (System.currentTimeMillis() < end && words().any { it == "Stop" }) {
                seen += words().filter { it.startsWith("open ") || it.startsWith("tap ") || it.startsWith("scroll ") }
                Thread.sleep(300)
            }
            Thread.sleep(500)
            val last = words()
            notes += "a task: $seen; on the screen at the end: ${last.take(12)}"
            picture("4-task")
            // Nobody touches this phone. Its own taps once counted as yours.
            assertTrue(last.toString(), last.none { it.startsWith("You touched") })
        } finally {
            shell("cmd connectivity airplane-mode disable")
            File(app.getExternalFilesDir(null), "alone.txt").writeText(notes.joinToString("\n"))
        }
    }

    @Test
    fun linkedAndUsed() {
        val page = start()
        picture("1-start")

        press("Link with your PC")
        wait("the camera") { words().firstOrNull { it.contains("point the camera") } }
        picture("2-camera")
        ui.performGlobalAction(AccessibilityService.GLOBAL_ACTION_BACK)
        wait("the app again") { words().firstOrNull { it == "Link with your PC" } }

        // What the camera gives back when it has read the code.
        instrumentation.runOnMainSync { page.invited(code) }
        wait("the question") { words().firstOrNull { it.startsWith("Link with") && it.endsWith("?") } }
        assertNull(Store(app).link) // not before your yes
        picture("3-question")
        press("Link")
        val link = wait("the link") { Store(app).link }
        wait("its answer") { words().firstOrNull { it.contains("answers. Questions go there") } }
        picture("4-linked")

        turnOn()

        say("what is twelve times twelve")
        wait("the PC's answer") { words().firstOrNull { it.contains("144") } }
        picture("5-question")

        say("show me how much storage is left")
        wait("the end of the task", 60) { words().firstOrNull { it.contains("Here is your storage") } }
        picture("6-task")
        assertTrue(ui.windows.any { it.root?.packageName == "com.android.settings" })

        // That task had a tap in it, which must not count as yours. A real finger has to: the
        // script on the PC touches the glass of the emulator once it sees this task.
        say("wait for my finger")
        wait("the stop at your touch", 60) { words().firstOrNull { it.startsWith("You touched the screen") } }
        picture("7-touched")

        say("volume 30")
        say("go home")
        wait("the home screen") { ui.windows.firstOrNull { it.isActive && it.root?.packageName?.contains("launcher") == true } }

        instrumentation.runOnMainSync { page.startActivity(Intent(page, MainActivity::class.java)) }
        press("End the link")
        wait("the end of the link") { if (Store(app).link == null) true else null }
        assertEquals(1, link.hosts.distinct().count { it == "10.0.2.2" })
    }
}
