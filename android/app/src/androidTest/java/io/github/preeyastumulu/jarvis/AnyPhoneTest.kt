package io.github.preeyastumulu.jarvis

import android.app.UiAutomation
import android.content.Intent
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.view.accessibility.AccessibilityNodeInfo
import io.github.preeyastumulu.jarvis.phone.JarvisService
import io.github.preeyastumulu.jarvis.phone.Store
import io.github.preeyastumulu.jarvis.ui.MainActivity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * What must work on every Android from 8 on, in awkward places too: nothing allowed yet, no PC,
 * large letters, sideways, a small screen, and a PC that stops answering. scripts/phone_check.py
 * runs it with --everywhere and plays the PC.
 */
class AnyPhoneTest : PhoneTest() {
    private val notes = ArrayList<String>()

    private fun reply(pattern: String, seconds: Int = 20) =
        wait("a reply like \"$pattern\"", seconds) { drawn().mapNotNull { it.text?.toString() }.firstOrNull { Regex(pattern).containsMatchIn(it) } }

    private fun saying(text: String, pattern: String, seconds: Int = 20): String {
        val began = System.currentTimeMillis()
        say(text)
        val heard = reply(pattern, seconds)
        notes += "$text: ${heard.replace('\n', ' ').take(90)} (${System.currentTimeMillis() - began} ms)"
        return heard
    }

    private fun inFront(packageName: String) = ui.windows.any { it.isActive && it.root?.packageName?.contains(packageName) == true }

    private fun write(into: String, text: String) = wait("the field \"$into\"") {
        seen().firstOrNull { it.isEditable && it.hintText?.toString() == into }
    }.performAction(
        AccessibilityNodeInfo.ACTION_SET_TEXT,
        Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text) },
    )

    private fun box(node: AccessibilityNodeInfo) = Rect().also(node::getBoundsInScreen)

    /** Jarvis asks before it sends: all of the message can be read, and both buttons can be reached. */
    private fun asked(how: String, message: String) {
        say("tell Ravi in Try Chat that $message")
        val question = wait("the question ($how)", 90) { drawn().firstOrNull { it.text?.contains("\"Send\" in Try Chat?") == true } }
        picture(how.replace(' ', '-'))
        assertTrue("$how: ${question.text}", question.text.contains(message))
        val screen = ui.takeScreenshot()!!.let { Rect(0, 0, it.width, it.height) }
        val least = (47 * app.resources.displayMetrics.density).toInt()
        for (name in listOf("Yes", "No")) {
            val button = drawn().first { it.text?.toString() == name }
            val place = box(button)
            assertTrue("$how: $name is at $place on $screen", screen.contains(place) && place.height() >= least && button.isVisibleToUser)
        }
        // What does not fit can be scrolled to.
        val page = drawn().firstOrNull { it.isScrollable }
        notes += "$how: words ${box(question)}, ${if (page == null) "all in view" else "scrolls in ${box(page)}"}, screen $screen"
        val orb = box(drawn().first { it.contentDescription?.startsWith("Jarvis. Tap") == true })
        assertTrue("$how: the orb is at $orb on $screen", screen.contains(orb))
    }

    private fun chat() = words().firstOrNull { it.startsWith("Ravi") }.orEmpty()

    @Test
    fun everywhere() {
        try {
            val page = nothingAllowed()
            turnOn()
            noPc()
            everyday()
            goingPlaces()
            instrumentation.runOnMainSync { page.startActivity(Intent(page, MainActivity::class.java)) }
            link(page)
            home()
            sending()
            awkwardScreens()
            aPcInTrouble()
        } finally {
            ui.setRotation(UiAutomation.ROTATION_UNFREEZE)
            File(app.getExternalFilesDir(null), "everywhere.txt").writeText(notes.joinToString("\n"))
        }
    }

    /** The first start: nothing is on, and the app says what to do. */
    private fun nothingAllowed(): MainActivity {
        val page = open()
        wait("the first step") { words().firstOrNull { it == "1. Turn on Jarvis in Accessibility" } }
        assertTrue(words().contains("2. Allow the microphone"))
        picture("1-first")
        write("What should I do?", "open Settings")
        press("Go")
        wait("why it does nothing yet") { words().firstOrNull { it == "What this allows" } }
        press("Not now")
        return page
    }

    private fun noPc() {
        saying("what is the capital of France", "^Link your PC in the Jarvis app first\\.$")
        // The way of a screen reader: a click that is no touch.
        drawn().first { it.contentDescription?.startsWith("Jarvis. Tap") == true }.performAction(AccessibilityNodeInfo.ACTION_CLICK)
        reply("^Allow the microphone in the Jarvis app first")
        saying("open my last photo and send it to Ravi", "^Link your PC")
    }

    private fun everyday() {
        val none = "|^There is no app on this phone for that"
        for ((said, pattern) in listOf(
            "What time is it?" to "^It's \\d+:\\d\\d [AP]M",
            "what day is it" to "^It's \\w+day, \\d",
            "what's my battery" to "^Your phone is at \\d+ percent",
            "volume 30" to "^Volume at 30 percent",
            "volume up" to "^Volume at (?!30)\\d+ percent",
            "mute" to "^Muted",
            "unmute" to "^The sound is on",
            "turn on the torch" to "^The torch is on|^This phone has no torch",
            "torch off" to "^The torch is off|^This phone has no torch",
            "set a timer" to "^For how long",
            "Set a 10-minute timer." to "^Timer set for 10 minutes$none",
            "wake me up at half past six" to "^Alarm set for 6:30 AM$none",
            "call Amma" to "^Allow contacts",
            "call 12345" to "^Press call$none",
            "search for lofi music" to "^Here is what I found$none",
            "navigate to the station" to "^Here is the way$none",
            "open the moon base" to "^I couldn't find an app called",
        )) saying(said, pattern)
        picture("2-everyday")
        assertTrue("it is still on", JarvisService.running != null)
    }

    private fun goingPlaces() {
        say("go home")
        wait("the home screen") { if (inFront("launcher")) true else null }
        var began = System.currentTimeMillis()
        say("open Settings")
        wait("Settings") { if (inFront("com.android.settings")) true else null }
        notes += "open Settings: there after ${System.currentTimeMillis() - began} ms"
        say("go back")
        say("show notifications")
        wait("the notifications") { if (ui.windows.any { it.root?.packageName == "com.android.systemui" && box(it.root).height() > 600 }) true else null }
        say("go back")
        say("recent apps")
        Thread.sleep(1500)
        say("go home")
        wait("the home screen again") { if (inFront("launcher")) true else null }
        saying("take a screenshot", if (Build.VERSION.SDK_INT >= 28) "^Got it" else "^This Android version doesn't")
        began = System.currentTimeMillis()
        say("lock the phone")
        if (Build.VERSION.SDK_INT >= 28) {
            val power = app.getSystemService(PowerManager::class.java)
            wait("the lock") { if (power.isInteractive) null else true }
            notes += "lock the phone: dark after ${System.currentTimeMillis() - began} ms"
            shell("input keyevent KEYCODE_WAKEUP")
            shell("wm dismiss-keyguard")
            wait("the light") { if (power.isInteractive) true else null }
        }
        home()
    }

    private fun sending() {
        asked("3 a short message", "I'm running late")
        assertFalse(chat(), chat().contains("running late")) // not before your yes
        Thread.sleep(800) // the buttons wait a moment, so that a tap meant for the app below does not count
        press("Yes")
        wait("the message in the chat") { if (chat().contains("Sent: I'm running late")) true else null }
        reply("^Your message is sent")
        asked("a no", "this must not go")
        Thread.sleep(800)
        press("No")
        reply("^Okay, I won't")
        assertFalse(chat(), chat().contains("must not go"))
    }

    private fun awkwardScreens() {
        val long = "the train is late, so " + (1..40).joinToString(" ") { "please wait at gate $it or" } + " go home"
        fun no() { Thread.sleep(800); press("No"); reply("^Okay, I won't") }
        asked("4 a long message", long)
        no()
        shell("settings put system font_scale 2.0")
        Thread.sleep(3000)
        asked("5 large letters", long)
        no()
        ui.setRotation(UiAutomation.ROTATION_FREEZE_90)
        Thread.sleep(3000)
        asked("6 large letters sideways", long)
        no()
        shell("settings put system font_scale 1.0")
        Thread.sleep(3000)
        asked("7 sideways", long)
        no()
        ui.setRotation(UiAutomation.ROTATION_FREEZE_0)
        shell("wm size 720x1280")
        shell("wm density 320")
        Thread.sleep(4000)
        asked("8 a small screen", long)
        no()
        shell("wm size reset")
        shell("wm density reset")
        ui.setRotation(UiAutomation.ROTATION_UNFREEZE)
        Thread.sleep(4000)
    }

    private fun aPcInTrouble() {
        saying("what is twelve times twelve", "144")
        val long = saying("what is a long answer", "^It begins here")
        assertTrue(long.takeLast(40), long.endsWith("and it ends here."))
        picture("9-a-long-answer")

        // It thinks and thinks: Stop ends that at once, and the next one is answered.
        say("what happens when nobody answers")
        press("Stop")
        reply("^You pressed stop")
        saying("what is twelve times twelve", "144")

        // You ask for something else meanwhile: that is done, and the old answer never comes up.
        say("what happens when nobody answers")
        wait("the question to the PC") { drawn().firstOrNull { it.text?.toString() == "Stop" } }
        saying("volume 40", "^Volume at 40 percent")

        // The PC goes away, and comes back.
        saying("what happens when you go away", "^Goodbye")
        Thread.sleep(3000)
        saying("what is twelve times twelve", "^I can't reach Check-PC", 60)
        saying("volume 10", "^Volume at \\d+ percent")
        saying("tell Ravi in Try Chat that hello", "^I can't reach Check-PC", 60)
        saying("volume 20", "^Volume at 20 percent")
        wait("the PC again", 120) {
            say("what is twelve times twelve")
            Thread.sleep(6000)
            drawn().firstOrNull { it.text?.contains("144") == true }
        }
        notes += "the PC came back, and so did its answers"
    }

    /** Jarvis was ended, by Android or by a restart of the phone: what you set up is still there. */
    @Test
    fun again() {
        assertEquals("Check-PC", Store(app).link?.pc)
        turnOn()
        say("what is twelve times twelve")
        reply("144", 60)
    }
}
