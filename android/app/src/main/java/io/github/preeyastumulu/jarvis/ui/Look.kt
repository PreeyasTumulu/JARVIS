package io.github.preeyastumulu.jarvis.ui

import android.content.Context
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.widget.TextView

/** Jarvis's colours and shapes, the same as the notch on the PC. */
object Look {
    const val PANEL = 0xFF0D0F18.toInt()
    const val EDGE = 0xFF3A405C.toInt()
    const val INK = 0xFFEEF0FA.toInt()
    const val QUIET = 0xFFA0A7C4.toInt()
    const val DARK = 0xFF141008.toInt()
    const val AMBER = 0xFFFFBE5C.toInt()
    const val SOFT = 0xFF282B38.toInt()

    fun dp(context: Context, value: Float): Int = Math.round(value * context.resources.displayMetrics.density)

    fun shape(context: Context, color: Int, radius: Float, edge: Int? = null) = GradientDrawable().apply {
        setColor(color)
        setCornerRadius(dp(context, radius).toFloat())
        if (edge != null) setStroke(dp(context, 1f), edge)
    }

    fun text(context: Context, size: Float, color: Int, strong: Boolean = false) = TextView(context).apply {
        textSize = size
        setTextColor(color)
        if (strong) typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
    }

    /** A button at least 48 dp tall, so it is easy to hit. */
    fun button(context: Context, label: String, primary: Boolean, tapped: () -> Unit) =
        text(context, 15f, if (primary) DARK else INK, strong = true).apply {
            text = label
            gravity = Gravity.CENTER
            minHeight = dp(context, 48f)
            minWidth = dp(context, 88f)
            setPadding(dp(context, 20f), 0, dp(context, 20f), 0)
            background = shape(context, if (primary) AMBER else SOFT, 24f)
            isClickable = true
            isFocusable = true
            setOnClickListener { tapped() }
        }
}
