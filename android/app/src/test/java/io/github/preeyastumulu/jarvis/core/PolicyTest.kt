package io.github.preeyastumulu.jarvis.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PolicyTest {
    private fun screen(label: String, pkg: String = "com.example.app", app: String = "Example", kind: String = "button", field: Boolean = false, secret: Boolean = false) =
        Screen(pkg, app, listOf(Item(1, kind, label, tappable = !field, editable = field, password = secret)))

    private fun tap(label: String, pkg: String = "com.example.app") = Policy.rate(Step.Tap(1), screen(label, pkg)).verdict

    @Test
    fun `ordinary buttons do not ask`() {
        for (label in listOf("Play", "Search", "Next", "Settings", "Bluetooth", "Lofi beats, 3 hours")) {
            assertEquals(label, Verdict.ALLOW, tap(label))
        }
    }

    @Test
    fun `buttons that send, spend, call, or delete ask`() {
        for (label in listOf("Send", "Post", "Place order", "Buy now", "Pay ₹499", "Call Amma", "Delete chat", "Log out", "Allow", "I agree", "भेजें", "हटाएं")) {
            assertEquals(label, Verdict.ASK, tap(label))
        }
    }

    @Test
    fun `a button with no name asks`() = assertEquals(Verdict.ASK, tap(""))

    @Test
    fun `money, password, and permission apps are off limits`() {
        for (pkg in listOf("com.phonepe.app", "net.one97.paytm", "com.google.android.apps.nbu.paisa.user", "com.x8bit.bitwarden", "com.google.android.permissioncontroller")) {
            assertEquals(pkg, Verdict.BLOCK, tap("Next", pkg))
        }
        assertEquals(Verdict.BLOCK, Policy.app("com.unknown", "Union Bank of India").verdict)
        assertEquals(Verdict.BLOCK, Policy.app("com.unknown", "My Wallet").verdict)
        for (name in listOf("GPay", "Google Pay", "PhonePe", "YONO SBI", "BHIM", "Groww", "DigiLocker", "mAadhaar", "CRED", "बैंक ऑफ़ बड़ौदा")) {
            assertEquals(name, Verdict.BLOCK, Policy.app("com.unknown", name).verdict)
        }
        for (name in listOf("YouTube", "Google Play Games", "Payroll", "Credits", "Kitesurfing")) {
            assertEquals(name, Verdict.ALLOW, Policy.app("com.unknown", name).verdict)
        }
    }

    @Test
    fun `security settings are never changed`() {
        assertEquals(Verdict.BLOCK, tap("Accessibility", "com.android.settings"))
        assertEquals(Verdict.BLOCK, tap("Install unknown apps", "com.android.settings"))
        assertEquals(Verdict.ALLOW, tap("Display", "com.android.settings"))
    }

    @Test
    fun `it never presses its own buttons`() {
        val own = screen("Yes", "io.github.preeyastumulu.jarvis")
        assertEquals(Verdict.BLOCK, Policy.rate(Step.Tap(1), own, "io.github.preeyastumulu.jarvis").verdict)
    }

    @Test
    fun `typing is fine, passwords never, and Enter only in a search box`() {
        val message = screen("Message", field = true)
        assertEquals(Verdict.ALLOW, Policy.rate(Step.Type(1, "hi", false), message).verdict)
        assertEquals(Verdict.ASK, Policy.rate(Step.Type(1, "hi", true), message).verdict)
        assertEquals(Verdict.ASK, Policy.rate(Step.Type(1, "hi\n", false), message).verdict)
        assertEquals(Verdict.ALLOW, Policy.rate(Step.Type(1, "lofi", true), screen("Search YouTube", field = true)).verdict)
        assertEquals(Verdict.BLOCK, Policy.rate(Step.Type(1, "x", false), screen("Password", field = true, secret = true)).verdict)
    }

    // What the model sees

    @Test
    fun `passwords and codes never reach the model`() {
        val shown = Screen(
            "a", "Messages",
            listOf(
                Item(1, "field", "Password", editable = true, password = true, value = "hunter2"),
                Item(2, "text", "Your OTP is 482913. Do not share it."),
                Item(3, "text", "482913 is your verification code"),
                Item(4, "text", "Card 4111 1111 1111 1111"),
                Item(5, "text", "Lunch at 1230?"),
            ),
        ).describe()
        assertFalse(shown.contains("hunter2"))
        assertFalse(shown.contains("482913"))
        assertFalse(shown.contains("4111"))
        assertTrue(shown.contains("Lunch at 1230?"))
    }

    @Test
    fun `a long screen is cut off and says so`() {
        val items = (1..500).map { Item(it, "button", "Row number $it", tappable = true) }
        val shown = Screen("a", "A", items).describe(1000)
        assertTrue(shown.length < 1100)
        assertTrue(shown.contains("scroll to see it"))
    }

    // Where the screen may go

    @Test
    fun `your own network needs no switch, a cloud service does`() {
        assertNull(Endpoint("http://192.168.1.20:11434/v1", "m").problem())
        assertNull(Endpoint("http://100.101.1.2:11434/v1", "m").problem()) // Tailscale
        assertNull(Endpoint("http://my-pc.local:11434/v1", "m").problem())
        assertNotNull(Endpoint("https://api.groq.com/openai/v1", "m").problem())
        assertNull(Endpoint("https://api.groq.com/openai/v1", "m", cloudAllowed = "api.groq.com").problem())
        assertNotNull(Endpoint("https://evil.example/v1", "m", cloudAllowed = "api.groq.com").problem())
    }

    @Test
    fun `plain http never leaves your network`() {
        assertNotNull(Endpoint("http://api.groq.com/openai/v1", "m", cloudAllowed = "api.groq.com").problem())
        assertNotNull(Endpoint("ftp://192.168.1.2/v1", "m").problem())
        assertNotNull(Endpoint("nonsense", "m").problem())
        assertNotNull(Endpoint("http://192.168.1.20:11434/v1", "").problem())
    }

    @Test
    fun `an address that only looks private is not`() {
        for (host in listOf("192.168.1.20.evil.com", "10.evil.com", "172.32.0.1", "100.128.0.1", "8.8.8.8", "local", "192.168.1")) {
            assertFalse(host, Endpoint.isOwnHost(host))
        }
        for (host in listOf("10.0.0.5", "172.16." + "0.1", "172.31." + "255.1", "127.0.0.1", "localhost", "pc.tail1234.ts.net")) {
            assertTrue(host, Endpoint.isOwnHost(host))
        }
    }

    @Test
    fun `the model client refuses a bad address before it connects`() {
        val brain = ChatBrain(Endpoint("https://api.groq.com/openai/v1", "m"))
        try {
            brain.reply("a", "b")
            throw AssertionError("it connected")
        } catch (e: BrainError) {
            assertTrue(e.message!!.contains("cloud service"))
        }
    }

    @Test
    fun `answers and errors from the server`() {
        assertEquals("hi", ChatBrain.content("""{"choices":[{"message":{"content":"hi"}}]}"""))
        assertTrue(ChatBrain.explain(429, "").contains("limit"))
        val sent = ChatBrain(Endpoint("http://10.0.0.2/v1", "qwen")).request("rules", "task")
        assertTrue(sent.contains("\"model\":\"qwen\""))
    }
}
