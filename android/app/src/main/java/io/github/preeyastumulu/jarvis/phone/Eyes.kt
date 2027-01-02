package io.github.preeyastumulu.jarvis.phone

import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo
import io.github.preeyastumulu.jarvis.core.Item
import io.github.preeyastumulu.jarvis.core.Screen

/** Turns Android's tree of controls into the short list the model is shown. */
class Eyes(private val context: Context, private val apps: Apps) {
    private var nodes: Map<Int, AccessibilityNodeInfo> = emptyMap()

    /** The real control behind an item of the last screen that was read. */
    fun node(id: Int): AccessibilityNodeInfo? = nodes[id]

    fun read(root: AccessibilityNodeInfo): Screen {
        val found = LinkedHashMap<Int, AccessibilityNodeInfo>()
        val items = ArrayList<Item>()
        walk(root, 0, found, items)
        nodes = found
        val packageName = root.packageName?.toString().orEmpty()
        val name = appName(packageName)
        return Screen(packageName, apps.nameOf(packageName) ?: name, items, name)
    }

    /** What its maker calls it. Some say nothing, and then it is the package's name. */
    private fun appName(packageName: String): String = try {
        val info = context.packageManager.getApplicationInfo(packageName, 0)
        context.packageManager.getApplicationLabel(info).toString()
    } catch (_: PackageManager.NameNotFoundException) {
        packageName
    }

    private fun walk(node: AccessibilityNodeInfo, depth: Int, found: MutableMap<Int, AccessibilityNodeInfo>, items: MutableList<Item>) {
        if (depth > MAX_DEPTH || items.size >= MAX_ITEMS || !node.isVisibleToUser) return
        val editable = node.isEditable
        val tappable = node.isClickable || node.isCheckable
        val own = ownLabel(node)
        val acts = tappable || editable || node.isScrollable
        if (acts || own.isNotEmpty()) {
            val id = items.size + 1
            items += Item(
                id = id,
                kind = kind(node),
                // A row in a list is often a nameless box around its texts: name it after them.
                label = own.ifEmpty { if (tappable) childText(node) else "" }.ifEmpty { if (tappable) idName(node) else "" },
                tappable = tappable,
                editable = editable,
                password = node.isPassword,
                scrollable = node.isScrollable,
                checked = if (node.isCheckable) node.isChecked else null,
                value = if (editable && !node.isPassword && !showsHint(node)) node.text?.toString().orEmpty() else "",
            )
            found[id] = node
        }
        // The texts inside a tappable row are already its name; only its own controls are new.
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            if (tappable && !hasControls(child, 0)) continue
            walk(child, depth + 1, found, items)
        }
    }

    private fun hasControls(node: AccessibilityNodeInfo, depth: Int): Boolean {
        if (node.isClickable || node.isEditable || node.isCheckable || node.isScrollable) return true
        if (depth > 6) return false
        return (0 until node.childCount).any { i -> node.getChild(i)?.let { hasControls(it, depth + 1) } == true }
    }

    private fun ownLabel(node: AccessibilityNodeInfo): String {
        node.contentDescription?.toString()?.trim()?.takeIf { it.isNotEmpty() }?.let { return it }
        if (node.isEditable) return hint(node).ifEmpty { idName(node) }
        return node.text?.toString()?.trim().orEmpty()
    }

    private fun childText(node: AccessibilityNodeInfo, depth: Int = 0): String {
        if (depth > 5) return ""
        val parts = ArrayList<String>()
        for (i in 0 until node.childCount) {
            val child = node.getChild(i) ?: continue
            if (!child.isVisibleToUser || child.isPassword) continue
            val text = child.contentDescription?.toString() ?: child.text?.toString()
            parts += if (text.isNullOrBlank()) childText(child, depth + 1) else text.trim()
            if (parts.sumOf { it.length } > 160) break
        }
        return parts.filter { it.isNotEmpty() }.joinToString(", ")
    }

    /** "com.app:id/send_button" says "send button": better than no name, for the model and for
     *  the safety rules, which look for words such as send. */
    private fun idName(node: AccessibilityNodeInfo): String =
        node.viewIdResourceName?.substringAfterLast('/')?.replace('_', ' ')?.trim().orEmpty()

    private fun hint(node: AccessibilityNodeInfo): String =
        node.hintText?.toString()?.trim().orEmpty()

    private fun showsHint(node: AccessibilityNodeInfo) = node.isShowingHintText

    private fun kind(node: AccessibilityNodeInfo): String {
        val name = node.className?.toString().orEmpty()
        return when {
            node.isEditable -> "field"
            node.isCheckable -> "switch"
            name.endsWith("Button") -> "button"
            node.isClickable && node.childCount > 0 -> "item"
            node.isClickable -> "button"
            else -> "text"
        }
    }

    companion object {
        private const val MAX_DEPTH = 40
        private const val MAX_ITEMS = 250

        fun center(node: AccessibilityNodeInfo): Pair<Int, Int>? {
            val box = Rect()
            node.getBoundsInScreen(box)
            return if (box.isEmpty) null else box.centerX() to box.centerY()
        }
    }
}
