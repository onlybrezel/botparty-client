package live.botparty.robot.ui

import android.view.ViewGroup
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.LifecycleStartEffect
import live.botparty.robot.media.PhoneCamera
import livekit.org.webrtc.RendererCommon.ScalingType
import livekit.org.webrtc.SurfaceViewRenderer

/** What the camera sees. Draws nothing while the app is not on the screen. */
@Composable
fun CameraPreview(camera: PhoneCamera, mirror: Boolean, modifier: Modifier = Modifier, crop: Boolean = false) {
    // Android holds back the first frame of the app until a picture like this is ready, up to a second.
    var started by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) {
        repeat(2) { withFrameNanos {} }
        started = true
    }
    if (!started) return

    val context = LocalContext.current
    val renderer = remember {
        SurfaceViewRenderer(context).apply {
            init(camera.egl.eglBaseContext, null)
            setEnableHardwareScaler(true)
            // Normally all of it, as the viewers see it.
            setScalingType(if (crop) ScalingType.SCALE_ASPECT_FILL else ScalingType.SCALE_ASPECT_FIT)
            layoutParams = ViewGroup.LayoutParams(WRAP_CONTENT, WRAP_CONTENT)
            setFpsReduction(PREVIEW_FPS)
        }
    }
    LaunchedEffect(mirror) { renderer.setMirror(mirror) }
    LifecycleStartEffect(camera, renderer) {
        camera.addViewer(renderer)
        onStopOrDispose { camera.removeViewer(renderer) }
    }
    // Without clipping it erases the whole screen on Android 8 and 9.
    AndroidView(factory = { renderer }, modifier.clipToBounds(), onRelease = { it.release() })
}

/** Tells the camera how the phone is held, for as long as the app is on the screen. */
@Composable
fun FollowRotation(camera: PhoneCamera) {
    val view = LocalView.current
    val configuration = androidx.compose.ui.platform.LocalConfiguration.current
    LifecycleStartEffect(configuration) {
        val display = view.display
        fun read() {
            camera.displayRotation = (display?.rotation ?: 0) * 90
        }
        // Turning by 180 degrees does not change the configuration.
        val displays = view.context.getSystemService(android.hardware.display.DisplayManager::class.java)
        val listener = object : android.hardware.display.DisplayManager.DisplayListener {
            override fun onDisplayAdded(id: Int) = Unit
            override fun onDisplayRemoved(id: Int) = Unit
            override fun onDisplayChanged(id: Int) {
                // The screen turns upright when it goes off, but the phone is still held the same way.
                if (display?.state == android.view.Display.STATE_ON) read()
            }
        }
        read()
        displays.registerDisplayListener(listener, null)
        onStopOrDispose { displays.unregisterDisplayListener(listener) }
    }
}

private const val PREVIEW_FPS = 20f
