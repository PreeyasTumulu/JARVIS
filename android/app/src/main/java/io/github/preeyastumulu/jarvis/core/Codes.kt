package io.github.preeyastumulu.jarvis.core

import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader

/** Reads a QR code out of a camera picture, given how light each point is. */
object Codes {
    private val careful = mapOf(DecodeHintType.TRY_HARDER to true)

    fun read(light: ByteArray, stride: Int, width: Int, height: Int): String? = try {
        val picture = PlanarYUVLuminanceSource(light, stride, height, 0, 0, width, height, false)
        QRCodeReader().decode(BinaryBitmap(HybridBinarizer(picture)), careful).text
    } catch (_: ReaderException) {
        null
    }
}
