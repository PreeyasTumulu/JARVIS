package io.github.preeyastumulu.jarvis.ui

import android.accessibilityservice.AccessibilityService
import android.annotation.SuppressLint
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.PixelFormat
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import io.github.preeyastumulu.jarvis.core.OrbState
import kotlin.math.hypot

/**
 * What floats over other apps: the orb, a card with Jarvis's words and its questions, and a ring
 * where it is about to tap. All of it is drawn by the accessibility service, so the app does not
 * need the "display over other apps" permission. Main thread only.
 */
class Overlay(private val service: AccessibilityService, private val events: Events) {
    interface Events {
        fun orbTapped()
        fun orbHeld()
        fun stopTapped()

        /** You touched something that is not Jarvis's. */
        fun touchedOutside()
    }

    private val windows = service.getSystemService(AccessibilityService.WINDOW_SERVICE) as WindowManager
    private val main = Handler(Looper.getMainLooper())
    private val orb = OrbView(service)
    private val orbPlace = params(dp(ORB), dp(ORB), touchable = true).apply {
        gravity = Gravity.TOP or Gravity.END
        x = dp(10f)
        y = dp(220f)
        flags = flags or WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH
    }
    private val label: TextView = Look.text(service, LABEL, Look.QUIET, strong = true)
    private val words: TextView = Look.text(service, WORDS, Look.INK)
    private val page = Page()
    private val buttons = LinearLayout(service).apply { orientation = LinearLayout.HORIZONTAL }
    private val card = Card()
    private var cardShown = false
    private var ownTouch = 0L

    /** A touch made before this moment may be Jarvis's own gesture and not yours. */
    @Volatile
    var ownGestureUntil = 0L
    private val ring = Ring()

    fun attach() {
        orb.contentDescription = "Jarvis. Tap to talk, hold to open the app."
        orb.setOnTouchListener(Drag())
        orb.setOnClickListener { events.orbTapped() } // from TalkBack and the like; a finger goes through Drag
        orb.setOnLongClickListener { events.orbHeld(); true }
        windows.addView(orb, orbPlace)
    }

    /** You turned the phone, or chose other sizes in Android's settings. */
    fun adapt() {
        label.textSize = LABEL
        words.textSize = WORDS
        orbPlace.width = dp(ORB)
        orbPlace.height = dp(ORB)
        val screen = service.resources.displayMetrics
        orbPlace.x = orbPlace.x.coerceIn(0, maxOf(0, screen.widthPixels - dp(ORB)))
        orbPlace.y = orbPlace.y.coerceIn(0, maxOf(0, screen.heightPixels - dp(ORB)))
        windows.updateViewLayout(orb, orbPlace)
    }

    fun detach() {
        main.removeCallbacksAndMessages(null)
        windows.removeViewImmediate(orb)
        hide()
        ring.leave()
    }

    fun level(value: Float) {
        orb.level = value
    }

    /** Shows a state and words. With [stop] there is a Stop button; null [text] hides the card. */
    fun show(state: OrbState, title: String, text: String?, stop: Boolean = false, hideAfter: Long = 0) {
        main.removeCallbacksAndMessages(HIDE)
        orb.state = state
        if (text == null) return hide()
        fill(title, text, if (stop) listOf(Look.button(service, "Stop", false) { events.stopTapped() }) else emptyList())
        if (hideAfter > 0) main.postAtTime({ show(OrbState.IDLE, "", null) }, HIDE, SystemClock.uptimeMillis() + hideAfter)
    }

    /** The voice is done. The card stays for as long as reading it takes: your sound may be off. */
    fun rest(millis: Long) {
        orb.state = OrbState.IDLE
        main.removeCallbacksAndMessages(HIDE)
        main.postAtTime({ show(OrbState.IDLE, "", null) }, HIDE, SystemClock.uptimeMillis() + millis)
    }

    /** Yes and No. The buttons ignore taps at first, so a tap meant for the app below that the
     *  card has just covered cannot approve something you never read. */
    fun question(text: String, why: String, answer: (Boolean) -> Unit) {
        main.removeCallbacksAndMessages(HIDE)
        orb.state = OrbState.CONFIRM
        val shown = SystemClock.uptimeMillis()
        fun button(name: String, yes: Boolean) = Look.button(service, name, yes) {
            if (SystemClock.uptimeMillis() - shown >= ARM_MILLIS) answer(yes)
        }.apply { alpha = 0.45f; animate().alpha(1f).setStartDelay(ARM_MILLIS - 150).setDuration(150) }
        fill(why.replaceFirstChar { it.uppercase() }, text, listOf(button("Yes", true), button("No", false)))
    }

    /** A ring that closes on the spot Jarvis is about to tap. */
    fun point(x: Int, y: Int) = ring.at(x, y)

    private fun fill(title: String, text: String, row: List<View>) {
        label.text = title
        label.visibility = if (title.isEmpty()) View.GONE else View.VISIBLE
        words.text = text
        page.scrollTo(0, 0)
        buttons.removeAllViews()
        for ((i, view) in row.withIndex()) {
            buttons.addView(view, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                if (i > 0) marginStart = dp(10f)
            })
        }
        buttons.visibility = if (row.isEmpty()) View.GONE else View.VISIBLE
        if (!cardShown) {
            windows.addView(card, params(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.WRAP_CONTENT, touchable = true).apply {
                gravity = Gravity.BOTTOM
                y = dp(56f) // above the navigation bar and the gesture line
            })
            cardShown = true
        }
    }

    private fun hide() {
        if (cardShown) windows.removeViewImmediate(card)
        cardShown = false
    }

    private fun params(width: Int, height: Int, touchable: Boolean) = WindowManager.LayoutParams(
        width,
        height,
        WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
        // Never takes the keyboard, and touches beside it go to the app below.
        WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL or
            WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
            if (touchable) 0 else WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE,
        PixelFormat.TRANSLUCENT,
    )

    private fun dp(value: Float) = Look.dp(service, value)

    /** Android tells the orb about every touch outside it. Jarvis's own gestures and touches on
     *  its card arrive the same way, so those are sorted out first. */
    private fun outside(event: MotionEvent) {
        // Android reports every tap that Jarvis makes as a touch outside, too. Those come from no
        // device. A finger comes from the touchscreen, whose number is above zero.
        if (event.deviceId <= 0) return
        // When it was made and not when it is heard of: a busy phone tells it a second later.
        if (event.eventTime < ownGestureUntil) return
        main.postDelayed({ if (SystemClock.uptimeMillis() - ownTouch > 250) events.touchedOutside() }, 80)
    }

    /** As tall as its words, up to a third of the screen, and then it scrolls. Nothing you are asked
     *  to approve is ever cut off, also in large letters and sideways. */
    private inner class Page : ScrollView(service) {
        init {
            isScrollbarFadingEnabled = false // so that you see there is more
        }

        override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) =
            super.onMeasure(widthMeasureSpec, MeasureSpec.makeMeasureSpec(resources.displayMetrics.heightPixels / 3, MeasureSpec.AT_MOST))
    }

    private inner class Card : LinearLayout(service) {
        init {
            orientation = VERTICAL
            val inner = LinearLayout(service).apply {
                orientation = VERTICAL
                background = Look.shape(service, Look.PANEL, 24f, Look.EDGE)
                setPadding(dp(20f), dp(16f), dp(20f), dp(16f))
                addView(label)
                page.addView(words, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT))
                addView(page, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply { topMargin = dp(2f) })
                addView(buttons, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply { topMargin = dp(12f) })
            }
            setPadding(dp(12f), 0, dp(12f), 0)
            addView(inner, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT))
            words.accessibilityLiveRegion = ACCESSIBILITY_LIVE_REGION_POLITE
        }

        override fun dispatchTouchEvent(event: MotionEvent): Boolean {
            ownTouch = SystemClock.uptimeMillis()
            return super.dispatchTouchEvent(event)
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    private inner class Drag : View.OnTouchListener {
        private val slop = ViewConfiguration.get(service).scaledTouchSlop
        private var startX = 0f
        private var startY = 0f
        private var fromX = 0
        private var fromY = 0
        private var moved = false
        private var held = false
        private val hold = Runnable { if (!moved) { held = true; events.orbHeld() } }

        override fun onTouch(view: View, event: MotionEvent): Boolean {
            when (event.actionMasked) {
                MotionEvent.ACTION_OUTSIDE -> outside(event)
                MotionEvent.ACTION_DOWN -> {
                    ownTouch = SystemClock.uptimeMillis()
                    startX = event.rawX
                    startY = event.rawY
                    fromX = orbPlace.x
                    fromY = orbPlace.y
                    moved = false
                    held = false
                    main.postDelayed(hold, ViewConfiguration.getLongPressTimeout().toLong())
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = event.rawX - startX
                    val dy = event.rawY - startY
                    if (moved || hypot(dx, dy) > slop) {
                        moved = true
                        orbPlace.x = fromX - dx.toInt() // measured from the right edge
                        orbPlace.y = fromY + dy.toInt()
                        windows.updateViewLayout(orb, orbPlace)
                    }
                }
                MotionEvent.ACTION_UP -> {
                    main.removeCallbacks(hold)
                    if (!moved && !held) events.orbTapped()
                }
                MotionEvent.ACTION_CANCEL -> main.removeCallbacks(hold)
            }
            return true
        }
    }

    private inner class Ring : View(service) {
        private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = dp(3f).toFloat()
        }
        private var cx = 0f
        private var cy = 0f
        private var since = -1L
        private var there = false
        private val away = Runnable { leave() }

        /** Its window covers the screen, so it exists only while there is a ring to draw. */
        fun leave() {
            if (there) windows.removeViewImmediate(this)
            there = false
        }

        fun at(x: Int, y: Int) {
            if (!there) {
                windows.addView(this, params(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT, touchable = false))
                there = true
            }
            main.removeCallbacks(away)
            main.postDelayed(away, POINT_MILLIS * 2)
            cx = x.toFloat()
            cy = y.toFloat()
            since = SystemClock.uptimeMillis()
            invalidate()
        }

        override fun onDraw(canvas: Canvas) {
            if (since < 0) return
            val age = (SystemClock.uptimeMillis() - since) / POINT_MILLIS.toFloat()
            if (age > 1.6f) {
                since = -1
                return
            }
            val origin = IntArray(2)
            getLocationOnScreen(origin)
            val near = (1 - age).coerceIn(0f, 1f)
            val fade = if (age < 1) 1f else ((1.6f - age) / 0.6f).coerceIn(0f, 1f)
            line.color = ((fade * 230).toInt() shl 24) or OrbState.WORKING.color
            canvas.drawCircle(cx - origin[0], cy - origin[1], dp(18f) + near * near * dp(46f), line)
            postInvalidateOnAnimation()
        }
    }

    companion object {
        const val ARM_MILLIS = 600L
        const val POINT_MILLIS = 380L
        private const val ORB = 60f
        private const val LABEL = 12f
        private const val WORDS = 16f
        private val HIDE = Any()
    }
}
