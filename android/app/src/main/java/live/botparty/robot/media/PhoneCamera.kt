package live.botparty.robot.media

import android.content.Context
import android.hardware.camera2.CameraAccessException
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.os.Handler
import android.os.HandlerThread
import io.livekit.android.LiveKit
import java.util.concurrent.CopyOnWriteArraySet
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import live.botparty.robot.Texts
import live.botparty.robot.net.RobotLog
import livekit.org.webrtc.Camera2Capturer
import livekit.org.webrtc.CameraVideoCapturer
import livekit.org.webrtc.CapturerObserver
import livekit.org.webrtc.EglBase
import livekit.org.webrtc.SurfaceTextureHelper
import livekit.org.webrtc.VideoFrame
import livekit.org.webrtc.VideoSink

/**
 * The one camera of the robot. The stream, the preview and the QR scanner get the same pictures.
 *
 * It runs only while somebody wants pictures. Pictures stay on the graphics chip on their way
 * to the encoder and to the screen.
 */
class PhoneCamera(private val context: Context) {
    private data class Wish(val id: String, val width: Int, val height: Int, val fps: Int)

    val egl: EglBase by lazy { EglBase.create() }

    /** Null while everything is fine. */
    val problem: StateFlow<String?> get() = trouble

    private val trouble = MutableStateFlow<String?>(null)
    private val manager = context.getSystemService(CameraManager::class.java)
    private val worker = Handler(HandlerThread("camera").apply { start() }.looper)
    private val viewers = CopyOnWriteArraySet<VideoSink>()

    @Volatile private var stream: CapturerObserver? = null
    @Volatile private var streamPicture: Picture? = null
    @Volatile private var wantedFront = false
    @Volatile private var turn = 0
    @Volatile private var nextFrameAt = 0L

    /** How the phone is held: 0, 90, 180 or 270. Kept while the screen is off. */
    @Volatile var displayRotation = 0

    /** The pictures are higher than wide. */
    @Volatile var upright = false
        private set

    /** Extra rotation from the settings. */
    @Volatile var extraRotation = 0

    // Only used on the worker.
    private var running: Wish? = null
    private var capturer: CameraVideoCapturer? = null
    private var helper: SurfaceTextureHelper? = null
    private var attempts = 0
    private val retry = Runnable { update() }

    /** Front and rear camera. Nearly every phone has both, and asking Android can take a while. */
    val hasBoth = MutableStateFlow(true)

    init {
        worker.post { hasBoth.value = find(true) != null && find(false) != null }
    }

    fun useFront(front: Boolean) {
        wantedFront = front
        refresh()
    }

    fun addViewer(sink: VideoSink) {
        viewers += sink
        refresh()
    }

    fun removeViewer(sink: VideoSink) {
        viewers -= sink
        refresh()
    }

    /** Send pictures to the encoder. Also changes the size while it is running. */
    fun startStream(observer: CapturerObserver, picture: Picture) {
        streamPicture = picture
        stream = observer
        refresh()
    }

    fun stopStream() {
        stream = null
        streamPicture = null
        refresh()
    }

    /** Open the camera again. */
    fun restart() {
        worker.post { close() }
        refresh()
    }

    private fun refresh() {
        worker.post {
            attempts = 0
            update()
        }
    }

    private fun update() {
        worker.removeCallbacks(retry)
        val picture = streamPicture ?: PREVIEW.takeIf { viewers.isNotEmpty() }
        if (picture == null) {
            close()
            trouble.value = null
            return
        }
        val id = find(wantedFront) ?: find(!wantedFront)
        if (id == null) return fail(Texts.NO_CAMERA)
        val wish = Wish(id, picture.width, picture.height, picture.fps)
        if (wish == running) return
        close()
        open(wish)
    }

    private fun open(wish: Wish) {
        try {
            val sensor = manager.getCameraCharacteristics(wish.id)
            val angle = sensor.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90
            val front = sensor.get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_FRONT
            LiveKit.init(context)
            val textures = SurfaceTextureHelper.create("camera-pictures", egl.eglBaseContext)
                ?: return fail(Texts.CAMERA_FAILED)
            val camera = Camera2Capturer(context, wish.id, Events(wish))
            camera.initialize(textures, context, Pictures(angle, front))
            camera.startCapture(wish.width, wish.height, wish.fps)
            helper = textures
            capturer = camera
            running = wish
        } catch (error: CameraAccessException) {
            fail(Texts.CAMERA_FAILED, error)
        } catch (error: RuntimeException) {
            fail(Texts.CAMERA_FAILED, error)
        }
    }

    private fun close() {
        running = null
        turn++
        capturer?.run {
            try {
                stopCapture()
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
            }
            dispose()
        }
        capturer = null
        helper?.dispose()
        helper = null
    }

    private fun fail(reason: String, error: Exception? = null) {
        if (trouble.value != reason) RobotLog.warn(reason + error?.let { " ($it)" }.orEmpty())
        trouble.value = reason
        close()
        worker.removeCallbacks(retry)
        worker.postDelayed(retry, minOf(2_000L shl minOf(attempts++, 4), 30_000))
    }

    private fun find(front: Boolean): String? = try {
        val facing = if (front) CameraCharacteristics.LENS_FACING_FRONT else CameraCharacteristics.LENS_FACING_BACK
        manager.cameraIdList.firstOrNull {
            manager.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == facing
        }
    } catch (_: CameraAccessException) {
        null
    } catch (_: IllegalArgumentException) {
        null // some phones list cameras that they do not have
    }

    private inner class Events(private val wish: Wish) : CameraVideoCapturer.CameraEventsHandler {
        private val own = turn

        private fun failed(reason: String) {
            worker.post { if (own == turn) fail(reason) }
        }

        override fun onCameraError(error: String?) {
            RobotLog.warn("Camera: $error")
            failed(Texts.CAMERA_FAILED)
        }

        override fun onCameraDisconnected() = failed(Texts.CAMERA_BUSY)
        override fun onCameraFreezed(error: String?) = failed(Texts.CAMERA_FROZEN)
        override fun onCameraOpening(name: String?) = Unit
        override fun onCameraClosed() = Unit
        override fun onFirstFrameAvailable() {
            worker.post {
                if (own == turn) {
                    attempts = 0
                    trouble.value = null
                }
            }
        }
    }

    private inner class Pictures(private val sensorAngle: Int, private val front: Boolean) : CapturerObserver {
        override fun onCapturerStarted(success: Boolean) = Unit
        override fun onCapturerStopped() = Unit

        override fun onFrameCaptured(frame: VideoFrame) {
            // The library asks the display, which turns upright again while the screen is off.
            val held = if (front) sensorAngle + displayRotation else sensorAngle + 360 - displayRotation
            val rotation = (held + extraRotation) % 360
            upright = rotation % 180 != 0
            val turned = VideoFrame(frame.buffer, rotation, frame.timestampNs)
            for (viewer in viewers) viewer.onFrame(turned)
            val picture = streamPicture ?: return
            // Cameras often deliver more than they were asked for.
            val interval = 1_000_000_000L / picture.fps
            if (frame.timestampNs < nextFrameAt - interval / 4) return
            nextFrameAt = maxOf(nextFrameAt + interval, frame.timestampNs + interval / 4)
            stream?.onFrameCaptured(turned)
        }
    }

    private companion object {
        val PREVIEW = Picture(1280, 720, 25, 0)
    }
}
