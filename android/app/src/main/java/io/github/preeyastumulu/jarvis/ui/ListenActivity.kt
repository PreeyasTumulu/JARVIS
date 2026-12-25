package io.github.preeyastumulu.jarvis.ui

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import io.github.preeyastumulu.jarvis.phone.JarvisService

/** Starts listening from the assistant gesture (Settings, Default apps, Digital assistant) or a
 *  shortcut. It has no picture of its own: the orb takes over. */
class ListenActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val jarvis = JarvisService.running
        if (jarvis == null) startActivity(Intent(this, MainActivity::class.java)) else jarvis.listen()
        finish()
    }
}
