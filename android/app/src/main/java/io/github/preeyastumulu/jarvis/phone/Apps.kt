package io.github.preeyastumulu.jarvis.phone

import android.content.Context
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.content.res.Resources
import android.os.SystemClock
import io.github.preeyastumulu.jarvis.core.AppNames
import java.util.Locale

/** The apps you can open from your home screen. */
class Apps(private val context: Context) {
    /** [english]: on a phone in Hindi, "Settings" is called something else, and people say both. */
    data class Entry(val name: String, val packageName: String, val english: String = name)

    @Volatile
    private var known: List<Entry> = emptyList()
    private var readAt = 0L

    /** Kept for half a minute: reading every name takes a moment on a slow phone. */
    @Synchronized
    private fun installed(again: Boolean = false): List<Entry> {
        val now = SystemClock.elapsedRealtime()
        if (again || known.isEmpty() || now - readAt > FRESH_MILLIS) {
            val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
            @Suppress("DEPRECATION")
            known = context.packageManager.queryIntentActivities(launcher, 0).map {
                val name = it.loadLabel(context.packageManager).toString()
                Entry(name, it.activityInfo.packageName, english(it.activityInfo) ?: name)
            }
            readAt = now
        }
        return known
    }

    private fun english(app: ActivityInfo): String? {
        val label = if (app.labelRes != 0) app.labelRes else app.applicationInfo.labelRes
        if (label == 0 || Locale.getDefault().language == "en") return null
        return try {
            val there = context.createPackageContext(app.packageName, 0)
            val spoken = Configuration(there.resources.configuration).apply { setLocale(Locale.ENGLISH) }
            there.createConfigurationContext(spoken).getString(label)
        } catch (_: PackageManager.NameNotFoundException) {
            null
        } catch (_: Resources.NotFoundException) {
            null
        }
    }

    fun names(): List<String> = installed().flatMap { listOf(it.name, it.english) }.distinct()

    /** What it is called below its icon, which is the name you know. Nothing when a package has several
     *  icons, such as the phone and its contacts. */
    fun nameOf(packageName: String): String? {
        fun names(of: List<Entry>) = of.filter { it.packageName == packageName }.map { it.name }.distinct()
        return names(known).ifEmpty { names(installed()) }.singleOrNull()
    }

    /** The app that is called exactly this. */
    fun named(said: String): Entry? {
        val name = said.trim(' ', '.', '!', '?')
        return installed().firstOrNull { it.name.equals(name, ignoreCase = true) || it.english.equals(name, ignoreCase = true) }
    }

    fun find(said: String): Entry? = best(said, installed()) ?: best(said, installed(again = true)) // it may be new

    private fun best(said: String, apps: List<Entry>): Entry? {
        val called = LinkedHashMap<String, Entry>()
        for (app in apps) for (name in listOf(app.name, app.english)) called.putIfAbsent(name, app)
        return AppNames.best(said, called.keys)?.let(called::get)
    }

    fun open(entry: Entry): Boolean {
        val intent = context.packageManager.getLaunchIntentForPackage(entry.packageName) ?: return false
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        return true
    }

    private companion object {
        const val FRESH_MILLIS = 30_000L
    }
}
