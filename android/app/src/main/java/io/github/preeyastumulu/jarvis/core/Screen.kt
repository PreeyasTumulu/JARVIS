package io.github.preeyastumulu.jarvis.core

/** Something on the screen that can be read, tapped, or typed into. */
data class Item(
    val id: Int,
    val kind: String, // button, field, switch, item, text
    val label: String, // what a person sees or a screen reader says; empty when it has no name
    val tappable: Boolean = false,
    val editable: Boolean = false,
    val password: Boolean = false,
    val scrollable: Boolean = false,
    val checked: Boolean? = null,
    val value: String = "", // what a field holds now
)

/** One look at the screen. */
data class Screen(val packageName: String, val appName: String, val items: List<Item>, val madeAs: String = appName) {
    fun find(id: Int): Item? = items.firstOrNull { it.id == id }

    /**
     * What the model is shown: numbered things it can act on and the plain text between them.
     * Password fields never appear, and one-time codes and secrets are hidden.
     */
    fun describe(maxChars: Int = MAX_CHARS): String {
        val out = StringBuilder("App: ").append(appName).append('\n')
        for (item in items) {
            if (item.password) continue
            val label = Secrets.hide(item.label).oneLine(MAX_LABEL)
            val value = Secrets.hide(item.value).oneLine(MAX_LABEL)
            val line = when {
                item.editable -> "[${item.id}] field \"$label\"" + if (value.isEmpty()) "" else " contains \"$value\""
                item.tappable -> "[${item.id}] ${item.kind} \"${label.ifEmpty { "(no name)" }}\"" + when (item.checked) {
                    true -> " (on)"
                    false -> " (off)"
                    null -> ""
                }
                item.scrollable -> "[${item.id}] scrollable list"
                label.isNotEmpty() -> label
                else -> continue
            }
            if (out.length + line.length > maxChars) {
                out.append("(more below; scroll to see it)\n")
                break
            }
            out.append(line).append('\n')
        }
        return out.toString()
    }

    companion object {
        const val MAX_CHARS = 5000
        const val MAX_LABEL = 120
    }
}

fun String.oneLine(limit: Int): String {
    val flat = trim().replace(Regex("\\s+"), " ")
    return if (flat.length <= limit) flat else flat.take(limit - 3).trimEnd() + "..."
}

/** Values the model never needs to see: one-time codes, card numbers, keys. */
object Secrets {
    private const val HIDDEN = "[hidden]"
    private val codeNear = Regex(
        "(?i)(otp|one[- ]time|verification|security|login|sign[- ]?in|passcode|\\bpin\\b|\\bcode\\b|cvv)" +
            "([^0-9]{0,40})(\\d[\\d -]{2,8}\\d)",
    )
    private val codeBefore = Regex("(?i)\\b(\\d{4,8})(\\s+(?:is|as)\\s+(?:your|the)\\b[^.]{0,40}(?:otp|code|pin|password))")
    private val card = Regex("\\b(?:\\d[ -]?){13,19}\\b")
    private val key = Regex("\\b(?:sk|gsk|ghp|gho|xoxb|AIza)[-_A-Za-z0-9]{16,}\\b")

    fun hide(text: String): String = text
        .replace(key, HIDDEN)
        .replace(card, HIDDEN)
        .replace(codeBefore) { HIDDEN + it.groupValues[2] }
        .replace(codeNear) { it.groupValues[1] + it.groupValues[2] + HIDDEN }
}
