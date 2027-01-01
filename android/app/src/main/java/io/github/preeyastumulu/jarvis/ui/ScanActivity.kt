package io.github.preeyastumulu.jarvis.ui

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.ImageFormat
import android.graphics.SurfaceTexture
import android.hardware.camera2.CameraAccessException
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.Image
import android.media.ImageReader
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.util.Size
import android.view.Gravity
import android.view.Surface
import android.view.TextureView
import android.widget.FrameLayout
import android.widget.TextView
import io.github.preeyastumulu.jarvis.core.Codes
import io.github.preeyastumulu.jarvis.core.Invitation

/** Looks for the code on your PC's screen. Pictures are read here and kept nowhere. */
class ScanActivity : Activity(), TextureView.SurfaceTextureListener {
    private val thread = HandlerThread("jarvis-scan").apply { start() }
    private val work by lazy { Handler(thread.looper) }
    private lateinit var view: TextureView
    private lateinit var hint: TextView
    private var camera: CameraDevice? = null
    private var pictures: ImageReader? = null
    private var light = ByteArray(0)

    @Volatile
    private var found = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        view = TextureView(this).apply { surfaceTextureListener = this@ScanActivity }
        hint = Look.text(this, 16f, Look.INK, strong = true).apply {
            gravity = Gravity.CENTER
            text = "On the PC say \"link my phone\", and point the camera at the code."
            background = Look.shape(this@ScanActivity, Look.PANEL, 20f, Look.EDGE)
            val side = Look.dp(this@ScanActivity, 18f)
            setPadding(side, side, side, side)
        }
        val gap = Look.dp(this, 24f)
        setContentView(FrameLayout(this).apply {
            setBackgroundColor(Look.PANEL)
            addView(view, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER))
            addView(hint, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM).apply {
                setMargins(gap, gap, gap, gap * 3)
            })
        })
        if (!allowed()) requestPermissions(arrayOf(Manifest.permission.CAMERA), 1)
    }

    private fun allowed() = checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (!allowed()) hint.text = "Without the camera I can't see the code. Allow it in the phone's settings for Jarvis."
        else if (view.isAvailable) open(view.surfaceTexture!!)
    }

    override fun onSurfaceTextureAvailable(surface: SurfaceTexture, width: Int, height: Int) = open(surface)

    @SuppressLint("MissingPermission") // asked for above, and checked here
    private fun open(surface: SurfaceTexture) {
        if (!allowed() || camera != null) return
        try {
            val cameras = getSystemService(CameraManager::class.java)
            val back = cameras.cameraIdList.firstOrNull {
                cameras.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK
            } ?: cameras.cameraIdList.firstOrNull() ?: return say("This phone has no camera I can use.")
            val sizes = cameras.getCameraCharacteristics(back).get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
                ?.getOutputSizes(ImageFormat.YUV_420_888).orEmpty()
            // Big enough for the small squares of the code, and small enough to read many a second.
            val size = sizes.filter { it.width <= 1280 && it.height <= 960 }.maxByOrNull { it.width * it.height } ?: Size(640, 480)
            surface.setDefaultBufferSize(size.width, size.height)
            view.post { view.layoutParams = view.layoutParams.apply { height = view.width * size.width / size.height } } // held upright
            val reader = ImageReader.newInstance(size.width, size.height, ImageFormat.YUV_420_888, 2)
            reader.setOnImageAvailableListener({ it.acquireLatestImage()?.use(::read) }, work)
            pictures = reader
            cameras.openCamera(back, Device(Surface(surface), reader.surface), work)
        } catch (_: CameraAccessException) {
            say("The camera would not open. Is another app using it?")
        }
    }

    private inner class Device(private val preview: Surface, private val pictures: Surface) : CameraDevice.StateCallback() {
        override fun onOpened(device: CameraDevice) {
            camera = device
            try {
                @Suppress("DEPRECATION") // its successor needs Android 9
                device.createCaptureSession(listOf(preview, pictures), object : CameraCaptureSession.StateCallback() {
                    override fun onConfigured(session: CameraCaptureSession) = start(device, session)
                    override fun onConfigureFailed(session: CameraCaptureSession) = say("The camera would not start.")
                }, work)
            } catch (_: CameraAccessException) {
                say("The camera would not start.")
            }
        }

        private fun start(device: CameraDevice, session: CameraCaptureSession) {
            try {
                val request = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                    addTarget(preview)
                    addTarget(pictures)
                    set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
                }
                session.setRepeatingRequest(request.build(), null, work)
            } catch (_: CameraAccessException) {
                say("The camera stopped.")
            } catch (_: IllegalStateException) {
                // you left the screen meanwhile
            }
        }

        override fun onDisconnected(device: CameraDevice) = device.close()

        override fun onError(device: CameraDevice, error: Int) {
            device.close()
            say("The camera stopped.")
        }
    }

    private fun read(picture: Image) {
        if (found) return
        val plane = picture.planes[0]
        val needed = plane.rowStride * picture.height
        if (light.size != needed) light = ByteArray(needed)
        plane.buffer.run { get(light, 0, minOf(remaining(), needed)) }
        val text = Codes.read(light, plane.rowStride, picture.width, picture.height) ?: return
        if (Invitation.parse(text) == null) return say("That is another code. I need the one Jarvis shows on your PC.")
        found = true
        runOnUiThread {
            setResult(RESULT_OK, Intent().putExtra(CODE, text))
            finish()
        }
    }

    private fun say(words: String) = runOnUiThread { hint.text = words }

    override fun onSurfaceTextureSizeChanged(surface: SurfaceTexture, width: Int, height: Int) = Unit
    override fun onSurfaceTextureUpdated(surface: SurfaceTexture) = Unit
    override fun onSurfaceTextureDestroyed(surface: SurfaceTexture) = true

    override fun onStop() {
        super.onStop()
        if (!found && allowed()) finish() // the camera is only for while you look at this screen
    }

    override fun onDestroy() {
        found = true
        camera?.close()
        pictures?.close()
        thread.quitSafely()
        super.onDestroy()
    }

    companion object {
        const val CODE = "code"
    }
}
