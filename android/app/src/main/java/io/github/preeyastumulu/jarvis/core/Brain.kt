package io.github.preeyastumulu.jarvis.core

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI

open class BrainError(message: String) : Exception(message)

/** Nobody is there, so another brain may take over. */
class Unreachable(message: String) : BrainError(message)

/** Something that answers a prompt: your PC, any OpenAI-compatible server, or the phone itself. */
fun interface Brain {
    fun reply(system: String, user: String): String
}

class ChatBrain(private val endpoint: Endpoint, private val apiKey: String = "") : Brain {
    override fun reply(system: String, user: String): String {
        endpoint.problem()?.let { throw BrainError(it) } // checked on every call, not only when saved
        val connection = URI(endpoint.url.trim().trimEnd('/') + "/chat/completions").toURL().openConnection() as HttpURLConnection
        try {
            connection.requestMethod = "POST"
            connection.connectTimeout = 8_000
            connection.readTimeout = 90_000
            connection.instanceFollowRedirects = false // never carry the screen to another server
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            if (apiKey.isNotEmpty()) connection.setRequestProperty("Authorization", "Bearer $apiKey")
            connection.outputStream.use { it.write(request(system, user).toByteArray()) }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            if (code !in 200..299) throw BrainError(explain(code, body))
            return content(body)
        } catch (e: IOException) {
            throw Unreachable("I can't reach the model at ${endpoint.host}. Is it running, and are you on the same network?")
        } finally {
            connection.disconnect()
        }
    }

    internal fun request(system: String, user: String): String = request(endpoint.model, system, user).toString()

    companion object {
        internal fun request(model: String, system: String, user: String): JSONObject = JSONObject()
            .put("model", model)
            .put("temperature", 0.1)
            .put("max_tokens", 300)
            .put("stream", false)
            .put(
                "messages",
                JSONArray()
                    .put(JSONObject().put("role", "system").put("content", system))
                    .put(JSONObject().put("role", "user").put("content", user)),
            )

        internal fun content(body: String): String = try {
            JSONObject(body).getJSONArray("choices").getJSONObject(0).getJSONObject("message").optString("content")
        } catch (_: JSONException) {
            throw BrainError("The model's answer was not in the expected form.")
        }

        internal fun explain(code: Int, body: String): String = when (code) {
            401, 403 -> "The model server refused the key."
            404 -> "The model server doesn't know that model or address."
            429 -> "The model server says you have reached its limit. Try again in a while."
            else -> "The model server answered with error $code: ${body.oneLine(120)}"
        }
    }
}
