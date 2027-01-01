package io.github.preeyastumulu.jarvis.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File

class AloneTest {
    private val nobody = Pc(Link("PC", listOf("127.0.0.1"), 1, "FnVb-J3zY0eH12o8fVn2f0qFh7Qn1E6RTo9bc_yqg7w", "t"))
    private val asked = ArrayList<String>()
    private val own = Brain { _, user -> "Paris.".also { asked += user } }

    @Test
    fun `it does not make up what only your PC or the web knows`() {
        for (said in listOf(
            "what's on my calendar", "where do I live", "remember that the key is under the mat", "forget that", "when did we meet Ravi",
            "what's the weather in Karjat", "who won today", "what is the latest news", "what is the price of gold",
        )) assertNotNull(said, Alone.cannot(said))
        for (said in listOf("what is the capital of France", "how do I cook rice", "explain photosynthesis", "why is the sky blue", "convert 5 miles to kilometers")) {
            assertNull(said, Alone.cannot(said))
        }
    }

    @Test
    fun `a question when the PC is not there`() {
        assertEquals("Paris.", Question("what is the capital of France", nobody, own).run().say)
        assertTrue(nobody.isAway) // the next question does not wait for it again
        assertEquals(listOf("what is the capital of France"), asked)

        val kept = Question("where do I live", nobody, own).run()
        assertEquals(Outcome.Kind.FAILED, kept.kind)
        assertTrue(kept.say, kept.say.contains("Only your PC"))
        val meant = Question("how much space is left", nobody, own, onlyPc = true).run()
        assertTrue(meant.say, meant.say.contains("can't reach PC"))
        assertEquals(1, asked.size)
    }

    @Test
    fun `a question with no PC at all`() {
        assertEquals("Paris.", Question("what is the capital of France", null, own).run().say)
        assertTrue(Question("how much space is left", null, own, onlyPc = true).run().say.contains("needs your PC"))
        assertTrue(Question("what is the capital of France", null).run().say.contains("needs your PC"))
        assertTrue(ForPc.named("on my PC, how much space is left"))
        assertFalse(ForPc.named("how much space is left"))
    }

    @Test
    fun `a task goes on with the phone's own model`() {
        var tries = 0
        val brain = Backup({ _, _ -> tries++; throw Unreachable("nobody") }, own)
        assertEquals("Paris.", brain.reply("", "a"))
        assertEquals("Paris.", brain.reply("", "b"))
        assertEquals(1, tries) // one wait for each task, not one for each step
        assertEquals("first", Backup({ _, _ -> "first" }, own).reply("", "c"))
        assertEquals("Paris.", Backup({ _, _ -> "first" }, own) { true }.reply("", "d"))
        try {
            Backup({ _, _ -> throw BrainError("The model server refused the key.") }, own).reply("", "e")
            fail("a wrong key was hidden")
        } catch (e: BrainError) {
            assertTrue(e.message!!.contains("key"))
        }
    }

    @Test
    fun `the checksum of a file`() {
        val file = File.createTempFile("model", null)
        try {
            file.writeText("abc")
            assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", sha256(file))
        } finally {
            file.delete()
        }
    }

    @Test
    fun `the time and the day need nobody`() {
        assertEquals(Quick.Time, Quick.parse("What time is it?"))
        assertEquals(Quick.Date, Quick.parse("what's the date today"))
        assertNull(Quick.parse("what time is it in Tokyo"))
    }
}
