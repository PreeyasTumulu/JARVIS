package io.github.preeyastumulu.jarvis.core

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.net.URL
import java.net.URLDecoder
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.Base64
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.X509TrustManager

/** What the code on your PC's screen says: where it is, how to know it again, and the one-time code. */
data class Invitation(val pc: String, val hosts: List<String>, val port: Int, val pin: String, val code: String) {
    companion object {
        private const val START = "jarvis://link?"

        /** Null when it is another code, or one that leads out of your own networks. */
        fun parse(text: String): Invitation? {
            if (!text.startsWith(START)) return null
            val said = text.removePrefix(START).split('&').associate {
                it.substringBefore('=') to try {
                    URLDecoder.decode(it.substringAfter('=', ""), "UTF-8")
                } catch (_: IllegalArgumentException) {
                    return null
                }
            }
            val hosts = said["a"].orEmpty().split(',').filter { Endpoint.isOwnHost(it) }
            val port = said["p"]?.toIntOrNull() ?: return null
            val pin = said["k"].orEmpty()
            val code = said["c"].orEmpty()
            if (hosts.isEmpty() || port !in 1..65535 || code.isEmpty() || unpin(pin)?.size != 32) return null
            return Invitation(said["n"].orEmpty().oneLine(40).ifEmpty { "your PC" }, hosts, port, pin, code)
        }
    }
}

/** A PC that knows this phone. The address that worked last comes first. */
data class Link(val pc: String, val hosts: List<String>, val port: Int, val pin: String, val token: String) {
    fun write(): String = JSONObject().put("pc", pc).put("hosts", JSONArray(hosts)).put("port", port)
        .put("pin", pin).put("token", token).toString()

    companion object {
        fun read(text: String): Link? = try {
            JSONObject(text).run { Link(getString("pc"), strings("hosts"), getInt("port"), getString("pin"), getString("token")) }
        } catch (_: JSONException) {
            null
        }
    }
}

/**
 * Jarvis on your PC. The phone knows the PC by its certificate, which it learned from the PC's own
 * screen, and sends nothing to a machine with another one, whatever its address.
 */
class Pc(link: Link, private val changed: (Link) -> Unit = {}) : Brain {
    @Volatile
    private var link = link
    private val line = Line(link.pin)

    val name: String get() = link.pc

    /** A question, answered with what your PC knows. */
    fun ask(text: String): String =
        call("/ask", JSONObject().put("text", text)).optString("say").ifBlank { "I have no answer to that." }

    /** What Jarvis knows about you that fits a task. The task goes on without it. */
    fun about(task: String): List<String> = try {
        call("/about", JSONObject().put("task", task)).strings("facts")
    } catch (_: BrainError) {
        emptyList()
    }

    /** The PC's own model. */
    override fun reply(system: String, user: String): String =
        ChatBrain.content(call("/v1/chat/completions", ChatBrain.request("", system, user)).toString())

    /** Is it there? Its addresses may have changed since. */
    fun hello() {
        val found = call("/hello", null).strings("hosts").filter { Endpoint.isOwnHost(it) }
        keep(listOf(link.hosts.first()) + found.ifEmpty { link.hosts })
    }

    /** Ends the link on the PC's side too. */
    fun leave() {
        call("/unlink", JSONObject())
    }

    /** It was not there a moment ago. Trying its addresses again takes seconds each time. */
    val isAway: Boolean get() = missedAt != 0L && System.nanoTime() - missedAt < AWAY_NANOS

    private fun missed(why: String): Unreachable {
        missedAt = System.nanoTime()
        return Unreachable(why)
    }

    private fun keep(hosts: List<String>) {
        val better = link.copy(hosts = hosts.distinct())
        if (better != link) {
            link = better
            changed(better)
        }
    }

    private fun call(path: String, body: JSONObject?): JSONObject {
        val (host, answer) = line.send(link.hosts, link.port, path, body, link.token)
            ?: throw missed("I can't reach ${link.pc}. Is it on, with Jarvis running, and is this phone in the same Wi-Fi or Tailscale network?")
        missedAt = 0
        keep(listOf(host) + link.hosts)
        return when (answer.code) {
            200 -> answer.json()
            401, 403 -> throw BrainError("${link.pc} no longer knows this phone. Link it again in the Jarvis app.")
            else -> throw BrainError(answer.error() ?: "${link.pc} answered with error ${answer.code}.")
        }
    }

    companion object {
        private const val AWAY_NANOS = 60_000_000_000L

        @Volatile
        private var missedAt = 0L

        /** Use the code from the screen. Works once. */
        fun link(invitation: Invitation, phone: String): Link {
            val body = JSONObject().put("code", invitation.code).put("name", phone)
            val (host, answer) = Line(invitation.pin).send(invitation.hosts, invitation.port, "/link", body, null)
                ?: throw BrainError("I can't reach ${invitation.pc}. Put the phone in the same Wi-Fi, and allow Python in Windows Firewall for private networks.")
            if (answer.code != 200) throw BrainError("That code is no longer good. Show a new one on the PC and scan it.")
            val said = answer.json()
            val hosts = said.strings("hosts").filter { Endpoint.isOwnHost(it) }
            return Link(invitation.pc, (listOf(host) + hosts + invitation.hosts).distinct(), invitation.port, invitation.pin, said.optString("token"))
        }
    }
}

/** Questions, things to remember, and whatever you say is for the PC. The rest is done on the phone. */
object ForPc {
    private const val PC = "(?:on|from|at) (?:my|the) (?:pc|computer|laptop)"
    private val first = Regex("$PC[, ]+(.+)")
    private val last = Regex("(.+?)[, ]+$PC")
    private val question = Regex(
        "(?:what|what's|whats|who|who's|whos|when|when's|where|where's|why|how|which|whose|is|are|was|were|do (?:i|you|we|they)|does|did|will (?:i|it|the|there|we)|should|" +
            "tell me|explain|define|calculate|convert|remember|forget|have i|am i)\\b.*",
    )
    private val onPhone = Regex("\\b(?:screen|this|these|here|my phone|the phone|battery)\\b|^what(?:'s| is) open\\b")

    /** You said "on my PC", so nothing else will do. */
    fun named(said: String): Boolean = Regex("(?i)\\b$PC\\b").containsMatchIn(said)

    /** What to ask the PC, or null when it is something to do on the phone. */
    fun parse(said: String, apps: List<String> = emptyList()): String? {
        val text = said.trim().trimEnd('.', '!').replace(Regex("(?i)^(?:hey )?jarvis[, ]+"), "")
        val low = text.lowercase()
        for (rule in listOf(first, last)) {
            rule.matchEntire(low.trimEnd('?'))?.let { return text.substring(it.groups[1]!!.range) }
        }
        if (!question.matches(low) || onPhone.containsMatchIn(low)) return null
        val inAnApp = apps.any { app -> Regex("\\b(?:on|in) ${Regex.escape(app.lowercase())}\\b").containsMatchIn(low) }
        return if (inAnApp) null else text
    }
}

private class Reply(val code: Int, private val body: String) {
    fun json(): JSONObject = try {
        JSONObject(body)
    } catch (_: JSONException) {
        throw BrainError("The PC's answer was not in the expected form.")
    }

    fun error(): String? = try {
        JSONObject(body).optString("error").ifBlank { null }?.oneLine(200)
    } catch (_: JSONException) {
        null
    }
}

/** Encrypted, and only to the machine whose certificate has this fingerprint. */
private class Line(pin: String) {
    private val sockets: SSLSocketFactory = SSLContext.getInstance("TLS")
        .apply { init(null, arrayOf(OnlyThisOne(pin)), null) }.socketFactory

    /** The address that answered and what it said, or null when none is that PC. */
    fun send(hosts: List<String>, port: Int, path: String, body: JSONObject?, token: String?): Pair<String, Reply>? {
        for (host in hosts) {
            val connection = URL("https://$host:$port$path").openConnection() as HttpsURLConnection
            try {
                connection.sslSocketFactory = sockets
                connection.hostnameVerifier = HostnameVerifier { _, _ -> true } // the fingerprint says who it is
                connection.connectTimeout = CONNECT_MILLIS
                connection.readTimeout = ANSWER_MILLIS
                connection.instanceFollowRedirects = false
                connection.useCaches = false
                if (token != null) connection.setRequestProperty("Authorization", "Bearer $token")
                if (body != null) {
                    connection.requestMethod = "POST"
                    connection.doOutput = true
                    connection.setRequestProperty("Content-Type", "application/json")
                }
                try {
                    connection.connect()
                } catch (_: IOException) {
                    continue // nobody there, or another machine: nothing was sent
                }
                if (body != null) connection.outputStream.use { it.write(body.toString().toByteArray()) }
                val code = connection.responseCode
                val stream = if (code in 200..299) connection.inputStream else connection.errorStream
                return host to Reply(code, stream?.bufferedReader()?.use { it.readText() }.orEmpty())
            } catch (_: IOException) {
                // It got the request, so asking at another address could do things twice.
                throw BrainError("The connection to the PC broke. Try again.")
            } finally {
                connection.disconnect()
            }
        }
        return null
    }

    private companion object {
        const val CONNECT_MILLIS = 2_500
        const val ANSWER_MILLIS = 180_000
    }
}

/** No authority signed the PC's certificate, and none needs to: it has to be the very one. */
private class OnlyThisOne(pin: String) : X509TrustManager {
    private val wanted = unpin(pin) ?: ByteArray(0)

    override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
        val shown = chain?.firstOrNull()?.encoded ?: throw CertificateException("no certificate")
        if (!MessageDigest.isEqual(MessageDigest.getInstance("SHA-256").digest(shown), wanted)) {
            throw CertificateException("not the PC that was linked")
        }
    }

    override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) =
        throw CertificateException("this side is the phone")

    override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
}

private fun unpin(pin: String): ByteArray? = try {
    Base64.getUrlDecoder().decode(pin)
} catch (_: IllegalArgumentException) {
    null
}

private fun JSONObject.strings(name: String): List<String> {
    val found = optJSONArray(name) ?: return emptyList()
    return (0 until found.length()).map { found.optString(it) }.filter { it.isNotBlank() }
}
