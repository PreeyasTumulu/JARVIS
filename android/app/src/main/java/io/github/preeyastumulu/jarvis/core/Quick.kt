package io.github.preeyastumulu.jarvis.core

import kotlin.math.roundToInt

/** Short commands the phone can do at once, with no model and no screen reading. */
sealed class Quick {
    data class OpenApp(val name: String) : Quick()
    data class Timer(val seconds: Int, val label: String) : Quick()

    /** [tomorrow]: you said so. The clock app only knows "the next 7:00". */
    data class Alarm(val hour: Int, val minute: Int, val tomorrow: Boolean = false) : Quick()
    data class Torch(val on: Boolean) : Quick()
    data class Volume(val percent: Int) : Quick()
    data class Louder(val up: Boolean) : Quick()
    data class Mute(val on: Boolean) : Quick()
    data class Navigate(val place: String) : Quick()
    data class Search(val query: String) : Quick()
    data class Dial(val who: String) : Quick()

    /** Something is missing: what to say next time. */
    data class Missing(val say: String) : Quick()
    object Battery : Quick()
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
        // Made at its first use: while the class itself is being set up, its objects do not exist yet.
        private val whole: Map<String, Quick> by lazy { listOf(
            listOf("back", "go back") to Back,
            listOf("home", "go home", "go to the home screen", "home screen") to Home,
            listOf("recents", "recent apps", "show recent apps", "switch apps") to Recents,
            listOf("notifications", "show notifications", "show my notifications", "open notifications") to Notifications,
            listOf("take a screenshot", "take screenshot", "screenshot") to Screenshot,
            listOf("lock the phone", "lock my phone", "lock the screen", "lock") to Lock,
            listOf("stop", "cancel", "never mind") to Stop,
            listOf("what time is it", "what's the time", "what is the time", "what time is it now", "the time") to Time,
            listOf(
                "what day is it", "what day is it today", "what's the date", "what is the date", "what's today's date",
                "what is today's date", "what's the date today", "what is the date today",
            ) to Date,
            listOf(
                "battery", "battery level", "how much battery is left", "how much battery do i have", "how much battery do i have left",
                "what's my battery", "what's my battery level", "what's the battery", "what's the battery level", "how is my battery",
                "what is my battery level", "what is the battery level", "how much charge is left", "is my phone charging",
            ) to Battery,
            listOf(
                "volume up", "louder", "turn it up", "turn up the volume", "turn the volume up", "increase the volume", "raise the volume",
                "increase volume", "make it louder",
            ) to Louder(true),
            listOf(
                "volume down", "quieter", "turn it down", "turn down the volume", "turn the volume down", "decrease the volume", "lower the volume",
                "reduce the volume", "decrease volume", "make it quieter", "softer",
            ) to Louder(false),
            listOf("mute", "mute the volume", "mute the phone", "mute my phone", "mute the sound", "volume off") to Mute(true),
            listOf("unmute", "unmute the volume", "unmute the phone", "unmute my phone", "unmute the sound", "volume on") to Mute(false),
            listOf("full volume", "max volume", "maximum volume", "volume max", "volume to max", "set the volume to max") to Volume(100),
            listOf("half volume", "volume half", "set the volume to half") to Volume(50),
            listOf("set a timer", "start a timer", "timer", "set timer", "a timer") to
                Missing("For how long? Say, for example, set a timer for ten minutes."),
            listOf("set an alarm", "set alarm", "alarm", "wake me up", "wake me", "an alarm") to
                Missing("For what time? Say, for example, set an alarm for seven."),
        ).flatMap { (words, what) -> words.map { it to what } }.toMap() }

        private val timerFirst = Regex("(?:(?:set|start|create|make|put on) )?(?:me )?(?:an? |the |another )?timer (?:for |of |to )?(.+?)(?: (?:for|called|named) (.+))?")
        private val timerLast = Regex("(?:(?:set|start|create|make|put on) )?(?:me )?(?:an? |the |another )?(.+?) timer(?: (?:for|called|named) (.+))?")
        private val alarm = Regex("(?:(?:(?:set|create|make|put on) )?(?:me )?(?:an? |the |my |another )?alarm(?: clock)?(?: for| at| to)?|wake me(?: up)?(?: at| by)?) (.+)")
        private val alarmLast = Regex("(?:set|create|make|put on) (?:me )?(?:an? |the |another )?(.+) alarm")
        private val volume = Regex("(?:(?:set|turn|put)(?: up| down)? )?(?:the )?volume (?:up |down )?(?:to |at )?(\\d{1,3})(?: percent)?")
        private val torch = Regex("(?:turn |switch |put )?(?:the |my )?(?:torch|flashlight|torchlight) (on|off)|(?:turn|switch|put) (on|off) (?:the |my )?(?:torch|flashlight|torchlight)")
        private val navigate = Regex("(?:navigate|(?:show |give )?(?:me )?(?:the )?directions|take me|drive(?: me)?) to (.+)")
        private val search = Regex("(?:search(?: the web)?(?: for)?|google) (.+)")
        private val dial = Regex("(?:call(?! (?:log|history|back|recording|settings)\\b)|dial|phone(?! (?:battery|settings|number|volume|screen|calls?|book)\\b)|ring) (.+)")
        private val open = Regex("(?:open|launch|start)(?: up)?(?: the| my)? (.+?)(?: app)?")

        // "open YouTube and play lofi" is more than opening an app: the model takes it.
        private val more = Regex("\\b(and|then|in|on|with|to)\\b")

        private val named = Regex("^(?:(?:hey|hi|ok|okay)[, ]+)?jarvis\\b[,.!? ]*")
        private val before = Regex("^(?:(?:please|just|can you|could you|would you|will you|i want you to|i need you to)[, ]+)+")
        private val after = Regex("(?:[, ]+(?:please|for me|now|right now|thanks|thank you|jarvis))+$")

        /** As it was said, without what people put around it. Android writes "7:00 a.m." and "10-minute". */
        private fun plain(said: String): String = said.lowercase()
            .replace(Regex("[\\u00A0\\u202F]"), " ").replace('\u2019', '\'')
            .replace(Regex("(?<=\\d) ?([ap])\\.? ?m\\b\\.?"), " $1m")
            .replace(Regex("(?<=\\w)-(?=(?:second|minute|hour|one|two|three|four|five|six|seven|eight|nine)\\b)"), " ")
            .replace("per cent", "percent").replace("%", " percent")
            .replace(Regex("\\s+"), " ").trim(' ', ',', '.', '!', '?')
            .replace(named, "").replace(before, "").replace(after, "").trim(' ', ',', '.', '!', '?')

        fun parse(said: String): Quick? {
            val text = plain(said)
            whole[text]?.let { return it }
            timed(text)?.let { return it }
            for (shape in listOf(alarm, alarmLast)) shape.matchEntire(text)?.let { m ->
                val time = m.groupValues[1]
                Times.clock(time)?.let { return it }
                return Times.seconds(time.removePrefix("in "))?.let { Timer(it, "") } // "wake me in 20 minutes"
            }
            volume.matchEntire(text)?.let { m ->
                return m.groupValues[1].toInt().takeIf { it <= 100 }?.let(::Volume)
            }
            torch.matchEntire(text)?.let { m -> return Torch(m.groupValues[1] + m.groupValues[2] == "on") }
            navigate.matchEntire(text)?.let { return Navigate(asSaid(it.groupValues[1], said)) }
            search.matchEntire(text)?.let { m ->
                val query = m.groupValues[1]
                return if (Regex(" (on|in) \\w+$").containsMatchIn(query)) null else Search(asSaid(query, said)) // "search lofi on youtube"
            }
            dial.matchEntire(text)?.let { m ->
                val who = m.groupValues[1]
                return if (more.containsMatchIn(who)) null else Dial(asSaid(who, said)) // "call mom on whatsapp"
            }
            open.matchEntire(text)?.let { m ->
                val name = m.groupValues[1]
                return if (more.containsMatchIn(name)) null else OpenApp(asSaid(name, said))
            }
            return null
        }

        /** With its capitals, for what is said back: "Amma", and not "amma". */
        private fun asSaid(name: String, said: String): String {
            val at = said.lastIndexOf(name, ignoreCase = true)
            return if (at < 0) name else said.substring(at, at + name.length)
        }

        private fun timed(text: String): Timer? {
            for (shape in listOf(timerFirst, timerLast)) {
                val found = shape.matchEntire(text) ?: continue
                val (time, label) = found.destructured
                Times.seconds(time)?.let { return Timer(it, label) }
                Times.seconds(label)?.let { return Timer(it, time) } // "a timer for pasta for 9 minutes"
            }
            return null
        }
    }
}

/** Times as they are said: every word has to be known, or it is no time. */
object Times {
    private val ones = listOf(
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
        "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
    )
    private val tens = listOf("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
    private const val WORDS = "\\d+(?:\\.\\d+)?|[a-z]+(?: (?:one|two|three|four|five|six|seven|eight|nine))?"
    private val part = Regex("^(?:and )?($WORDS)( and a half)? (hour|hr|minute|min|second|sec)s?\\b ?")
    private val half = Regex("^and a half\\b ?")

    fun number(said: String): Double? {
        said.toDoubleOrNull()?.let { return it }
        if (said == "a" || said == "an") return 1.0
        if (said in ones) return ones.indexOf(said).toDouble()
        val words = said.split(' ')
        val ten = tens.indexOf(words[0])
        if (ten < 0) return null
        val one = if (words.size == 1) 0 else ones.indexOf(words[1])
        return if (words.size > 2 || one !in 0..9) null else (ten + 2) * 10.0 + one
    }

    /** "1 hour and 20 minutes", "an hour and a half", "half an hour", in seconds. */
    fun seconds(said: String): Int? {
        var left = said.trim().replace(Regex("^(?:a )?quarter (?:of an? )?hour$"), "15 minutes")
            .replace(Regex("^half an? hour$|^half hour$"), "30 minutes").replace(Regex("^half an? minute$"), "30 seconds")
        var total = 0.0
        var unit = 0
        if (left.isEmpty()) return null
        while (left.isNotEmpty()) {
            val more = half.find(left)
            if (more != null && unit > 0) {
                total += unit / 2.0
                left = left.substring(more.value.length)
                unit = 0
                continue
            }
            val found = part.find(left) ?: return null
            val amount = number(found.groupValues[1]) ?: return null
            unit = when (found.groupValues[3][0]) { 'h' -> 3600; 'm' -> 60; else -> 1 }
            total += (amount + if (found.groupValues[2].isEmpty()) 0.0 else 0.5) * unit
            left = left.substring(found.value.length)
        }
        return total.roundToInt().takeIf { it in 1..86_400 }
    }

    private val day = Regex("\\btomorrow\\b")
    private val partOfDay = Regex("\\b(?:in the |this )?(morning|afternoon|evening)\\b|\\b(?:at )?night\\b|\\btonight\\b")
    private val digits = Regex("(\\d{1,2})(?:[:. ]?(\\d{2}))?(?: (am|pm))?") // "630" too
    private val spoken = Regex("(?:(half|quarter) (past|to) )?([a-z]+|\\d{1,2})(?: (fifteen|thirty|forty five))?(?: (am|pm))?")

    /** "6:30 am", "half past six tomorrow", "7 in the evening". An alarm at "7" is in the morning. */
    fun clock(said: String): Quick.Alarm? {
        val tomorrow = day.containsMatchIn(said)
        val time = partOfDay.find(said)?.value.orEmpty()
        val text = said.replace(day, " ").replace(partOfDay, " ").replace(Regex("\\bo'?clock\\b"), " ")
            .replace(Regex("\\s+"), " ").trim().removePrefix("at ").removePrefix("for ").removeSuffix(" at")
        var hour: Int
        var minute: Int
        var half: String // am, pm, or nothing said
        val inDigits = digits.matchEntire(text)
        if (inDigits != null) {
            hour = inDigits.groupValues[1].toInt()
            minute = inDigits.groupValues[2].ifEmpty { "0" }.toInt()
            half = inDigits.groupValues[3]
        } else {
            val (fraction, side, name, extra, meridiem) = (spoken.matchEntire(text) ?: return null).destructured
            half = meridiem
            hour = when (name) {
                "noon" -> 12.also { half = "pm" }
                "midnight" -> 12.also { half = "am" }
                else -> number(name)?.toInt() ?: return null
            }
            minute = when (extra) { "fifteen" -> 15; "thirty" -> 30; "forty five" -> 45; else -> 0 }
            if (fraction.isNotEmpty()) {
                if (minute > 0 || (fraction == "half" && side == "to")) return null // nobody agrees on "half to"
                minute = if (fraction == "half") 30 else if (side == "to") 45 else 15
                if (side == "to") {
                    if (hour == 12 && half.isNotEmpty()) half = if (half == "am") "pm" else "am" // before noon
                    hour = if (hour == 1) 12 else hour - 1
                }
            }
        }
        if (minute !in 0..59 || hour !in 0..23 || (half.isNotEmpty() && hour !in 1..12)) return null
        if (half.isEmpty() && hour in 1..12) {
            half = when {
                time.contains("morning") -> "am"
                time.contains("night") -> if (hour == 12 || hour < 5) "am" else "pm"
                time.isNotEmpty() -> "pm"
                else -> if (hour in 3..11) "am" else "pm"
            }
        }
        val of24 = when (half) { "am" -> hour % 12; "pm" -> hour % 12 + 12; else -> hour }
        return Quick.Alarm(of24, minute, tomorrow)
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
