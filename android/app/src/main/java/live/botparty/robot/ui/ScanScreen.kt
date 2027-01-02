package live.botparty.robot.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleStartEffect
import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.MultiFormatReader
import com.google.zxing.NotFoundException
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.common.HybridBinarizer
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import live.botparty.robot.Texts
import live.botparty.robot.media.PhoneCamera
import live.botparty.robot.net.Connection
import live.botparty.robot.net.readConnectLink
import livekit.org.webrtc.VideoFrame
import livekit.org.webrtc.VideoSink

@Composable
fun ScanScreen(camera: PhoneCamera, allowInsecure: Boolean, onFound: (Connection) -> Unit, onBack: () -> Unit) {
    var other by remember { mutableStateOf(false) }
    val found by rememberUpdatedState(onFound)
    val view = LocalView.current

    LifecycleStartEffect(camera) {
        var done = false
        val scanner = QrScanner { text ->
            val connection = readConnectLink(text, allowInsecure)
            view.post {
                if (connection == null) {
                    other = true
                } else if (!done) {
                    done = true
                    found(connection)
                }
            }
        }
        camera.addViewer(scanner)
        onStopOrDispose {
            camera.removeViewer(scanner)
            scanner.close()
        }
    }

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        CameraPreview(camera, mirror = false, Modifier.fillMaxSize(), crop = true)
        Canvas(Modifier.fillMaxSize()) {
            val side = minOf(size.width, size.height) * 0.62f
            val corner = Offset((size.width - side) / 2, (size.height - side) / 2)
            drawRoundRect(Color.White, corner, Size(side, side), CornerRadius(20.dp.toPx()), Stroke(3.dp.toPx()))
        }
        IconButton(
            live.botparty.robot.R.drawable.ic_back, Texts.BACK, onBack,
            Modifier.safeArea().padding(8.dp), Color.White, Color(0x99000000),
        )
        Column(
            Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(Color(0xB3000000))
                .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Bottom))
                .padding(16.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(
                if (other) Texts.SCAN_OTHER else Texts.SCAN_TEXT,
                Modifier.widthIn(max = 420.dp),
                color = Color.White,
                align = TextAlign.Center,
            )
        }
    }
}

/** Looks for a QR code in some of the pictures. Works without Google services. */
private class QrScanner(private val onText: (String) -> Unit) : VideoSink {
    private val worker = Executors.newSingleThreadExecutor()
    private val busy = AtomicBoolean()
    private val reader = MultiFormatReader().apply {
        setHints(
            mapOf(
                DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE),
                DecodeHintType.TRY_HARDER to true,
                DecodeHintType.ALSO_INVERTED to true, // dark web pages
            ),
        )
    }

    override fun onFrame(frame: VideoFrame) {
        if (!busy.compareAndSet(false, true)) return
        val picture = frame.buffer.toI420() ?: return busy.set(false)
        val width = picture.width
        val height = picture.height
        val stride = picture.strideY
        val light = ByteArray(stride * (height - 1) + width)
        picture.dataY.get(light)
        picture.release()
        if (worker.isShutdown) return
        worker.execute {
            try {
                val source = PlanarYUVLuminanceSource(light, stride, height, 0, 0, width, height - 1, false)
                onText(reader.decodeWithState(BinaryBitmap(HybridBinarizer(source))).text)
            } catch (_: NotFoundException) {
                // nothing in this picture
            } finally {
                reader.reset()
                Thread.sleep(PAUSE)
                busy.set(false)
            }
        }
    }

    fun close() = worker.shutdown()

    private companion object {
        const val PAUSE = 80L
    }
}
