package io.github.preeyastumulu.jarvis.core

import org.json.JSONException
import org.json.JSONObject

/** One small thing to do next, as the model writes it. */
sealed class Step {
    data class Open(val app: String) : Step()
    data class Tap(val id: Int) : Step()
    data class Hold(val id: Int) : Step()
    data class Type(val id: Int, val text: String, val enter: Boolean) : Step()
    data class Scroll(val down: Boolean, val id: Int?) : Step()
    object Back : Step()
    object Home : Step()
    object Wait : Step()
    data class Ask(val question: String) : Step()
    data class Done(val say: String) : Step()
    data class Stuck(val say: String) : Step()

    companion object {
        /** The first usable step in a reply. Small models add a sentence or a fence around it. */
        fun parse(reply: String): Step? {
            var at = reply.indexOf('{')
            while (at >= 0) {
                val end = closing(reply, at)
                if (end < 0) return null
                val step = try {
                    read(JSONObject(reply.substring(at, end + 1)))
                } catch (_: JSONException) {
                    null
                }
                if (step != null) return step
                at = reply.indexOf('{', at + 1)
            }
            return null
        }

        /** Where the object that opens at [start] closes, minding braces inside strings. */
        private fun closing(text: String, start: Int): Int {
            var depth = 0
            var quoted = false
            var i = start
            while (i < text.length) {
                val c = text[i]
                if (quoted) {
                    if (c == '\\') i++ else if (c == '"') quoted = false
                } else when (c) {
                    '"' -> quoted = true
                    '{' -> depth++
                    '}' -> if (--depth == 0) return i
                }
                i++
            }
            return -1
        }

        private fun read(json: JSONObject): Step? {
            val id = json.optInt("id", -1)
            val say = json.optString("say").trim()
            return when (json.optString("do")) {
                "open" -> json.optString("app").trim().ifEmpty { null }?.let(::Open)
                "tap" -> if (id >= 0) Tap(id) else null
                "hold" -> if (id >= 0) Hold(id) else null
                "type" -> {
                    val text = json.optString("text")
                    if (id >= 0 && text.isNotEmpty()) Type(id, text, json.optBoolean("enter")) else null
                }
                "scroll" -> Scroll(json.optString("way") != "up", id.takeIf { it >= 0 })
                "back" -> Back
                "home" -> Home
                "wait" -> Wait
                "ask" -> say.ifEmpty { null }?.let(::Ask)
                "done" -> Done(say)
                "stuck" -> Stuck(say)
                else -> null
            }
        }
    }
}
