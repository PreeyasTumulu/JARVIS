package io.github.preeyastumulu.jarvis.ui

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.os.SystemClock
import android.view.View
import io.github.preeyastumulu.jarvis.core.Orb
import io.github.preeyastumulu.jarvis.core.OrbState

/** Draws the orb. It moves only while something is happening: at rest it settles and stops
 *  asking for frames, so it costs no battery sitting on your screen all day. */
class OrbView(context: Context) : View(context) {
    private val orb = Orb()
    private val dot = Paint(Paint.ANTI_ALIAS_FLAG)
    private val back = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Look.PANEL }
    private var last = 0L
    private var changed = 0L
    var state: OrbState = OrbState.IDLE
        set(value) {
            if (field != value) changed = SystemClock.uptimeMillis()
            field = value
            invalidate()
        }
    var level = 0f

    override fun onDraw(canvas: Canvas) {
        val now = SystemClock.uptimeMillis()
        orb.step(if (last == 0L) 0.0 else (now - last) / 1000.0, state, level.toDouble())
        last = now
        val half = minOf(width, height) / 2f
        canvas.drawCircle(width / 2f, height / 2f, half, back)
        val color = orb.color
        for (d in orb.dots()) {
            if (d.alpha < 0.02) continue
            dot.color = ((d.alpha * 255).toInt() shl 24) or color
            canvas.drawCircle(
                width / 2f + (d.x * half * 0.74f).toFloat(),
                height / 2f + (d.y * half * 0.74f).toFloat(),
                (d.size * half * 1.7f).toFloat(),
                dot,
            )
        }
        if (state != OrbState.IDLE || now - changed < SETTLE_MILLIS) postInvalidateOnAnimation() else last = 0L
    }

    private companion object {
        const val SETTLE_MILLIS = 1_200
    }
}
