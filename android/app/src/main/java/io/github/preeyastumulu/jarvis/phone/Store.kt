package io.github.preeyastumulu.jarvis.phone

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import io.github.preeyastumulu.jarvis.core.Endpoint
import io.github.preeyastumulu.jarvis.core.Link
import java.security.GeneralSecurityException
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Your settings. What opens a door is encrypted with a key that never leaves the phone's keystore. */
class Store(context: Context) {
    private val prefs = context.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

    var endpoint: Endpoint
        get() = Endpoint(
            prefs.getString("url", null) ?: "http://192.168.1.20:11434/v1",
            prefs.getString("model", null) ?: "qwen3:4b",
            prefs.getString("cloud_allowed", null).orEmpty(),
        )
        set(value) = prefs.edit().putString("url", value.url.trim()).putString("model", value.model.trim())
            .putString("cloud_allowed", value.cloudAllowed).apply()

    /** You chose a server yourself; what [endpoint] shows before that is only an example. */
    val hasEndpoint: Boolean get() = prefs.contains("url")

    /** Android's number for the download of the phone's own model, or 0. */
    var download: Long
        get() = prefs.getLong("download", 0)
        set(value) = prefs.edit().putLong("download", value).apply()

    /** What went wrong with it. */
    var trouble: String
        get() = prefs.getString("trouble", null).orEmpty()
        set(value) = prefs.edit().putString("trouble", value).apply()

    var speak: Boolean
        get() = prefs.getBoolean("speak", true)
        set(value) = prefs.edit().putBoolean("speak", value).apply()

    var apiKey: String
        get() = secret("api_key")
        set(value) = secret("api_key", value)

    /** The PC this phone is linked to, with the token that lets it in. */
    var link: Link?
        get() = Link.read(secret("link"))
        set(value) = secret("link", value?.write().orEmpty())

    private fun secret(name: String): String = prefs.getString(name, null)?.let(::decrypt).orEmpty()

    private fun secret(name: String, value: String) {
        val edit = prefs.edit()
        if (value.isEmpty()) edit.remove(name) else edit.putString(name, encrypt(value))
        edit.apply()
    }

    private fun key(): SecretKey {
        val keys = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (keys.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val spec = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE).apply { init(spec) }.generateKey()
    }

    private fun encrypt(text: String): String {
        val cipher = Cipher.getInstance(CIPHER).apply { init(Cipher.ENCRYPT_MODE, key()) }
        return Base64.encodeToString(cipher.iv + cipher.doFinal(text.toByteArray()), Base64.NO_WRAP)
    }

    private fun decrypt(stored: String): String? = try {
        val bytes = Base64.decode(stored, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(CIPHER)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, IV))
        String(cipher.doFinal(bytes, IV, bytes.size - IV))
    } catch (_: GeneralSecurityException) {
        null // the keystore was reset, for example after a restore: ask for the key again
    } catch (_: IllegalArgumentException) {
        null
    }

    private companion object {
        const val KEYSTORE = "AndroidKeyStore"
        const val ALIAS = "jarvis_api_key"
        const val CIPHER = "AES/GCM/NoPadding"
        const val IV = 12
    }
}
