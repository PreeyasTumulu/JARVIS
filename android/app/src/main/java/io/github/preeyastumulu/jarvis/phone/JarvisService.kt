package io.github.preeyastumulu.jarvis.phone

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.graphics.Path
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.view.KeyEvent
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import io.github.preeyastumulu.jarvis.core.Answer
import io.github.preeyastumulu.jarvis.core.Backup
import io.github.preeyastumulu.jarvis.core.Brain
import io.github.preeyastumulu.jarvis.core.ChatBrain
import io.github.preeyastumulu.jarvis.core.ForPc
import io.github.preeyastumulu.jarvis.core.Hands
import io.github.preeyastumulu.jarvis.core.Job
import io.github.preeyastumulu.jarvis.core.OrbState
import io.github.preeyastumulu.jarvis.core.Outcome
import io.github.preeyastumulu.jarvis.core.Pc
import io.github.preeyastumulu.jarvis.core.Policy
import io.github.preeyastumulu.jarvis.core.Question
import io.github.preeyastumulu.jarvis.core.Quick
import io.github.preeyastumulu.jarvis.core.Screen
import io.github.preeyastumulu.jarvis.core.Session
import io.github.preeyastumulu.jarvis.core.Step
import io.github.preeyastumulu.jarvis.core.Talk
import io.github.preeyastumulu.jarvis.core.Verdict
import io.github.preeyastumulu.jarvis.ui.MainActivity
import io.github.preeyastumulu.jarvis.ui.Overlay

/**
 * Jarvis on the phone. Android lets an accessibility service see and press what is on the screen,
 * which is what an assistant that works in other apps needs, and why turning it on is your choice
 * alone. It reads the screen only while a task you started is running.
 */
class JarvisService : AccessibilityService(), Overlay.Events {
    private val main = Handler(Looper.getMainLooper())
    private lateinit var overlay: Overlay
    private lateinit var ears: Ears
    private lateinit var mouth: Mouth
    private lateinit var store: Store
    private lateinit var apps: Apps
    private lateinit var actions: Actions
    private lateinit var eyes: Eyes
    private lateinit var ownFile: OwnFile
    private var ownModel: OwnModel? = null

    private var session: Job? = null
    private var worker: Thread? = null
    private var listening = false
    private var readUntil = 0L

    /** The question on the card or the answer being listened for, so that Stop can end it. */
    @Volatile
    private var waiting: Answer<*>? = null

    override fun onServiceConnected() {
        overlay = Overlay(this, this)
        ears = Ears(this)
        mouth = Mouth(this) {
            main.post { if (session == null && !listening) overlay.rest(maxOf(0L, readUntil - SystemClock.uptimeMillis())) }
        }
        store = Store(this)
        apps = Apps(this)
        actions = Actions(this, apps)
        eyes = Eyes(this, apps)
        ownFile = OwnFile(this, store)
        overlay.attach()
        running = this
    }

    /** Nothing: Jarvis looks when a task needs it and does not follow what you do. */
    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (running === this) overlay.adapt()
    }

    /** Android asks for quiet, not for an end to the task. */
    override fun onInterrupt() {
        if (running === this) mouth.hush()
    }

    override fun onUnbind(intent: Intent?): Boolean {
        if (running === this) { // set last, so everything below exists
            running = null
            session?.stop("Jarvis was turned off.")
            session = null
            waiting?.cancel()
            worker?.interrupt()
            ears.stop()
            mouth.close()
            ownModel?.let { Thread(it::close).start() }
            overlay.detach()
        }
        return super.onUnbind(intent)
    }

    /** Volume down is a stop button you can find without looking. */
    override fun onKeyEvent(event: KeyEvent): Boolean {
        if (event.keyCode != KeyEvent.KEYCODE_VOLUME_DOWN || session == null) return false
        if (event.action == KeyEvent.ACTION_DOWN) halt("You pressed volume down.")
        return true
    }

    // What you do with the orb and the card

    override fun orbTapped() {
        when {
            session != null -> halt("You pressed stop.")
            listening -> quiet()
            else -> listen()
        }
    }

    override fun orbHeld() = startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))

    override fun stopTapped() = halt("You pressed stop.")

    override fun touchedOutside() {
        if (session is Session) halt("You touched the screen.") // a question leaves the screen to you
    }

    // Commands

    fun listen() {
        if (session != null) return
        mouth.hush()
        hear("Listening") { said -> command(said) }
    }

    private fun quiet() {
        listening = false
        ears.stop()
        overlay.level(0f)
        overlay.show(OrbState.IDLE, "", null)
    }

    private fun hear(title: String, failed: (String) -> Unit = { reply(OrbState.ERROR, it) }, done: (String) -> Unit) {
        listening = true
        overlay.show(OrbState.LISTENING, title, "Speak now")
        ears.listen(object : Ears.Heard {
            override fun level(value: Float) = overlay.level(value)
            override fun partial(text: String) = overlay.show(OrbState.LISTENING, title, text)
            override fun done(text: String) = end { done(text) }
            override fun failed(why: String) = end { failed(why) }

            private fun end(then: () -> Unit) {
                listening = false
                overlay.level(0f)
                then()
            }
        })
    }

    /** A command from your voice or from the app's text box. Main thread. */
    fun command(text: String) {
        if (session is Question) leave() // you went on to something else
        if (session != null) return
        val app = if (text.trim().count { it == ' ' } < 3) apps.named(text) else null // "WhatsApp" alone opens it
        val quick = if (app != null) Quick.OpenApp(app.name) else Quick.parse(text)
        // "Open my last photo" and "start recording" are no apps: what can work with the screen does those.
        if (quick != null && !(quick is Quick.OpenApp && apps.find(quick.name) == null)) return atOnce(quick)
        val pc = store.link?.let { link -> Pc(link) { moved -> if (store.link != null) store.link = moved } }
        val own = own()
        val question = if (pc == null && own == null) null else ForPc.parse(text, apps.names())
        if (question != null) {
            val title = if (pc == null || (pc.isAway && own != null)) "Thinking" else "Asking ${pc.name}"
            overlay.show(OrbState.THINKING, title, question, stop = true)
            return begin(Question(question, pc, own, ForPc.named(text)))
        }
        val endpoint = store.endpoint
        val problem = if (store.hasEndpoint) endpoint.problem() else "" // what it shows before you choose is an example
        if (pc == null && own == null && problem != null) {
            if (quick != null) return atOnce(quick)
            return reply(OrbState.ERROR, "Link your PC in the Jarvis app first. $problem".trim())
        }
        val far: Brain? = pc ?: ChatBrain(endpoint, store.apiKey).takeIf { problem == null }
        val phone = Phone()
        val card = Card()
        val brain = when {
            far == null -> own ?: return
            own == null -> far
            else -> Backup(far, own) { pc?.isAway == true }
        }
        val made = Session(text, brain, phone, card, packageName, about = { pc?.about(text).orEmpty() })
        phone.mine = made
        card.mine = made
        begin(made)
    }

    private fun atOnce(quick: Quick) {
        val say = actions.run(quick)
        if (say.isEmpty()) overlay.show(OrbState.IDLE, "", null) else reply(OrbState.SPEAKING, say)
    }

    /** The phone's own model, when you have it. */
    private fun own(): Brain? {
        val file = ownFile.file
        if (file == null || !ownFile.isReady) {
            ownFile.now() // a download that has just ended is checked from here
            return null
        }
        return ownModel ?: OwnModel(file, cacheDir).also { ownModel = it }
    }

    private fun begin(made: Job) {
        session = made
        worker = Thread({
            val out = made.run()
            main.post { finished(made, out) }
        }, "jarvis-session").apply { start() }
    }

    private fun finished(ended: Job, out: Outcome) {
        if (session !== ended) return
        session = null
        worker = null
        val good = out.kind in setOf(Outcome.Kind.DONE, Outcome.Kind.STOPPED, Outcome.Kind.REFUSED)
        reply(if (good) OrbState.SPEAKING else OrbState.ERROR, out.say, least = 6_000) // you may have looked away
    }

    private fun halt(why: String) {
        if (session == null) return
        leave(why)
        ears.stop()
        listening = false
        reply(OrbState.SPEAKING, "$why I stopped.")
    }

    private fun leave(why: String = "You asked for something else.") {
        session?.stop(why)
        waiting?.cancel()
        ownModel?.stop()
        worker?.interrupt()
        // At once. The thread may still be waiting for the model's answer; when that comes, the
        // session sees that it was stopped and ends without another step.
        session = null
        worker = null
    }

    private fun reply(state: OrbState, text: String, least: Long = 3_000) {
        told?.invoke(text)
        val aloud = store.speak && mouth.say(text)
        val read = (text.length * 60L).coerceIn(least, 90_000)
        readUntil = SystemClock.uptimeMillis() + read
        overlay.show(state, "Jarvis", text, hideAfter = if (aloud) 30_000 + 2 * read else read)
    }

    // The session's hands: these run on its own thread

    private inner class Phone : Hands {
        lateinit var mine: Session

        override fun look(): Screen? = rootInActiveWindow?.let(eyes::read)

        override fun pause(millis: Long) = try {
            Thread.sleep(millis)
        } catch (_: InterruptedException) {
            // Stopped: the session notices before its next step.
        }

        override fun act(step: Step, screen: Screen): String? = when (step) {
            is Step.Open -> open(step.app)
            is Step.Tap -> press(step.id, AccessibilityNodeInfo.ACTION_CLICK, TAP_MILLIS)
            is Step.Hold -> press(step.id, AccessibilityNodeInfo.ACTION_LONG_CLICK, HOLD_MILLIS)
            is Step.Type -> type(step)
            is Step.Scroll -> scroll(step)
            Step.Back -> if (performGlobalAction(GLOBAL_ACTION_BACK)) null else "Android refused"
            Step.Home -> if (performGlobalAction(GLOBAL_ACTION_HOME)) null else "Android refused"
            else -> null
        }

        private fun open(name: String): String? {
            val app = apps.find(name) ?: return "no app called $name is installed"
            val rating = Policy.app(app.packageName, app.name)
            if (rating.verdict == Verdict.BLOCK) return rating.reason
            val before = inFront()
            if (!apps.open(app)) return "it would not open"
            // A slow phone takes its time, and a look at the old screen only costs the model a round.
            val until = SystemClock.uptimeMillis() + OPEN_MILLIS
            while (!mine.isStopped && SystemClock.uptimeMillis() < until) {
                val now = inFront()
                if (now == app.packageName || (now != null && before != null && now != before)) break
                pause(100)
            }
            return null
        }

        private fun inFront() = rootInActiveWindow?.packageName?.toString()

        private fun fresh(id: Int): AccessibilityNodeInfo? = eyes.node(id)?.takeIf { it.refresh() && it.isVisibleToUser }

        private fun press(id: Int, action: Int, millis: Long): String? {
            val node = fresh(id) ?: return "it is no longer there"
            if (!node.isEnabled) return "it is greyed out"
            val middle = Eyes.center(node)
            if (middle != null) {
                main.post { overlay.point(middle.first, middle.second) }
                pause(Overlay.POINT_MILLIS)
                if (mine.isStopped) return "stopped"
            }
            val asked = SystemClock.uptimeMillis()
            if (node.performAction(action)) return null
            // A busy app still gets the press when Android has stopped waiting for its answer. Pressing
            // once more could send something twice.
            if (SystemClock.uptimeMillis() - asked > SLOW_MILLIS) return "no answer in time, so look whether it worked"
            // Some apps draw their own buttons and take only a real touch.
            return if (middle != null && touch(middle.first, middle.second, millis)) null else "it did not react"
        }

        private fun type(step: Step.Type): String? {
            val node = fresh(step.id) ?: return "the field is no longer there"
            if (node.isPassword) return "it is a password field"
            node.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
            val text = Bundle().apply {
                putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, step.text)
            }
            if (!node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, text)) {
                pause(SETTLE_MILLIS) // a busy app says so late, so look at the field itself
                if (!node.refresh() || node.text?.toString() != step.text) return "the field did not take the text"
            }
            if (!step.enter) return null
            if (Build.VERSION.SDK_INT < 30) return "typed, but this Android version can't press Enter"
            return if (node.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)) null else "typed, but Enter did nothing"
        }

        private fun scroll(step: Step.Scroll): String? {
            val action = if (step.down) AccessibilityNodeInfo.ACTION_SCROLL_FORWARD else AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
            val named = step.id?.let(::fresh)
            if (named != null && named.performAction(action)) return null
            val size = resources.displayMetrics
            val x = size.widthPixels / 2f
            val high = size.heightPixels * 0.3f
            val low = size.heightPixels * 0.7f
            val path = Path().apply { moveTo(x, if (step.down) low else high); lineTo(x, if (step.down) high else low) }
            return if (gesture(path, 350)) null else "it did not scroll"
        }

        private fun touch(x: Int, y: Int, millis: Long) = gesture(Path().apply { moveTo(x.toFloat(), y.toFloat()) }, millis)

        private fun gesture(path: Path, millis: Long): Boolean {
            overlay.ownGestureUntil = Long.MAX_VALUE // until it is over this is not your finger
            val done = Answer<Boolean>()
            val stroke = GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(path, 0, millis)).build()
            val sent = dispatchGesture(stroke, object : GestureResultCallback() {
                override fun onCompleted(gestureDescription: GestureDescription?) { done.give(true) }
                override fun onCancelled(gestureDescription: GestureDescription?) { done.give(false) }
            }, main)
            val made = sent && done.await(millis + 2_000) == true
            overlay.ownGestureUntil = SystemClock.uptimeMillis() + 500
            return made
        }
    }

    // How the session talks to you: also from its own thread

    private inner class Card : Talk {
        lateinit var mine: Session

        /** Only the task that is running may draw: a stopped one can still be on its way out. */
        private fun draw(what: () -> Unit) {
            main.post { if (session === mine) what() }
        }

        override fun show(state: OrbState, text: String) {
            draw {
                overlay.show(state, if (state == OrbState.WORKING) "Working" else "Thinking", text, stop = true)
            }
        }

        override fun confirm(question: String, why: String): Boolean {
            val answer = Answer<Boolean>()
            waiting = answer
            draw { overlay.question(question, why) { answer.give(it) } }
            return answer.await(ANSWER_MILLIS) == true // silence is a no
        }

        override fun ask(question: String): String? {
            val answer = Answer<String>()
            waiting = answer
            draw { hear(question, failed = { answer.cancel() }) { answer.give(it) } }
            return answer.await(ANSWER_MILLIS)
        }
    }

    companion object {
        private const val TAP_MILLIS = 60L
        private const val HOLD_MILLIS = 650L
        private const val ANSWER_MILLIS = 45_000L

        /** Android waits five seconds for an app to answer. */
        private const val SLOW_MILLIS = 4_500L
        private const val SETTLE_MILLIS = 500L
        private const val OPEN_MILLIS = 8_000L

        /** You turned it on, whether or not Android keeps it running. */
        fun isOn(context: Context): Boolean {
            val on = Settings.Secure.getString(context.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES).orEmpty()
            return on.split(':').any { ComponentName.unflattenFromString(it) == ComponentName(context, JarvisService::class.java) }
        }

        /** Only for the tests on a phone, which hear here what was said. Nothing keeps it. */
        @Volatile
        internal var told: ((String) -> Unit)? = null

        /** The running service, or null while it is turned off. */
        @Volatile
        var running: JarvisService? = null
            private set
    }
}
