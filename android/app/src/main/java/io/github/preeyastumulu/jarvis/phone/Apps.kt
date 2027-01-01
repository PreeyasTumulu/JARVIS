package io.github.preeyastumulu.jarvis.phone

import android.content.Context
import android.content.Intent
import io.github.preeyastumulu.jarvis.core.AppNames

/** The apps you can open from your home screen. */
class Apps(private val context: Context) {
    data class Entry(val name: String, val packageName: String)

    private fun installed(): List<Entry> {
        val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        @Suppress("DEPRECATION")
        return context.packageManager.queryIntentActivities(launcher, 0).map {
            Entry(it.loadLabel(context.packageManager).toString(), it.activityInfo.packageName)
        }
    }

    fun names(): List<String> = installed().map { it.name }

    fun find(said: String): Entry? {
        val apps = installed()
        val name = AppNames.best(said, apps.map { it.name }) ?: return null
        return apps.first { it.name == name }
    }

    fun open(entry: Entry): Boolean {
        val intent = context.packageManager.getLaunchIntentForPackage(entry.packageName) ?: return false
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        return true
    }
}
