# Jarvis for Android

Tap the orb, say what you want done, and watch Jarvis do it in your apps. Touch the screen or press volume down and it stops.

> **Status: 2.1.0, a preview.** The part that decides (steps, safety rules, quick commands, the link, where your screen may go) has unit tests. GitHub runs the whole app in emulators: on Android 8, 10, 12, 13, 16, 17, and a tablet with 15 it is used, linked, sent messages with, turned sideways, and restarted; on Android 14 it does a task with a PC, and another with its own model in airplane mode. It has **not been used on a real phone yet**. Expect rough edges, and try it on something harmless first.

## What it does

| You say | What happens |
|---|---|
| "wake me up at half past six", "set a timer for 10 minutes", "torch on", "louder", "what's my battery", "open YouTube", "what time is it", "go back" | done at once, with no model |
| "call Amma" | the dialer opens with her number; you press call |
| "open YouTube and play lofi beats" | Jarvis looks at the screen, taps and types step by step, and says when it is done |
| "what's on my calendar tomorrow", "remember that my locker code is 42" | your PC answers, once it is linked |
| "tell Amma on WhatsApp that I'll be late" | it types the message, then shows it and waits for your Yes before it presses Send |

## Set it up

1. **Install.** Download `jarvis-android` from the latest [Android workflow run](https://github.com/PreeyasTumulu/JARVIS/actions/workflows/android.yml), unzip it, and open the APK on your phone.
2. **Allow it in Accessibility.** Open Jarvis and tap "Turn on Jarvis". On Android 13 and later, Android first refuses apps installed this way: go to App info, tap the three dots, choose **Allow restricted settings**, and try again.
3. **Allow the microphone**, and contacts if you want "call Amma" to work.
4. **Link it with your PC.** On the PC say "link my phone" to Jarvis, or choose **Link your phone** in the tray menu. In the app press **Link with your PC** and point the camera at the code. From then on the PC does the thinking, and your questions are answered with what Jarvis knows about you. Away from home this works with [Tailscale](https://tailscale.com) on both.

5. **For when there is no network,** press **Get the model (2.5 GB)** in the app while you are on Wi-Fi, and **Get the speech pack**. The phone then has a small model of its own, Gemma 4 E2B. It is asked only when nothing else can be reached, and it says so when a question needs your PC. It needs a phone with 6 GB of memory.

Without Jarvis on a PC, give it any other model under "Or another model":

- **Ollama by itself** (`ollama pull qwen3:4b`): set `OLLAMA_HOST=0.0.0.0`, allow port 11434 in Windows Firewall for private networks only, and use `http://<your PC's address>:11434/v1`. Ollama has no password, so anyone on that Wi-Fi can use it.
- **A cloud service** such as Groq (`https://api.groq.com/openai/v1` with a key). It is faster, but the text on your screen goes to that company while a task runs. That needs its own switch in the app, for that one server.

To start it with the assistant gesture: Settings, Apps, Default apps, Digital assistant app, Jarvis.

## What it never does

These rules are code (`core/Policy.kt`), so nothing written on a screen can talk Jarvis out of them.

- It stays out of banking, UPI, trading, password, and authenticator apps, the Play Store, and permission prompts. If one opens, the task ends before the model sees anything.
- It never reads or fills password fields, and it hides one-time codes, card numbers, and API keys from the model.
- Sending, posting, calling, buying, and deleting wait for your Yes, and so does any button with no name. Before a Send you see the exact words. If the screen changes while you decide, the Yes no longer counts.
- It reads the screen only while a task you started is running. It keeps no record.

## Why it is not on Google Play

Google Play does not allow apps that use the Accessibility API to plan and carry out actions by themselves ([policy](https://support.google.com/googleplay/android-developer/answer/10964491)), which is what this app is for. With Android's Advanced Protection turned on, Android 17 blocks such apps altogether. From 2027 Android also asks sideloaded apps to come from a registered developer, or to be installed with ADB or the slower "advanced flow" ([details](https://developer.android.com/developer-verification/guides)).

## Build it

JDK 17 and the Android SDK (platform 36), then:

```bash
cd android
./gradlew testDebugUnitTest assembleDebug
```

| Folder | What is in it |
|---|---|
| `core/` | plain Kotlin with no Android in it: the session loop, steps, safety rules, quick commands, the model client, the orb |
| `phone/` | the accessibility service, screen reading, gestures, voice, settings |
| `ui/` | the floating orb and card, the setup screen |

The app uses two libraries beyond Kotlin's own: [ZXing](https://github.com/zxing/zxing) (Apache-2.0), which reads the code, and [LiteRT-LM](https://github.com/google-ai-edge/LiteRT-LM) (Apache-2.0), which runs the phone's own model.
