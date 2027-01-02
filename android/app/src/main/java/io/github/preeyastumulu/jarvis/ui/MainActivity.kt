package io.github.preeyastumulu.jarvis.ui

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import io.github.preeyastumulu.jarvis.core.BrainError
import io.github.preeyastumulu.jarvis.core.ChatBrain
import io.github.preeyastumulu.jarvis.core.Endpoint
import io.github.preeyastumulu.jarvis.core.Invitation
import io.github.preeyastumulu.jarvis.core.Pc
import io.github.preeyastumulu.jarvis.phone.Ears
import io.github.preeyastumulu.jarvis.phone.JarvisService
import io.github.preeyastumulu.jarvis.phone.OwnFile
import io.github.preeyastumulu.jarvis.phone.Store

/** The one screen of the app: what is set up, where the model runs, and a box to type in. */
class MainActivity : Activity() {
    private lateinit var store: Store
    private lateinit var service: TextView
    private lateinit var microphone: TextView
    private lateinit var contacts: TextView
    private lateinit var url: EditText
    private lateinit var model: EditText
    private lateinit var key: EditText
    private lateinit var cloud: Switch
    private lateinit var status: TextView
    private lateinit var pc: TextView
    private lateinit var linkButton: TextView
    private lateinit var endButton: TextView
    private lateinit var elsewhere: LinearLayout
    private lateinit var ownFile: OwnFile
    private lateinit var own: TextView
    private lateinit var ownButton: TextView
    private val look = Runnable { showOwn() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = Store(this)
        val page = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20f), dp(24f), dp(20f), dp(40f))
        }
        val scroll = ScrollView(this).apply {
            setBackgroundColor(Look.PANEL)
            clipToPadding = false
            addView(page)
            // Android 15 and later draw apps behind the status and navigation bars.
            setOnApplyWindowInsetsListener { view, insets ->
                @Suppress("DEPRECATION")
                view.setPadding(0, insets.systemWindowInsetTop, 0, insets.systemWindowInsetBottom)
                insets
            }
        }
        setContentView(scroll)

        page.add(Look.text(this, 28f, Look.INK, strong = true).apply { text = "Jarvis" })
        page.add(Look.text(this, 15f, Look.QUIET).apply {
            text = "Tap the orb and say what you want done. Touch the screen, or press volume down, to stop it."
        }, 4f)

        page.add(heading("Turn it on"), 28f)
        service = page.row { explainAccess() }
        microphone = page.row { requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 1) }
        contacts = page.row { requestPermissions(arrayOf(Manifest.permission.READ_CONTACTS), 2) }

        page.add(heading("Your PC"), 28f)
        pc = note("")
        page.add(pc)
        linkButton = Look.button(this, "Link with your PC", true) { startActivityForResult(Intent(this, ScanActivity::class.java), SCAN) }
        page.add(linkButton, 14f)
        endButton = Look.button(this, "End the link", false) { end() }
        page.add(endButton, 14f)

        elsewhere = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        page.add(elsewhere, 28f)
        elsewhere.add(heading("Or another model"), 0f)
        elsewhere.add(note("Without a linked PC, Jarvis sends your request and the text on your screen to the model you choose here."))
        url = elsewhere.field("Address, for example http://192.168.1.20:11434/v1", store.endpoint.url, InputType.TYPE_TEXT_VARIATION_URI)
        model = elsewhere.field("Model, for example qwen3:4b", store.endpoint.model, InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS)
        key = elsewhere.field(if (store.apiKey.isEmpty()) "API key, if the server needs one" else "API key is saved. Type to replace it.", "", InputType.TYPE_TEXT_VARIATION_PASSWORD)
        cloud = Switch(this).apply {
            text = "Let this cloud service see the text on my screen"
            setTextColor(Look.INK)
            textSize = 15f
            minHeight = dp(48f)
            isChecked = store.endpoint.cloudAllowed.isNotEmpty()
        }
        elsewhere.add(cloud, 8f)
        elsewhere.add(note("Off is the safe choice. A model on your own Wi-Fi never needs it. Turned on, it counts for that one server only."))
        elsewhere.add(Look.button(this, "Save and test", true) { save() }, 14f)
        status = note("")
        elsewhere.add(status, 8f)

        page.add(heading("With no network"), 28f)
        page.add(note(
            "Opening apps, timers, alarms, the torch, and the volume never need one. For questions and tasks when your PC " +
                "can't be reached, this phone can have a small model of its own: Gemma 4 E2B, 2.5 GB from huggingface.co, " +
                "fetched once and only over Wi-Fi. What you ask it stays on this phone.",
        ))
        ownFile = OwnFile(this, store)
        own = note("")
        page.add(own, 8f)
        ownButton = Look.button(this, GET, true) { ownPressed() }
        page.add(ownButton, 14f)
        val ears = Ears(this)
        if (ears.canFetchPack) {
            page.add(Look.button(this, "Get the speech pack", false) {
                ears.fetchPack()
                own.text = "Android now fetches what it needs to hear you with no network, or has it already."
            }, 14f)
        }

        page.add(heading("Type instead"), 28f)
        val command = page.field("What should I do?", "", InputType.TYPE_TEXT_FLAG_CAP_SENTENCES)
        command.imeOptions = EditorInfo.IME_ACTION_GO
        fun go() {
            val jarvis = JarvisService.running
            val text = command.text.toString().trim()
            if (jarvis == null) return explainAccess()
            if (text.isEmpty()) return
            command.setText("")
            moveTaskToBack(true) // the task is about your other apps, not this one
            jarvis.command(text)
        }
        command.setOnEditorActionListener { _, action, _ -> (action == EditorInfo.IME_ACTION_GO).also { if (it) go() } }
        page.add(Look.button(this, "Go", true) { go() }, 12f)

        page.add(heading("Replies"), 28f)
        page.add(Switch(this).apply {
            text = "Say replies aloud"
            setTextColor(Look.INK)
            textSize = 15f
            minHeight = dp(48f)
            isChecked = store.speak
            setOnCheckedChangeListener { _, on -> store.speak = on }
        })

        page.add(heading("What it never does"), 28f)
        page.add(note(
            "It stays out of banking, payment, password, and authenticator apps, and out of permission prompts. " +
                "It never reads or fills password fields. Sending, calling, buying, and deleting always wait for your Yes. " +
                "It reads the screen only while a task you started is running, and keeps no record of it.",
        ))
    }

    override fun onResume() {
        super.onResume()
        refresh()
        showLink()
        showOwn()
    }

    override fun onPause() {
        super.onPause()
        own.removeCallbacks(look)
    }

    // The phone's own model

    private fun showOwn() {
        own.removeCallbacks(look)
        val now = ownFile.now()
        own.text = now.words
        own.visibility = if (now.words.isEmpty()) View.GONE else View.VISIBLE
        ownButton.text = when (now.state) {
            OwnFile.State.NONE -> GET
            OwnFile.State.COMING -> "Stop fetching it"
            else -> "Remove it"
        }
        ownButton.visibility = if (now.state == OwnFile.State.CHECKING) View.GONE else View.VISIBLE
        if (now.state == OwnFile.State.COMING || now.state == OwnFile.State.CHECKING) own.postDelayed(look, 1_000)
    }

    private fun ownPressed() {
        if (ownFile.now().state != OwnFile.State.NONE) ownFile.remove()
        else ownFile.problem()?.let { store.trouble = it } ?: ownFile.fetch()
        showOwn()
    }

    // The PC

    private fun showLink(words: String? = null) {
        val link = store.link
        linkButton.visibility = if (link == null) View.VISIBLE else View.GONE
        endButton.visibility = if (link == null) View.GONE else View.VISIBLE
        elsewhere.visibility = linkButton.visibility
        pc.text = words ?: when (link) {
            null -> "Say \"link my phone\" to Jarvis on the PC, and scan the code it shows. This phone then uses the PC's model and " +
                "what Jarvis remembers about you, and your screen goes nowhere else."
            else -> "Linked with ${link.pc}. Questions are answered there, and tasks on this phone use its model."
        }
        if (link == null || words != null) return
        off("${link.pc} answers. Questions go there, and tasks on this phone use its model.") {
            Pc(link) { moved -> if (store.link != null) store.link = moved }.hello()
        }
    }

    @Deprecated("The way with androidx needs androidx")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == SCAN && resultCode == RESULT_OK) data?.getStringExtra(ScanActivity.CODE)?.let(::invited)
    }

    /** The code was read. Nothing is sent before your yes. */
    internal fun invited(text: String) {
        val invitation = Invitation.parse(text) ?: return
        AlertDialog.Builder(this)
            .setTitle("Link with ${invitation.pc}?")
            .setMessage("What you ask, and the text on this phone's screen while a task runs, then go to that PC. Only say yes to a code on your own PC.")
            .setPositiveButton("Link") { _, _ ->
                showLink("Linking with ${invitation.pc}...")
                off(null) { store.link = Pc.link(invitation, "${Build.MANUFACTURER.replaceFirstChar { it.uppercase() }} ${Build.MODEL}") }
            }
            .setNegativeButton("Not now", null)
            .show()
    }

    private fun end() {
        val link = store.link ?: return
        store.link = null
        showLink()
        Thread {
            try {
                Pc(link).leave()
            } catch (_: BrainError) {
                // It is not there now. On its page with the code you can end the link too.
            }
        }.start()
    }

    /** Something with the network, and then what to say about it. */
    private fun off(good: String?, what: () -> Unit) = Thread {
        val said = try {
            what()
            good
        } catch (e: BrainError) {
            e.message
        }
        runOnUiThread { if (!isDestroyed) showLink(said) }
    }.start()

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        val refused = grantResults.isNotEmpty() && grantResults[0] != PackageManager.PERMISSION_GRANTED
        if (refused && !shouldShowRequestPermissionRationale(permissions[0])) openAppInfo() // Android won't ask again
        refresh()
    }

    private fun refresh(tries: Int = 5) {
        // Some phones end every app to save the battery. Android then only says that it is on.
        val lost = JarvisService.running == null && JarvisService.isOn(this)
        if (lost && tries > 0) service.postDelayed({ if (!isDestroyed) refresh(tries - 1) }, 1000) // or it is just starting
        val turn = if (lost && tries == 0) "1. Android ended Jarvis. Turn it off and on again" else "1. Turn on Jarvis in Accessibility"
        mark(service, JarvisService.running != null, "Jarvis can work on this phone", turn)
        mark(microphone, has(Manifest.permission.RECORD_AUDIO), "Jarvis can hear you", "2. Allow the microphone")
        mark(contacts, has(Manifest.permission.READ_CONTACTS), "Jarvis can find people to call", "3. Allow contacts (only for \"call Amma\")")
    }

    private fun has(permission: String) = checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun mark(row: TextView, done: Boolean, yes: String, no: String) {
        row.text = if (done) "\u2713  $yes" else no
        row.setTextColor(if (done) Look.QUIET else Look.INK)
        row.background = Look.shape(this, if (done) Look.PANEL else Look.SOFT, 16f, Look.EDGE)
        row.isEnabled = !done
    }

    /** Said before Android's own screen, so you know what you are turning on and why. */
    private fun explainAccess() {
        AlertDialog.Builder(this)
            .setTitle("What this allows")
            .setMessage(
                "Jarvis uses Android's Accessibility access to read what is on the screen and to tap and type for you. " +
                    "It does so only while a task you started is running. The text on the screen goes to your PC, or to the " +
                    "model you set up in this app, and nowhere else.\n\n" +
                    "If Android says the setting is restricted: open App info, tap the three dots, choose Allow restricted " +
                    "settings, and come back here.",
            )
            .setPositiveButton("Open Accessibility") { _, _ -> startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
            .setNeutralButton("App info") { _, _ -> openAppInfo() }
            .setNegativeButton("Not now", null)
            .show()
    }

    private fun openAppInfo() =
        startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))

    private fun save() {
        val typed = Endpoint(url.text.toString(), model.text.toString())
        // The switch is a yes to this one server. Another address needs a new yes.
        val before = store.endpoint
        val moved = before.host != typed.host && before.cloudAllowed.isNotEmpty()
        if (moved) cloud.isChecked = false
        val endpoint = typed.copy(cloudAllowed = if (cloud.isChecked && !typed.isOwn) typed.host.orEmpty() else "")
        store.endpoint = endpoint
        key.text.toString().trim().takeIf { it.isNotEmpty() }?.let {
            store.apiKey = it
            key.setText("")
            key.hint = "API key is saved. Type to replace it."
        }
        endpoint.problem()?.let { return say(it) }
        say("Asking ${endpoint.model}...")
        val brain = ChatBrain(endpoint, store.apiKey)
        Thread {
            val result = try {
                brain.reply("Reply with the single word ready.", "Are you there?")
                "It works: ${endpoint.model} answered."
            } catch (e: BrainError) {
                e.message.orEmpty()
            }
            runOnUiThread { if (!isDestroyed) say(result) }
        }.start()
    }

    private fun say(text: String) {
        status.text = text
        status.setTextColor(Look.INK)
    }

    private companion object {
        const val SCAN = 7
        const val GET = "Get the model (2.5 GB)"
    }

    // Small helpers for the page

    private fun dp(value: Float) = Look.dp(this, value)
    private fun heading(words: String) = Look.text(this, 17f, Look.AMBER, strong = true).apply { text = words }
    private fun note(words: String) = Look.text(this, 14f, Look.QUIET).apply { text = words; setLineSpacing(0f, 1.15f) }

    private fun LinearLayout.add(view: View, top: Float = 6f) {
        addView(view, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(top) })
    }

    private fun LinearLayout.row(tapped: () -> Unit): TextView {
        val row = Look.text(this@MainActivity, 15f, Look.INK).apply {
            minHeight = dp(52f)
            gravity = android.view.Gravity.CENTER_VERTICAL
            setPadding(dp(16f), dp(10f), dp(16f), dp(10f))
            isClickable = true
            isFocusable = true
            setOnClickListener { tapped() }
        }
        add(row, 10f)
        return row
    }

    private fun LinearLayout.field(hint: String, value: String, type: Int): EditText {
        val box = EditText(this@MainActivity).apply {
            this.hint = hint
            setText(value)
            textSize = 15f
            setTextColor(Look.INK)
            setHintTextColor(Look.QUIET)
            inputType = InputType.TYPE_CLASS_TEXT or type
            minHeight = dp(52f)
            setPadding(dp(16f), dp(10f), dp(16f), dp(10f))
            background = Look.shape(this@MainActivity, Look.SOFT, 16f)
        }
        add(box, 10f)
        return box
    }
}
