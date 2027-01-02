package io.github.preeyastumulu.jarvis.phone

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import java.util.Locale

/** Listens for one sentence. On the phone itself when Android can (12 and later). Main thread. */
class Ears(private val context: Context) {
    interface Heard {
        fun level(value: Float)
        fun partial(text: String)
        fun done(text: String)
        fun failed(why: String)
    }

    private var recognizer: SpeechRecognizer? = null

    fun listen(heard: Heard) = listen(heard, preferOwn = true)

    private fun listen(heard: Heard, preferOwn: Boolean) {
        stop()
        if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            heard.failed("Allow the microphone in the Jarvis app first.")
            return
        }
        val onDevice = preferOwn && Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(context)
        if (!onDevice && !SpeechRecognizer.isRecognitionAvailable(context)) {
            heard.failed("This phone has no speech recognition. Type in the Jarvis app instead.")
            return
        }
        try {
            val made = if (onDevice && Build.VERSION.SDK_INT >= 31) {
                SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
            } else {
                SpeechRecognizer.createSpeechRecognizer(context)
            }
            recognizer = made
            made.setRecognitionListener(Bridge(heard, onDevice))
            made.startListening(wanted())
        } catch (e: RuntimeException) { // the phone's own recognizer is somebody else's program
            Log.w("Jarvis", "listening did not start", e)
            stop()
            heard.failed("Speech recognition did not start. Try again, or type in the Jarvis app.")
        }
    }

    private fun wanted() = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
        .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
        .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
        .putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault().toLanguageTag())

    /** Android can fetch what it needs to hear you with no network (Android 13 and later). */
    val canFetchPack: Boolean
        get() = Build.VERSION.SDK_INT >= 33 && SpeechRecognizer.isOnDeviceRecognitionAvailable(context)

    /** Asks Android for it. Android may ask you first, and says nothing when it is there already. */
    fun fetchPack() {
        if (Build.VERSION.SDK_INT < 33) return
        stop()
        recognizer = SpeechRecognizer.createOnDeviceSpeechRecognizer(context).apply { triggerModelDownload(wanted()) }
    }

    fun stop() {
        recognizer?.destroy()
        recognizer = null
    }

    private inner class Bridge(private val heard: Heard, private val onDevice: Boolean) : RecognitionListener {
        private fun text(results: Bundle?) =
            results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()

        override fun onRmsChanged(rmsdB: Float) = heard.level(((rmsdB + 2) / 12).coerceIn(0f, 1f))
        override fun onPartialResults(partialResults: Bundle?) {
            text(partialResults).takeIf { it.isNotEmpty() }?.let(heard::partial)
        }

        override fun onResults(results: Bundle?) {
            stop()
            val said = text(results)
            if (said.isEmpty()) heard.failed("I didn't catch that.") else heard.done(said)
        }

        override fun onError(error: Int) {
            stop()
            if (onDevice && error in NO_LANGUAGE) return listen(heard, preferOwn = false) // no language pack
            heard.failed(
                when (error) {
                    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "I didn't catch that."
                    SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> if (canFetchPack) "I can't hear you with no network yet. Get the speech pack in the Jarvis app."
                        else "Speech recognition needs the internet on this phone."
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Allow the microphone in the Jarvis app first."
                    SpeechRecognizer.ERROR_AUDIO -> "I can't get at the microphone. Is another app using it?"
                    SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "The phone is still listening for something else. Try again."
                    else -> "Speech recognition stopped (error $error)."
                },
            )
        }

        override fun onReadyForSpeech(params: Bundle?) = Unit
        override fun onBeginningOfSpeech() = Unit
        override fun onBufferReceived(buffer: ByteArray?) = Unit
        override fun onEndOfSpeech() = Unit
        override fun onEvent(eventType: Int, params: Bundle?) = Unit
    }

    private companion object {
        /** ERROR_LANGUAGE_NOT_SUPPORTED and ERROR_LANGUAGE_UNAVAILABLE (Android 12). */
        val NO_LANGUAGE = 12..13
    }
}

/** Says replies aloud with the phone's own voice. */
class Mouth(context: Context, private val finished: () -> Unit) {
    private var ready = false
    private val tts: TextToSpeech = TextToSpeech(context) { status -> ready = status == TextToSpeech.SUCCESS }

    init {
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) = Unit
            override fun onDone(utteranceId: String?) = finished()

            @Deprecated("Deprecated in Java")
            override fun onError(utteranceId: String?) = finished()
        })
    }

    /** False when nothing will be said, so nobody waits for the end of it. */
    fun say(text: String): Boolean =
        ready && text.isNotBlank() && tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "jarvis") == TextToSpeech.SUCCESS

    fun hush() {
        tts.stop()
    }

    fun close() = tts.shutdown()
}
