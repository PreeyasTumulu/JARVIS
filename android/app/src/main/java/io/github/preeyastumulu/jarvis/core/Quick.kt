package io.github.preeyastumulu.jarvis.core

/** Short commands the phone can do at once, with no model and no screen reading. */
sealed class Quick {
    data class OpenApp(val name: String) : Quick()
    data class Timer(val seconds: Int, val label: String) : Quick()
    data class Alarm(val hour: Int, val minute: Int) : Quick()
    data class Torch(val on: Boolean) : Quick()
    data class Volume(val percent: Int) : Quick()
    data class Navigate(val place: String) : Quick()
    data class Search(val query: String) : Quick()
    data class Dial(val who: String) : Quick()
    object Back : Quick()
    object Home : Quick()
    object Recents : Quick()
    object Notifications : Quick()
    object Screenshot : Quick()
    object Lock : Quick()
    object Stop : Quick()
    object Time : Quick()
    object Date : Quick()

    companion object {
        private val number = mapOf(
            "a" to 1, "an" to 1, "one" to 1, "two" to 2, "three" to 3, "four" to 4, "five" to 5, "six" to 6,
            "seven" to 7, "eight" to 8, "nine" to 9, "ten" to 10, "fifteen" to 15, "twenty" to 20,
            "thirty" to 30, "forty" to 40, "forty five" to 45, "fifty" to 50, "sixty" to 60, "ninety" to 90,
        )
        private const val AMOUNT = "(\\d+|[a-z]+(?: five)?)"
        private val timer = Regex("(?:set |start )?(?:a |an )?(?:timer (?:for|of) $AMOUNT (second|minute|hour)s?|$AMOUNT (second|minute|hour)s? timer)(?: (?:for|called) (.+))?")
        private val alarm = Regex("(?:set (?:an? )?alarm|wake me(?: up)?) (?:for|at) (\\d{1,2})(?:[:. ](\\d{2}))? ?(am|pm)?")
        private val volume = Regex("(?:set (?:the )?)?volume (?:to |at )?(\\d{1,3})(?: percent)?")
        private val torch = Regex("(?:turn |switch )?(?:the )?(?:torch|flashlight) (on|off)|(?:turn|switch) (on|off) (?:the )?(?:torch|flashlight)")
        private val navigate = Regex("(?:navigate|directions|take me|drive) to (.+)")
        private val search = Regex("(?:search(?: the web)?(?: for)?|google) (.+)")
        private val dial = Regex("(?:call|dial|phone|ring) (.+)")
        private val open = Regex("(?:open|launch|start)(?: up)?(?: the)? (.+?)(?: app)?")

        // "open YouTube and play lofi" is more than opening an app: the model takes it.
        private val more = Regex("\\b(and|then|in|on|with|to)\\b")

        fun parse(said: String): Quick? {
            val text = said.lowercase().trim().removePrefix("hey jarvis").removePrefix("jarvis").trim(' ', ',', '.', '!', '?')
                .removePrefix("please ").removeSuffix(" please").replace("per cent", "percent").replace("%", " percent").replace("  ", " ")
            when (text) {
                "back", "go back" -> return Back
                "home", "go home", "go to the home screen", "home screen" -> return Home
                "recents", "recent apps", "show recent apps", "switch apps" -> return Recents
                "notifications", "show notifications", "show my notifications", "open notifications" -> return Notifications
                "take a screenshot", "screenshot" -> return Screenshot
                "lock the phone", "lock my phone", "lock" -> return Lock
                "stop", "cancel", "never mind" -> return Stop
                "what time is it", "what's the time", "what is the time", "what time is it now" -> return Time
                "what day is it", "what day is it today", "what's the date", "what is the date", "what's today's date",
                "what is today's date", "what's the date today", "what is the date today" -> return Date
            }
            timer.matchEntire(text)?.let { m ->
                val amount = amount(m.groupValues[1].ifEmpty { m.groupValues[3] }) ?: return null
                val unit = m.groupValues[2].ifEmpty { m.groupValues[4] }
                val seconds = amount * when (unit) { "hour" -> 3600; "minute" -> 60; else -> 1 }
                return if (seconds in 1..86_400) Timer(seconds, m.groupValues[5]) else null
            }
            alarm.matchEntire(text)?.let { m ->
                var hour = m.groupValues[1].toInt()
                val minute = m.groupValues[2].ifEmpty { "0" }.toInt()
                if (m.groupValues[3].isNotEmpty() && hour !in 1..12) return null
                if (m.groupValues[3] == "pm" && hour < 12) hour += 12
                if (m.groupValues[3] == "am" && hour == 12) hour = 0
                return if (hour in 0..23 && minute in 0..59) Alarm(hour, minute) else null
            }
            volume.matchEntire(text)?.let { m ->
                return m.groupValues[1].toInt().takeIf { it <= 100 }?.let(::Volume)
            }
            torch.matchEntire(text)?.let { m -> return Torch(m.groupValues[1] + m.groupValues[2] == "on") }
            navigate.matchEntire(text)?.let { return Navigate(it.groupValues[1]) }
            search.matchEntire(text)?.let { m ->
                val query = m.groupValues[1]
                return if (Regex(" (on|in) \\w+$").containsMatchIn(query)) null else Search(query) // "search lofi on youtube"
            }
            dial.matchEntire(text)?.let { m ->
                val who = m.groupValues[1]
                return if (more.containsMatchIn(who)) null else Dial(who) // "call mom on whatsapp"
            }
            open.matchEntire(text)?.let { m ->
                val name = m.groupValues[1]
                return if (more.containsMatchIn(name)) null else OpenApp(name)
            }
            return null
        }

        private fun amount(text: String): Int? = text.toIntOrNull() ?: number[text]
    }
}

/** Finds an installed app by how someone says it. */
object AppNames {
    fun best(said: String, installed: Collection<String>): String? {
        val wanted = simple(said)
        if (wanted.isEmpty()) return null
        return installed.map { it to score(wanted, simple(it)) }
            .filter { it.second >= 0.72 }
            .maxWithOrNull(compareBy({ it.second }, { -it.first.length }))?.first
    }

    private fun simple(name: String) = name.lowercase().filter { it.isLetterOrDigit() || it == ' ' }.trim()

    private fun score(wanted: String, name: String): Double {
        if (name.isEmpty()) return 0.0
        if (wanted == name || wanted.replace(" ", "") == name.replace(" ", "")) return 1.0
        val words = name.split(' ')
        if (wanted.length >= 3 && (words.contains(wanted) || name.startsWith("$wanted "))) return 0.9
        val a = wanted.replace(" ", "")
        val b = name.replace(" ", "")
        return 1.0 - distance(a, b).toDouble() / maxOf(a.length, b.length)
    }

    private fun distance(a: String, b: String): Int {
        var row = IntArray(b.length + 1) { it }
        for (i in 1..a.length) {
            val next = IntArray(b.length + 1)
            next[0] = i
            for (j in 1..b.length) {
                val swap = row[j - 1] + if (a[i - 1] == b[j - 1]) 0 else 1
                next[j] = minOf(swap, row[j] + 1, next[j - 1] + 1)
            }
            row = next
        }
        return row[b.length]
    }
}
