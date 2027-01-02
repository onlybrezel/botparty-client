package live.botparty.robot.media

import android.content.Context
import android.media.MediaRecorder
import io.livekit.android.AudioOptions
import io.livekit.android.LiveKit
import io.livekit.android.LiveKitOverrides
import io.livekit.android.RoomOptions
import io.livekit.android.audio.NoAudioHandler
import io.livekit.android.ConnectOptions
import io.livekit.android.events.DisconnectReason
import io.livekit.android.events.RoomEvent
import io.livekit.android.events.collect
import io.livekit.android.room.Room
import io.livekit.android.room.participant.AudioTrackPublishOptions
import io.livekit.android.room.participant.VideoTrackPublishOptions
import io.livekit.android.room.track.LocalAudioTrack
import io.livekit.android.room.track.LocalAudioTrackOptions
import io.livekit.android.room.track.LocalVideoTrack
import io.livekit.android.room.track.LocalVideoTrackOptions
import io.livekit.android.room.track.Track
import io.livekit.android.room.track.VideoCaptureParameter
import io.livekit.android.room.track.VideoCodec
import io.livekit.android.room.track.VideoEncoding
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import live.botparty.robot.Texts
import live.botparty.robot.net.RobotLog
import live.botparty.robot.net.StreamPolicy
import live.botparty.robot.net.oneDecimal
import livekit.org.webrtc.CapturerObserver
import livekit.org.webrtc.HardwareVideoEncoderFactory
import livekit.org.webrtc.SurfaceTextureHelper
import livekit.org.webrtc.VideoCapturer

/** Publishes the camera and the microphone, with the rules of client_media.py. */
class LiveKitMedia(
    private val context: Context,
    private val camera: PhoneCamera,
    private val cameraLabel: () -> String,
    private val heatSteps: () -> Int,
) : Media {
    override val state = MutableStateFlow(MediaState())

    @Volatile override var frames = 0L
        private set

    @Volatile private var policy = StreamPolicy()
    @Volatile private var microphoneWanted = false
    @Volatile private var fps: Double? = null
    private val wake = Channel<Unit>(Channel.CONFLATED)
    @Volatile private var restartVideo = false

    private var room: Room? = null
    private var video: LocalVideoTrack? = null
    private var audio: LocalAudioTrack? = null
    private var published: Picture? = null // the choice of the website
    private var captured: Picture? = null // what the camera does now, smaller when the phone is hot
    private var sent = Measure()
    private var problem: String? = null
    private val rest = RestTimer { System.nanoTime() / 1_000_000 }

    private class Measure(
        var framesSent: Long = 0,
        var packets: Long = 0,
        var progressAt: Long = now(),
        var delivered: Boolean = false,
        var windowStart: Long = now(),
        var windowFrames: Long = 0,
    )

    override fun setPolicy(policy: StreamPolicy) {
        this.policy = policy
        wake.trySend(Unit)
    }

    fun useMicrophone(on: Boolean) {
        microphoneWanted = on
        if (!on) state.update { it.copy(microphoneProblem = null) }
        wake.trySend(Unit)
    }

    /** The heat has changed. */
    fun adjust() {
        wake.trySend(Unit)
    }

    override fun restart() {
        restartVideo = true
        wake.trySend(Unit)
    }

    override fun report(): CameraReport {
        val now = state.value
        val picture = captured ?: Picture.from(policy).cooler(heatSteps())
        return CameraReport(
            label = cameraLabel(),
            state = now.camera,
            width = if (camera.upright) picture.height else picture.width,
            height = if (camera.upright) picture.width else picture.height,
            targetFps = picture.fps,
            fps = fps.takeIf { now.camera == CameraState.LIVE },
            paused = now.resting,
            error = now.problem,
        )
    }

    override suspend fun run(url: String, token: String) = withContext(Dispatchers.Default) {
        val room = room ?: create().also { room = it }
        val ended = CompletableDeferred<String>()
        try {
            coroutineScope {
                val events = launch(start = CoroutineStart.UNDISPATCHED) {
                    room.events.collect { event ->
                        when (event) {
                            is RoomEvent.Disconnected -> ended.complete(reason(event.reason))
                            is RoomEvent.ParticipantConnected,
                            is RoomEvent.ParticipantDisconnected,
                            is RoomEvent.RecordingStatusChanged,
                            -> wake.trySend(Unit)
                            else -> Unit
                        }
                    }
                }
                try {
                    room.connect(url, token, ConnectOptions(autoSubscribe = false))
                } catch (error: CancellationException) {
                    throw error
                } catch (error: Exception) {
                    say(Texts.VIDEO_UNREACHABLE)
                    events.cancel()
                    return@coroutineScope
                }
                if (problem != null) RobotLog.info("The video server is reachable again")
                problem = null
                rest.start()
                state.update { it.copy(connected = true) }
                val work = launch { work(room, ended) }
                say(ended.await())
                work.cancel()
                events.cancel()
            }
        } finally {
            withContext(NonCancellable) {
                unpublishVideo(room)
                unpublishAudio(room)
                room.disconnect()
                fps = null
                state.value = MediaState(problem = problem)
            }
        }
    }

    /** Give the camera and all native memory back. */
    fun release() {
        room?.release()
        room = null
    }

    private fun create(): Room = LiveKit.create(
        context,
        RoomOptions(adaptiveStream = false, dynacast = false),
        LiveKitOverrides(
            eglBase = camera.egl,
            audioOptions = AudioOptions(
                // The phone only listens, so there is nothing to route and no echo to remove.
                audioHandler = NoAudioHandler(),
                disableAudioPrewarming = true,
                disableCommunicationModeWorkaround = true,
                javaAudioDeviceModuleCustomizer = { it.setAudioSource(MediaRecorder.AudioSource.MIC) },
            ),
        ),
    )

    private suspend fun work(room: Room, ended: CompletableDeferred<String>) {
        var videoRetryAt = 0L
        var videoRetry = 2_000L
        var audioRetryAt = 0L
        while (true) {
            val viewers = countViewers(room.remoteParticipants.keys.map { it.value })
            val watched = viewers > 0 || room.isRecording
            var resting = rest.shouldRest(watched, policy.efficiencyMode)
            // A camera that does not work keeps trying, so that the owner sees when it does.
            if (resting && !state.value.resting && state.value.camera != CameraState.LIVE) resting = false
            if (resting != state.value.resting) {
                RobotLog.info(if (resting) "Nobody is watching, the video rests" else "The video starts again")
            }
            state.update { it.copy(viewers = viewers, resting = resting) }

            if (restartVideo) {
                restartVideo = false
                videoRetryAt = 0
                unpublishVideo(room)
                camera.restart()
            }
            val picture = Picture.from(policy)
            if (video != null && (resting || picture != published)) unpublishVideo(room)
            if (resting) {
                setCamera(CameraState.OFF, null)
            } else if (video == null && now() >= videoRetryAt) {
                setCamera(CameraState.STARTING, state.value.problem)
                if (!publishVideo(room, picture)) {
                    setCamera(CameraState.ERROR, Texts.VIDEO_REFUSED)
                    videoRetryAt = now() + videoRetry
                    videoRetry = minOf(videoRetry * 2, 30_000)
                } else {
                    videoRetry = 2_000
                }
            } else if (video != null) {
                feed(picture)
                checkDelivery(ended)
            }

            val listen = microphoneWanted && !resting
            if (!listen && audio != null) unpublishAudio(room)
            if (listen && audio == null && now() >= audioRetryAt) {
                if (!publishAudio(room)) audioRetryAt = now() + 10_000
            }
            withTimeoutOrNull(1_000) { wake.receive() }
        }
    }

    // --- Camera ---

    /** Takes the place of a camera in the library and hands on the pictures of [camera]. */
    private inner class Feed : VideoCapturer {
        var observer: CapturerObserver? = null

        override fun initialize(helper: SurfaceTextureHelper?, context: Context?, observer: CapturerObserver?) {
            this.observer = observer
        }

        override fun startCapture(width: Int, height: Int, fps: Int) {
            observer?.onCapturerStarted(true)
        }

        override fun stopCapture() {
            camera.stopStream()
            observer?.onCapturerStopped()
        }

        override fun changeCaptureFormat(width: Int, height: Int, fps: Int) = Unit
        override fun dispose() = Unit
        override fun isScreencast() = false
    }

    private suspend fun publishVideo(room: Room, picture: Picture): Boolean {
        val feed = Feed()
        val track = room.localParticipant.createVideoTrack(
            "camera",
            feed,
            LocalVideoTrackOptions(
                captureParams = VideoCaptureParameter(picture.width, picture.height, picture.fps),
            ),
        )
        video = track
        published = picture
        sent = Measure()
        track.startCapture()
        feed(picture)
        val done = withTimeoutOrNull(PUBLISH_TIMEOUT) {
            room.localParticipant.publishVideoTrack(
                track,
                VideoTrackPublishOptions(
                    name = "camera",
                    source = Track.Source.CAMERA,
                    videoEncoding = VideoEncoding(picture.kbps * 1000, picture.fps),
                    videoCodec = codec.codecName,
                    simulcast = false,
                ),
            )
        } == true
        if (!done) unpublishVideo(room)
        return done
    }

    /** Smaller pictures when the phone is hot, without publishing again. */
    private fun feed(picture: Picture) {
        val wanted = picture.cooler(heatSteps())
        val observer = (video?.capturer as? Feed)?.observer ?: return
        if (wanted == captured) return
        captured = wanted
        restartMeasuring()
        camera.startStream(observer, wanted)
    }

    private fun unpublishVideo(room: Room) {
        val track = video ?: return
        video = null
        published = null
        captured = null
        fps = null
        room.localParticipant.unpublishTrack(track, stopOnUnpublish = true)
        track.dispose()
    }

    private fun setCamera(camera: CameraState, problem: String?) {
        state.update { it.copy(camera = camera, problem = problem) }
    }

    private fun restartMeasuring() {
        sent.windowStart = now()
        sent.windowFrames = sent.framesSent
    }

    /** See whether pictures leave. After a longer outage a connection can stay stuck. */
    private suspend fun checkDelivery(ended: CompletableDeferred<String>) {
        val stats = withTimeoutOrNull(2_000) { video?.getRTCStats() }
        val outgoing = stats?.statsMap?.values?.firstOrNull { it.type == "outbound-rtp" }?.members
        val packets = (outgoing?.get("packetsSent") as? Number)?.toLong() ?: 0
        val count = (outgoing?.get("framesSent") as? Number)?.toLong() ?: 0
        val now = now()
        val cameraProblem = camera.problem.value
        if (packets > sent.packets) {
            sent.packets = packets
            sent.progressAt = now
            if (!sent.delivered) {
                sent.delivered = true
                RobotLog.info("The camera is live: ${captured?.width}x${captured?.height}, ${codec.codecName}")
                restartMeasuring()
            }
        }
        if (count > sent.framesSent) {
            frames += count - sent.framesSent
            sent.framesSent = count
        }
        if (now - sent.windowStart >= MEASURE) {
            fps = oneDecimal((sent.framesSent - sent.windowFrames) * 1000.0 / (now - sent.windowStart))
            restartMeasuring()
        }
        val quiet = now - sent.progressAt
        when {
            cameraProblem != null -> {
                sent.progressAt = now
                setCamera(CameraState.ERROR, cameraProblem)
            }
            quiet > DELIVERY_TIMEOUT && !sent.delivered -> setCamera(CameraState.ERROR, Texts.VIDEO_BLOCKED)
            quiet > STUCK_TIMEOUT && sent.delivered -> ended.complete(Texts.VIDEO_STUCK)
            sent.delivered -> setCamera(CameraState.LIVE, null)
        }
    }

    // --- Microphone ---

    private suspend fun publishAudio(room: Room): Boolean {
        val track = room.localParticipant.createAudioTrack(
            "microphone",
            LocalAudioTrackOptions(echoCancellation = false, noiseSuppression = true, autoGainControl = true),
        )
        audio = track
        val done = withTimeoutOrNull(PUBLISH_TIMEOUT) {
            room.localParticipant.publishAudioTrack(
                track,
                AudioTrackPublishOptions(name = "microphone", source = Track.Source.MICROPHONE),
            )
        } == true
        if (done) RobotLog.info("The microphone is live") else unpublishAudio(room)
        state.update { it.copy(microphoneProblem = if (done) null else Texts.MICROPHONE_FAILED) }
        return done
    }

    private fun unpublishAudio(room: Room) {
        val track = audio ?: return
        audio = null
        room.localParticipant.unpublishTrack(track, stopOnUnpublish = true)
        track.dispose()
    }

    private fun say(text: String) {
        if (text != problem) RobotLog.warn(text)
        problem = text
    }

    private fun reason(reason: DisconnectReason) =
        if (reason == DisconnectReason.DUPLICATE_IDENTITY) Texts.VIDEO_TWICE else Texts.VIDEO_LOST

    private val codec: VideoCodec by lazy {
        // Without a chip that encodes H.264 the phone has to do it with the processor, and then VP8 is lighter.
        val chip = HardwareVideoEncoderFactory(camera.egl.eglBaseContext, false, false)
        if (chip.supportedCodecs.any { it.name == "H264" }) VideoCodec.H264 else VideoCodec.VP8
    }

    private companion object {
        const val PUBLISH_TIMEOUT = 15_000L
        const val DELIVERY_TIMEOUT = 12_000L
        const val STUCK_TIMEOUT = 8_000L
        const val MEASURE = 5_000L

        fun now() = System.nanoTime() / 1_000_000
    }
}
