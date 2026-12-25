package io.github.preeyastumulu.jarvis.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.hypot

class WordsTest {
    @Test
    fun `steps are found in what small models write`() {
        assertEquals(Step.Tap(3), Step.parse("""{"do":"tap","id":3}"""))
        assertEquals(Step.Done("ok"), Step.parse("Sure!\n```json\n{\"do\": \"done\", \"say\": \"ok\"}\n```"))
        assertEquals(Step.Type(2, "a } b", false), Step.parse("""{"do":"type","id":2,"text":"a } b"}"""))
        assertEquals(Step.Back, Step.parse("""{"do":"fly"} {"do":"back"}"""))
        assertEquals(Step.Scroll(false, null), Step.parse("""{"do":"scroll","way":"up"}"""))
        for (bad in listOf("", "I will tap Send", """{"do":"tap"}""", """{"do":"type","id":2}""", "{", """{"do":"ask"}""")) {
            assertNull(bad, Step.parse(bad))
        }
    }

    @Test
    fun `quick commands`() {
        val cases = mapOf(
            "Open YouTube" to Quick.OpenApp("youtube"),
            "Hey Jarvis, open the camera app." to Quick.OpenApp("camera"),
            "set a timer for 10 minutes" to Quick.Timer(600, ""),
            "set a timer for five minutes for eggs" to Quick.Timer(300, "eggs"),
            "a 30 second timer" to Quick.Timer(30, ""),
            "set an alarm for 6:30 am" to Quick.Alarm(6, 30),
            "wake me up at 7 pm" to Quick.Alarm(19, 0),
            "turn on the torch" to Quick.Torch(true),
            "flashlight off" to Quick.Torch(false),
            "volume 40%" to Quick.Volume(40),
            "navigate to Karjat station" to Quick.Navigate("karjat station"),
            "call Amma" to Quick.Dial("amma"),
            "search for lofi music" to Quick.Search("lofi music"),
            "go back" to Quick.Back,
            "stop" to Quick.Stop,
        )
        for ((said, expected) in cases) assertEquals(said, expected, Quick.parse(said))
    }

    @Test
    fun `anything longer goes to the model`() {
        for (said in listOf("open youtube and play lofi", "call mom on whatsapp", "search lofi on youtube", "set an alarm for 25", "set a timer for ever", "volume 300", "tell Amma I'll be late")) {
            assertNull(said, Quick.parse(said))
        }
    }

    @Test
    fun `apps are found by how people say them`() {
        val apps = listOf("YouTube", "YouTube Music", "WhatsApp", "Google Maps", "Camera", "Chrome", "Calculator")
        assertEquals("YouTube", AppNames.best("youtube", apps))
        assertEquals("YouTube", AppNames.best("you tube", apps))
        assertEquals("WhatsApp", AppNames.best("whats app", apps))
        assertEquals("Google Maps", AppNames.best("maps", apps))
        assertEquals("Calculator", AppNames.best("calculater", apps))
        assertNull(AppNames.best("spotify", apps))
        assertNull(AppNames.best("", apps))
    }

    // The orb

    private fun settle(state: OrbState, voice: Double = 0.0) = Orb().apply { repeat(90) { step(1 / 30.0, state, voice) } }

    @Test
    fun `every state keeps its dots inside the box`() {
        for (state in OrbState.values()) {
            val dots = settle(state, 1.0).dots()
            assertEquals(Orb.DOTS, dots.size)
            assertTrue(state.name, dots.all { hypot(it.x, it.y) <= 1.3 && it.alpha in 0.0..1.0 })
        }
    }

    @Test
    fun `thinking takes the orbits and waiting takes the ring`() {
        assertTrue(settle(OrbState.THINKING).weights.second > 0.99)
        val lit = settle(OrbState.CONFIRM).dots().count { it.alpha > 0.1 }
        assertEquals(Orb.DOTS / Orb.RING_STEP, lit)
        assertEquals(OrbState.CONFIRM.color, settle(OrbState.CONFIRM).color)
    }
}
