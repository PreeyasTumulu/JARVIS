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
            "Open YouTube" to Quick.OpenApp("YouTube"),
            "Hey Jarvis, open the camera app." to Quick.OpenApp("camera"),
            "set a timer for 10 minutes" to Quick.Timer(600, ""),
            "set a timer for five minutes for eggs" to Quick.Timer(300, "eggs"),
            "a 30 second timer" to Quick.Timer(30, ""),
            "set an alarm for 6:30 am" to Quick.Alarm(6, 30),
            "wake me up at 7 pm" to Quick.Alarm(19, 0),
            "turn on the torch" to Quick.Torch(true),
            "flashlight off" to Quick.Torch(false),
            "volume 40%" to Quick.Volume(40),
            "navigate to Karjat station" to Quick.Navigate("Karjat station"),
            "call Amma" to Quick.Dial("Amma"),
            "Call Al" to Quick.Dial("Al"),
            "search for lofi music" to Quick.Search("lofi music"),
            "go back" to Quick.Back,
            "stop" to Quick.Stop,
        )
        for ((said, expected) in cases) assertEquals(said, expected, Quick.parse(said))
    }

    @Test
    fun `quick commands as Android writes down what it hears`() {
        val cases = mapOf(
            "Set a 10-minute timer." to Quick.Timer(600, ""),
            "set a timer for 1 hour and 30 minutes" to Quick.Timer(5400, ""),
            "timer for an hour and a half" to Quick.Timer(5400, ""),
            "set a timer for two and a half hours" to Quick.Timer(9000, ""),
            "set a timer for half an hour" to Quick.Timer(1800, ""),
            "start a timer for twenty five minutes" to Quick.Timer(1500, ""),
            "set a pasta timer for 9 minutes" to Quick.Timer(540, "pasta"),
            "start a timer for pasta for 9 minutes" to Quick.Timer(540, "pasta"),
            "wake me up in 20 minutes" to Quick.Timer(1200, ""),
            "Set an alarm for 7:00 a.m. tomorrow" to Quick.Alarm(7, 0, true),
            "set an alarm for 5:45 p.m." to Quick.Alarm(17, 45),
            "Hey Jarvis, set the alarm for 5 please" to Quick.Alarm(5, 0),
            "wake me up at half past six" to Quick.Alarm(6, 30),
            "wake me at quarter to seven tomorrow morning" to Quick.Alarm(6, 45, true),
            "set an alarm for 7 in the evening" to Quick.Alarm(19, 0),
            "set a 6:30 alarm" to Quick.Alarm(6, 30),
            "volume up" to Quick.Louder(true),
            "Turn the volume down." to Quick.Louder(false),
            "turn up the volume to 80%" to Quick.Volume(80),
            "full volume" to Quick.Volume(100),
            "mute" to Quick.Mute(true),
            "unmute the phone" to Quick.Mute(false),
            "What's my battery?" to Quick.Battery,
            "How much battery do I have left?" to Quick.Battery,
            "Can you open WhatsApp for me please" to Quick.OpenApp("WhatsApp"),
            "Take me to Charminar" to Quick.Navigate("Charminar"),
            "what\u2019s the time" to Quick.Time,
        )
        for ((said, expected) in cases) assertEquals(said, expected, Quick.parse(said))
        for (said in listOf("set a timer", "Set an alarm.", "wake me up")) assertTrue(said, Quick.parse(said) is Quick.Missing)
    }

    @Test
    fun `anything longer goes to the model`() {
        for (said in listOf(
            "open youtube and play lofi", "call mom on whatsapp", "search lofi on youtube", "set an alarm for 25", "set a timer for ever",
            "volume 300", "tell Amma I'll be late", "set an alarm every weekday at 7", "wake me up when it rains", "call log", "call back",
            "phone settings", "stop the alarm", "", "jarvis",
        )) {
            assertNull(said, Quick.parse(said))
        }
    }

    @Test
    fun `times as people say them`() {
        val times = mapOf(
            "630" to (6 to 30), "17:45" to (17 to 45), "7.30 pm" to (19 to 30), "noon" to (12 to 0), "midnight" to (0 to 0),
            "quarter to noon" to (11 to 45), "12 am" to (0 to 0), "12" to (12 to 0), "12:15 at night" to (0 to 15), "1 tonight" to (1 to 0),
            "2" to (14 to 0), "9 at night" to (21 to 0), "ten thirty" to (10 to 30), "seven forty five pm" to (19 to 45), "six o'clock" to (6 to 0),
            "quarter to one" to (12 to 45), "3 in the afternoon" to (15 to 0),
        )
        for ((said, at) in times) assertEquals(said, Quick.Alarm(at.first, at.second), Times.clock(said))
        for (said in listOf("25", "7:75", "half to six", "soon", "13 pm", "", "six seven", "the morning")) assertNull(said, Times.clock(said))
        for (said in listOf("", "ten", "ever", "an", "and a half", "0 minutes", "90 hours")) assertNull(said, Times.seconds(said))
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
