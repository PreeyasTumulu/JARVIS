package io.github.preeyastumulu.jarvis.core

import java.net.URI

/**
 * Where the model runs, and whether your screen may go there. The PC's rule holds on the phone
 * too: what is on your screen is private. It goes to a model on your own network without asking,
 * and to a company's server only after you switched that on for that very server.
 */
data class Endpoint(val url: String, val model: String, val cloudAllowed: String = "") {
    val host: String? = try {
        URI(url.trim()).host?.lowercase()
    } catch (_: Exception) {
        null
    }
    private val secure = url.trim().startsWith("https://", ignoreCase = true)

    /** On this phone, your Wi-Fi, or your own private network (Tailscale's range included). */
    val isOwn: Boolean = host != null && isOwnHost(host)

    /** Null when it may be used, or what is wrong, in words for the settings screen. */
    fun problem(): String? = when {
        host.isNullOrEmpty() -> "That is not a web address. Example: http://192.168.1.20:11434/v1"
        model.isBlank() -> "Name the model to use."
        !secure && !url.trim().startsWith("http://", ignoreCase = true) -> "The address must start with http:// or https://."
        !secure && !isOwn -> "$host is on the internet, so its address must start with https://."
        !isOwn && !cloudAllowed.equals(host, ignoreCase = true) ->
            "$host is a cloud service. Turn on the switch below to let it see the text on your screen."
        else -> null
    }

    companion object {
        fun isOwnHost(host: String): Boolean {
            val name = host.trim('[', ']')
            if (name == "localhost" || name == "::1" || name.endsWith(".local") || name.endsWith(".ts.net")) return true
            if (name.startsWith("fd") && name.contains(':')) return true
            val parts = name.split('.').map { it.toIntOrNull() ?: return false }
            if (parts.size != 4 || parts.any { it !in 0..255 }) return false
            val (a, b) = parts
            return a == 127 || a == 10 || (a == 192 && b == 168) || (a == 172 && b in 16..31) ||
                (a == 100 && b in 64..127)
        }
    }
}
