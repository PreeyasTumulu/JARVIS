package io.github.preeyastumulu.jarvis.phone

import android.Manifest
import android.accessibilityservice.AccessibilityService
import android.app.SearchManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.hardware.camera2.CameraAccessException
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.provider.AlarmClock
import android.provider.ContactsContract
import android.util.Log
import io.github.preeyastumulu.jarvis.core.AppNames
import io.github.preeyastumulu.jarvis.core.Policy
import io.github.preeyastumulu.jarvis.core.Quick
import io.github.preeyastumulu.jarvis.core.Verdict
import java.time.LocalDate
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Quick commands through Android's own doors: no model, no screen reading, no tapping. */
class Actions(private val service: AccessibilityService, private val apps: Apps) {
    /** Does it and returns what to say. */
    fun run(command: Quick): String = try {
        perform(command)
    } catch (_: ActivityNotFoundException) {
        "There is no app on this phone for that."
    } catch (e: RuntimeException) { // makers of phones change things; that must not end Jarvis
        Log.w("Jarvis", "a quick command failed", e)
        "That didn't work on this phone."
    }

    private fun perform(command: Quick): String = when (command) {
        is Quick.OpenApp -> {
            val app = apps.find(command.name)
            if (app == null) "I couldn't find an app called ${command.name}." else openApp(app)
        }
        is Quick.Timer -> {
            start(
                Intent(AlarmClock.ACTION_SET_TIMER)
                    .putExtra(AlarmClock.EXTRA_LENGTH, command.seconds)
                    .putExtra(AlarmClock.EXTRA_MESSAGE, command.label)
                    .putExtra(AlarmClock.EXTRA_SKIP_UI, true),
            )
            "Timer set for ${duration(command.seconds)}."
        }
        is Quick.Alarm -> alarm(command)
        is Quick.Torch -> torch(command.on)
        is Quick.Volume -> volume(command.percent)
        is Quick.Louder -> {
            val max = sound.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
            val step = (max / 7).coerceAtLeast(1)
            val wanted = (sound.getStreamVolume(AudioManager.STREAM_MUSIC) + if (command.up) step else -step).coerceIn(0, max)
            volume(Math.round(100f * wanted / max))
        }
        is Quick.Mute -> {
            val how = if (command.on) AudioManager.ADJUST_MUTE else AudioManager.ADJUST_UNMUTE
            sound.adjustStreamVolume(AudioManager.STREAM_MUSIC, how, AudioManager.FLAG_SHOW_UI)
            if (command.on) "Muted." else "The sound is on again."
        }
        is Quick.Navigate -> {
            val app = apps.named(command.place) // "take me to WhatsApp"
            if (app != null) {
                openApp(app)
            } else {
                start(Intent(Intent.ACTION_VIEW, Uri.parse("google.navigation:q=" + Uri.encode(command.place))))
                "Here is the way to ${command.place}."
            }
        }
        is Quick.Missing -> command.say
        Quick.Battery -> {
            val battery = service.getSystemService(Context.BATTERY_SERVICE) as BatteryManager
            val percent = battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
            "Your phone is at $percent percent${if (battery.isCharging) " and charging" else ""}."
        }
        is Quick.Search -> {
            start(Intent(Intent.ACTION_WEB_SEARCH).putExtra(SearchManager.QUERY, command.query))
            "Here is what I found."
        }
        is Quick.Dial -> dial(command.who)
        Quick.Back -> global(AccessibilityService.GLOBAL_ACTION_BACK, "")
        Quick.Home -> global(AccessibilityService.GLOBAL_ACTION_HOME, "")
        Quick.Recents -> global(AccessibilityService.GLOBAL_ACTION_RECENTS, "")
        Quick.Notifications -> global(AccessibilityService.GLOBAL_ACTION_NOTIFICATIONS, "")
        Quick.Screenshot ->
            if (Build.VERSION.SDK_INT >= 28) global(AccessibilityService.GLOBAL_ACTION_TAKE_SCREENSHOT, "Got it.")
            else "This Android version doesn't let me take screenshots."
        Quick.Lock ->
            if (Build.VERSION.SDK_INT >= 28) global(AccessibilityService.GLOBAL_ACTION_LOCK_SCREEN, "")
            else "This Android version doesn't let me lock the phone."
        Quick.Stop -> "Stopped."
        Quick.Time -> LocalTime.now().let { "It's ${clock(it.hour, it.minute)}." }
        Quick.Date -> "It's ${LocalDate.now().format(DateTimeFormatter.ofPattern("EEEE, d MMMM", Locale.ENGLISH))}."
    }

    private val sound get() = service.getSystemService(Context.AUDIO_SERVICE) as AudioManager

    private fun alarm(wanted: Quick.Alarm): String {
        val at = clock(wanted.hour, wanted.minute)
        if (wanted.tomorrow && LocalTime.of(wanted.hour, wanted.minute).isAfter(LocalTime.now())) {
            start(Intent(AlarmClock.ACTION_SHOW_ALARMS))
            return "The next $at is today, and I can only set the next one. Here is your clock, so you can pick tomorrow."
        }
        start(
            Intent(AlarmClock.ACTION_SET_ALARM)
                .putExtra(AlarmClock.EXTRA_HOUR, wanted.hour)
                .putExtra(AlarmClock.EXTRA_MINUTES, wanted.minute)
                .putExtra(AlarmClock.EXTRA_SKIP_UI, true),
        )
        return "Alarm set for $at."
    }

    /** Opening a banking app when you ask is fine: Jarvis opens it and then keeps out of it. */
    fun openApp(app: Apps.Entry): String {
        if (!apps.open(app)) return "${app.name} would not open."
        val hands = Policy.app(app.packageName, app.name).verdict == Verdict.BLOCK
        return if (hands) "Here is ${app.name}. I keep out of it, so the rest is yours." else "Opening ${app.name}."
    }

    /** Where two apps can do it and you never chose one, Android shows a list and waits for a finger.
     *  Then the one that came with the phone does it. */
    private fun start(intent: Intent) {
        val packages = service.packageManager
        @Suppress("DEPRECATION")
        val able = packages.queryIntentActivities(intent, PackageManager.MATCH_DEFAULT_ONLY).map { it.activityInfo }.filter { it.exported }
        @Suppress("DEPRECATION")
        val chosen = packages.resolveActivity(intent, PackageManager.MATCH_DEFAULT_ONLY)?.activityInfo?.packageName
        if (able.size > 1 && able.none { it.packageName == chosen }) { // so that is Android's own list
            val one = able.firstOrNull { it.applicationInfo.flags and ApplicationInfo.FLAG_SYSTEM != 0 } ?: able.first()
            intent.setClassName(one.packageName, one.name)
        }
        service.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    private fun global(action: Int, say: String) = if (service.performGlobalAction(action)) say else "Android refused that."

    private fun torch(on: Boolean): String {
        val cameras = service.getSystemService(Context.CAMERA_SERVICE) as CameraManager
        return try {
            val id = cameras.cameraIdList.firstOrNull {
                cameras.getCameraCharacteristics(it).get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            } ?: return "This phone has no torch."
            cameras.setTorchMode(id, on)
            if (on) "The torch is on." else "The torch is off."
        } catch (_: CameraAccessException) {
            "The camera is in use, so I can't reach the torch."
        }
    }

    private fun volume(percent: Int): String {
        val max = sound.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        sound.setStreamVolume(AudioManager.STREAM_MUSIC, Math.round(max * percent / 100f), AudioManager.FLAG_SHOW_UI)
        return "Volume at $percent percent."
    }

    /** Opens the dialer with the number filled in. You press the call button yourself. */
    private fun dial(who: String): String {
        val digits = who.filter { it.isDigit() || it == '+' }
        if (digits.length >= 3 && who.none { it.isLetter() }) {
            start(Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", digits, null)))
            return "Press call when you're ready."
        }
        if (service.checkSelfPermission(Manifest.permission.READ_CONTACTS) != PackageManager.PERMISSION_GRANTED) {
            return "Allow contacts in the Jarvis app, so I can find $who."
        }
        val people = contacts()
        val name = AppNames.best(who, people.keys) ?: return "I couldn't find $who in your contacts."
        start(Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", people.getValue(name), null)))
        return "Here is $name. Press call when you're ready."
    }

    private fun contacts(): Map<String, String> {
        val columns = arrayOf(
            ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
            ContactsContract.CommonDataKinds.Phone.NUMBER,
        )
        val people = LinkedHashMap<String, String>()
        service.contentResolver.query(ContactsContract.CommonDataKinds.Phone.CONTENT_URI, columns, null, null, null)?.use {
            while (it.moveToNext()) {
                val name = it.getString(0) ?: continue
                val number = it.getString(1) ?: continue
                if (name !in people) people[name] = number
            }
        }
        return people
    }

    companion object {
        fun duration(seconds: Int): String {
            val parts = listOf(seconds / 3600 to "hour", seconds % 3600 / 60 to "minute", seconds % 60 to "second")
            return parts.filter { it.first > 0 }.joinToString(" ") { "${it.first} ${it.second}${if (it.first == 1) "" else "s"}" }
        }

        fun clock(hour: Int, minute: Int): String {
            val h = if (hour % 12 == 0) 12 else hour % 12
            return "$h:${minute.toString().padStart(2, '0')} ${if (hour < 12) "AM" else "PM"}"
        }
    }
}
