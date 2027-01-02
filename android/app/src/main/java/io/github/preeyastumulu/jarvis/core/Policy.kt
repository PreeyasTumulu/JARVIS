package io.github.preeyastumulu.jarvis.core

/** Ordered: ALLOW runs, ASK waits for your yes, BLOCK never runs. */
enum class Verdict { ALLOW, ASK, BLOCK }

data class Rating(val verdict: Verdict, val reason: String = "") {
    operator fun plus(other: Rating) = if (other.verdict > verdict) other else this
}

/**
 * Decides how much permission a step needs. It is plain code and never asks a model, so nothing
 * written on the screen can talk it round. When in doubt it asks.
 */
object Policy {
    private val allow = Rating(Verdict.ALLOW)

    /** Apps Jarvis never reads or touches: money, passwords, codes, and permission prompts. */
    private val blockedPackages = setOf(
        "com.google.android.apps.nbu.paisa.user", // Google Pay (India)
        "com.google.android.apps.walletnfcrel",
        "net.one97.paytm",
        "com.phonepe.app",
        "in.org.npci.upiapp",
        "com.dreamplug.androidapp", // CRED
        "com.mobikwik_new",
        "com.csam.icici.bank.imobile",
        "com.snapwork.hdfc",
        "com.axis.mobile",
        "com.sbi.lotusintouch",
        "com.sbi.SBIFreedomPlus",
        "com.msf.kbank.mobile", // Kotak
        "com.paypal.android.p2pmobile",
        "com.zerodha.kite3",
        "com.nextbillion.groww",
        "com.binance.dev",
        "com.x8bit.bitwarden",
        "com.agilebits.onepassword",
        "com.onepassword.android",
        "com.lastpass.lpandroid",
        "com.dashlane",
        "com.google.android.apps.authenticator2",
        "com.azure.authenticator",
        "com.authy.authy",
        "com.android.packageinstaller",
        "com.google.android.packageinstaller",
        "com.android.permissioncontroller",
        "com.google.android.permissioncontroller",
        "com.android.vending", // the Play Store can buy and install
    )
    private val blockedNames = Regex(
        "(?i)\\b(bank|banking|upi|wallet|authenticator|password|passwords|bitcoin|crypto|demat|trading|kyc|" +
            "g?pay|phonepe|paytm|bhim|payzapp|mobikwik|freecharge|bharatpe|cred|yono|imobile|groww|kite|upstox|" +
            "angel one|indmoney|binance|coinbase|coindcx|wazirx|paypal|digilocker|m?aadhaar)\\b|बैंक|वॉलेट|पासवर्ड",
    )

    /** Words on a control that mean something leaves the phone, costs money, or is lost. */
    private val risky = Regex(
        "(?i)\\b(send|post|share|publish|tweet|reply|comment|submit|confirm|pay|buy|purchase|order|" +
            "checkout|check out|place|book|subscribe|donate|transfer|recharge|call|dial|video call|" +
            "delete|remove|erase|clear|discard|block|report|unfollow|uninstall|install|reset|format|" +
            "log ?out|sign ?out|deactivate|accept|agree|allow|grant|join|leave|turn off|disable)\\b",
    )
    private val riskyHindi = Regex("भेज|हटा|मिटा|भुगतान|खरीद|कॉल|पुष्टि|स्वीकार|अनुमति")
    private val deepSettings = Regex(
        "(?i)accessibility|device admin|unknown (apps|sources)|factory|erase all|developer options|" +
            "usb debugging|screen lock|fingerprint|face unlock|play protect|advanced protection|vpn",
    )

    fun app(packageName: String, appName: String): Rating = when {
        packageName in blockedPackages ->
            Rating(Verdict.BLOCK, "I stay out of $appName: it handles money, passwords, or permissions")
        blockedNames.containsMatchIn(appName) ->
            Rating(Verdict.BLOCK, "I stay out of $appName: it looks like it handles money or passwords")
        else -> allow
    }

    /** By both of its names: the one below its icon and its maker's. */
    fun app(screen: Screen): Rating = app(screen.packageName, screen.appName) + app(screen.packageName, screen.madeAs)

    /** [ownPackage] is Jarvis itself: it must not press its own buttons or change its settings. */
    fun rate(step: Step, screen: Screen, ownPackage: String = ""): Rating {
        if (step is Step.Open || step is Step.Home || step is Step.Wait || step is Step.Ask ||
            step is Step.Done || step is Step.Stuck
        ) return allow
        if (screen.packageName == ownPackage) {
            return Rating(Verdict.BLOCK, "I don't press my own buttons")
        }
        val here = app(screen)
        if (here.verdict == Verdict.BLOCK) return here
        return when (step) {
            is Step.Tap -> here + press(screen, step.id, "tap")
            is Step.Hold -> here + press(screen, step.id, "hold")
            is Step.Type -> here + type(screen, step)
            else -> here
        }
    }

    private fun press(screen: Screen, id: Int, verb: String): Rating {
        val item = screen.find(id) ?: return allow // it will fail by itself, with a clear reason
        val label = item.label
        return when {
            item.password -> Rating(Verdict.BLOCK, "that is a password field")
            label.isBlank() -> Rating(Verdict.ASK, "that button has no name, so I can't tell what it does")
            isSettings(screen.packageName) && deepSettings.containsMatchIn(label) ->
                Rating(Verdict.BLOCK, "I don't change security settings")
            risky.containsMatchIn(label) || riskyHindi.containsMatchIn(label) ->
                Rating(Verdict.ASK, "\"${label.oneLine(40)}\" can send, spend, or change something")
            verb == "hold" && item.kind == "item" -> allow
            else -> allow
        }
    }

    private fun type(screen: Screen, step: Step.Type): Rating {
        val item = screen.find(step.id)
        return when {
            item?.password == true -> Rating(Verdict.BLOCK, "I never type into password fields")
            step.enter || step.text.contains('\n') ->
                if (isSearch(item)) allow else Rating(Verdict.ASK, "Enter can send it")
            else -> allow
        }
    }

    private fun isSearch(item: Item?) =
        item != null && Regex("(?i)search|find|look for|web address|url|खोज").containsMatchIn(item.label)

    private fun isSettings(packageName: String) = packageName.contains("settings")
}
