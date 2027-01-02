package io.github.preeyastumulu.jarvis.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.net.InetAddress
import java.net.Socket
import java.security.KeyStore
import java.util.concurrent.CopyOnWriteArrayList
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLServerSocket
import kotlin.concurrent.thread

/** A PC with a certificate of its own, on this machine. It notes what reached it. */
private class TestPc(private val answers: Map<String, Pair<Int, String>>) : AutoCloseable {
    data class Asked(val path: String, val token: String?, val body: String)

    val asked = CopyOnWriteArrayList<Asked>()
    private val door: SSLServerSocket
    val port: Int get() = door.localPort

    init {
        val word = "test".toCharArray()
        val keys = KeyStore.getInstance("PKCS12").apply { load(resource("/pc.p12"), word) }
        val own = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()).apply { init(keys, word) }
        val context = SSLContext.getInstance("TLS").apply { init(own.keyManagers, null, null) }
        door = context.serverSocketFactory.createServerSocket(0, 10, InetAddress.getByName("127.0.0.1")) as SSLServerSocket
        thread(isDaemon = true) {
            while (!door.isClosed) {
                try {
                    door.accept().use(::serve)
                } catch (_: IOException) {
                    // the phone did not like the certificate, or the test is over
                }
            }
        }
    }

    private fun serve(socket: Socket) {
        val input = socket.getInputStream()
        val head = ByteArrayOutputStream()
        while (!head.toString("UTF-8").endsWith("\r\n\r\n")) head.write(input.read().also { if (it < 0) throw IOException("ended") })
        val lines = head.toString("UTF-8").split("\r\n")
        fun header(name: String) = lines.firstOrNull { it.startsWith("$name:", ignoreCase = true) }?.substringAfter(':')?.trim()
        val body = ByteArray(header("Content-Length")?.toInt() ?: 0)
        var at = 0
        while (at < body.size) at += input.read(body, at, body.size - at)
        val path = lines[0].split(' ')[1]
        asked += Asked(path, header("Authorization")?.removePrefix("Bearer "), String(body))
        val (code, text) = answers[path] ?: (404 to "{}")
        val sent = text.toByteArray()
        socket.getOutputStream().apply {
            write("HTTP/1.1 $code X\r\nContent-Type: application/json\r\nContent-Length: ${sent.size}\r\nConnection: close\r\n\r\n".toByteArray())
            write(sent)
            flush()
        }
    }

    override fun close() = door.close()
}

private const val PIN = "FnVb-J3zY0eH12o8fVn2f0qFh7Qn1E6RTo9bc_yqg7w"

private fun resource(name: String): InputStream = LinkTest::class.java.getResourceAsStream(name)!!

class LinkTest {
    private fun refused(what: () -> Any): String = try {
        what()
        fail("it went through")
        ""
    } catch (e: BrainError) {
        e.message.orEmpty()
    }

    @Test
    fun `the code on the PC's screen, seen by a camera`() {
        val file = resource("/camera.pgm").use { it.readBytes() }
        val head = String(file, 0, 20, Charsets.US_ASCII).split(Regex("\\s+"))
        val (width, height) = head.subList(1, 3).map { it.toInt() }
        val text = Codes.read(file.copyOfRange(file.size - width * height, file.size), width, width, height)
        val found = Invitation.parse(text!!)!!
        assertEquals("My Laptop", found.pc)
        assertEquals(listOf("192.168.1.7", "100.101.2.3", "my-laptop.local"), found.hosts)
        assertEquals(8766, found.port)
        assertEquals("a-code-from-the-screen", found.code)
        assertNull(Codes.read(ByteArray(width * height), width, width, height))
    }

    @Test
    fun `codes that lead somewhere else are not taken`() {
        fun link(hosts: String = "192.168.1.7", port: String = "8766", pin: String = PIN, code: String = "abc") =
            "jarvis://link?n=PC&a=$hosts&p=$port&k=$pin&c=$code"
        assertNotNull(Invitation.parse(link()))
        assertEquals(listOf("192.168.1.7"), Invitation.parse(link(hosts = "evil.example.com,8.8.8.8,192.168.1.7"))!!.hosts)
        for (bad in listOf(
            "https://example.com", "", "jarvis://link?", link(hosts = "evil.example.com"), link(port = "0"), link(port = "x"),
            link(pin = "short"), link(pin = "%%%"), link(code = ""),
        )) assertNull(bad, Invitation.parse(bad))
    }

    @Test
    fun `linking, and what the phone keeps`() {
        TestPc(mapOf("/link" to (200 to """{"token":"t1","pc":"PC","hosts":["192.168.1.9","evil.example.com"],"port":1}"""))).use { pc ->
            val link = Pc.link(Invitation("My PC", listOf("127.0.0.1"), pc.port, PIN, "abc"), "Pixel 8")
            assertEquals(Link("My PC", listOf("127.0.0.1", "192.168.1.9"), pc.port, PIN, "t1"), link)
            assertEquals(link, Link.read(link.write()))
            val sent = JSONObject(pc.asked.single().body)
            assertEquals("abc", sent.getString("code"))
            assertEquals("Pixel 8", sent.getString("name"))
            assertNull(pc.asked.single().token)
        }
        assertNull(Link.read(""))
        assertNull(Link.read("{}"))
    }

    @Test
    fun `an old code`() {
        TestPc(mapOf("/link" to (403 to "{}"))).use { pc ->
            val said = refused { Pc.link(Invitation("PC", listOf("127.0.0.1"), pc.port, PIN, "old"), "x") }
            assertTrue(said, said.contains("no longer good"))
        }
    }

    @Test
    fun `another machine at the PC's address learns nothing`() {
        TestPc(mapOf("/ask" to (200 to """{"say":"I am not your PC"}"""))).use { other ->
            val another = "A" + PIN.drop(1)
            val said = refused { Pc(Link("PC", listOf("127.0.0.1"), other.port, another, "secret")).ask("where do I live") }
            assertTrue(said, said.contains("can't reach PC"))
            assertTrue(other.asked.isEmpty())
        }
    }

    @Test
    fun `questions, tasks, and the address that works comes first`() {
        val answers = mapOf(
            "/ask" to (200 to """{"say":"144."}"""),
            "/about" to (200 to """{"facts":["Lives at 12 Lake Road",""]}"""),
            "/v1/chat/completions" to (200 to """{"choices":[{"message":{"content":"{\"do\":\"home\"}"}}]}"""),
            "/hello" to (200 to """{"hosts":["192.168.1.20","127.0.0.1"]}"""),
        )
        TestPc(answers).use { server ->
            var kept: Link? = null
            val pc = Pc(Link("PC", listOf("127.0.0.2", "127.0.0.1"), server.port, PIN, "t1")) { kept = it }
            assertEquals("144.", pc.ask("12 times 12"))
            assertEquals(listOf("127.0.0.1", "127.0.0.2"), kept!!.hosts)
            assertEquals(listOf("Lives at 12 Lake Road"), pc.about("book a cab home"))
            assertEquals("""{"do":"home"}""", pc.reply("rules", "task"))
            pc.hello()
            assertEquals(listOf("127.0.0.1", "192.168.1.20"), kept!!.hosts)
            assertTrue(server.asked.all { it.token == "t1" })
        }
    }

    @Test
    fun `what went wrong, in words`() {
        TestPc(mapOf("/ask" to (403 to "{}"), "/about" to (403 to "{}"), "/v1/chat/completions" to (503 to """{"error":"Is Ollama running?"}"""))).use { server ->
            val pc = Pc(Link("PC", listOf("127.0.0.1"), server.port, PIN, "gone"))
            assertTrue(refused { pc.ask("x") }.contains("Link it again"))
            assertEquals("Is Ollama running?", refused { pc.reply("a", "b") })
            assertTrue(pc.about("x").isEmpty()) // a task goes on without it
        }
        val nobody = Pc(Link("PC", listOf("127.0.0.1"), 1, PIN, "t"))
        assertTrue(refused { nobody.ask("x") }.contains("can't reach PC"))
        assertEquals(Outcome.Kind.FAILED, Question("x", nobody).run().kind)
    }

    @Test
    fun `what the PC answers and what the phone does`() {
        val apps = listOf("WhatsApp", "Calendar", "Clock", "YouTube")
        val asked = mapOf(
            "What's on my calendar tomorrow?" to "What's on my calendar tomorrow?",
            "hey Jarvis, who is the president of France" to "who is the president of France",
            "remember that my locker code is 42" to "remember that my locker code is 42",
            "on my PC, how much space is left" to "how much space is left",
            "read my latest mail on my laptop" to "read my latest mail",
            "how do I cook rice" to "how do I cook rice",
        )
        for ((said, sent) in asked) assertEquals(said, sent, ForPc.parse(said, apps))
        for (said in listOf(
            "open YouTube and play lofi", "tell Amma on WhatsApp I'll be late", "what does this say", "what is on my screen",
            "is there a new message on WhatsApp", "do not disturb on", "will you open WhatsApp", "how full is the battery", "send it",
        )) assertNull(said, ForPc.parse(said, apps))
    }
}
