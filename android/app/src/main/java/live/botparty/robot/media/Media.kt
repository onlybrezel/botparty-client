package live.botparty.robot.media

import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import live.botparty.robot.net.StreamPolicy
import live.botparty.robot.net.redact

data class Picture(val width: Int, val height: Int, val fps: Int, val kbps: Int) {
    companion object {
        /** Without a choice on the website, like the default of the Python client. */
        val DEFAULT = Picture(1280, 720, 25, 1200)

        private val CHOICES = mapOf(
            "DATA_SAVER" to Picture(640, 360, 20, 500),
            "SMOOTH" to Picture(864, 480, 30, 2500),
            "BALANCED" to Picture(1280, 720, 25, 2000),
            "SHARP" to Picture(1920, 1080, 30, 5000),
        )

        private val SIZES = listOf(1920 to 1080, 1280 to 720, 864 to 480, 640 to 360)

        /** The bitrate from the website is a limit for a camera without a picture of its own. */
        fun from(policy: StreamPolicy): Picture =
            CHOICES[policy.pictures[CAMERA_ID]]
                ?: DEFAULT.copy(kbps = minOf(policy.bitrateLimit ?: DEFAULT.kbps, DEFAULT.kbps))
    }

    /** Less work for a phone that is too hot. Each step is one size smaller. */
    fun cooler(steps: Int): Picture {
        if (steps <= 0) return this
        val size = SIZES.indexOfFirst { it.first <= width }.coerceAtLeast(0) + steps
        val (width, height) = SIZES[minOf(size, SIZES.lastIndex)]
        return Picture(width, height, minOf(fps, listOf(25, 20, 15)[minOf(steps, 3) - 1]), kbps)
    }
}

/** The phone sends one camera at a time. The website knows it by this name. */
const val CAMERA_ID = "front"

enum class CameraState { OFF, STARTING, LIVE, ERROR }

data class CameraReport(
    val label: String,
    val state: CameraState,
    val width: Int,
    val height: Int,
    val targetFps: Int,
    val fps: Double? = null,
    val paused: Boolean = false,
    val error: String? = null,
) {
    fun toJson(): JsonObject = buildJsonObject {
        put("id", CAMERA_ID)
        put("label", label)
        put("state", state.name.lowercase())
        put("width", width)
        put("height", height)
        put("targetFps", targetFps)
        if (paused) put("paused", true)
        if (error != null) put("error", redact(error).take(200))
        if (fps != null) put("fps", fps)
    }
}

data class MediaState(
    val connected: Boolean = false,
    val viewers: Int = 0,
    /** Nobody is watching, so the camera and the microphone are off. */
    val resting: Boolean = false,
    val camera: CameraState = CameraState.OFF,
    val problem: String? = null,
    val microphoneProblem: String? = null,
)

/** Sends the camera and the microphone to the video server. */
interface Media {
    val state: StateFlow<MediaState>

    /** Pictures that reached the video server since the start. */
    val frames: Long

    fun report(): CameraReport

    fun setPolicy(policy: StreamPolicy)

    /** "Restart video" from the dashboard. */
    fun restart()

    /** Sends until the connection ends. A camera without a picture does not end it. */
    suspend fun run(url: String, token: String)
}
