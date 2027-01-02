package live.botparty.robot.net

import java.io.IOException
import java.net.URI
import java.net.URISyntaxException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.Call
import okhttp3.Callback
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response

fun httpClient(): OkHttpClient = OkHttpClient.Builder()
    .connectTimeout(10, TimeUnit.SECONDS)
    .pingInterval(10, TimeUnit.SECONDS) // for the control connection
    .followRedirects(false)
    .build()

sealed interface ClaimResult {
    class Success(val claim: Claim) : ClaimResult

    /** A new try does not help. [message] comes from the server if a moderator took the robot offline. */
    class Rejected(val message: String?) : ClaimResult

    class Unreachable(val reason: String) : ClaimResult
}

/** HTTP requests to the BotParty server. */
class Server(private val http: OkHttpClient, private val allowInsecure: Boolean) {
    /** Sign in with the connection code. Ties the robot to this phone the first time. */
    suspend fun claim(connection: Connection, deviceKey: String): ClaimResult {
        val body = buildJsonObject {
            put("claimToken", connection.code)
            put("deviceKey", deviceKey)
        }
        val (status, text) = try {
            post("${connection.server}/api/v1/robots/claim", body, null, 10)
        } catch (error: IOException) {
            return ClaimResult.Unreachable("The server cannot be reached (${error.javaClass.simpleName}).")
        }
        if (status == 401 || status == 403) {
            val message = parseObject(text)?.text("message")?.takeIf { "moderator" in it }
            return ClaimResult.Rejected(message?.let { redact(it).take(200) })
        }
        if (status != 200 && status != 201) return ClaimResult.Unreachable("The server answered with HTTP $status.")
        val claim = parseObject(text)?.let(Claim::from)
            ?: return ClaimResult.Unreachable("The server sent an unreadable answer.")
        val videoUrl = cleanVideoUrl(claim.videoUrl, allowInsecure)
            ?: return ClaimResult.Unreachable("The server sent a video address that is not encrypted.")
        return ClaimResult.Success(Claim(claim.robotId, claim.videoToken, videoUrl, claim.robotToken, claim.stream))
    }

    /** Status and text of the answer. */
    @Throws(IOException::class)
    suspend fun post(url: String, body: JsonObject, robotToken: String?, timeoutSeconds: Long): Pair<Int, String> {
        val request = Request.Builder().url(url).post(body.toString().toRequestBody(JSON))
        if (robotToken != null) request.header("Authorization", "Bearer $robotToken")
        val call = http.newCall(request.build())
        call.timeout().timeout(timeoutSeconds, TimeUnit.SECONDS)
        return suspendCancellableCoroutine { result ->
            result.invokeOnCancellation { call.cancel() }
            call.enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    if (result.isActive) result.resumeWithException(e)
                }

                override fun onResponse(call: Call, response: Response) {
                    val answer = runCatching { response.use { it.code to it.body?.string().orEmpty() } }
                    if (!result.isActive) return
                    answer.fold({ result.resume(it) }, { result.resumeWithException(it as? IOException ?: IOException(it)) })
                }
            })
        }
    }

    private companion object {
        val JSON = "application/json".toMediaType()
    }
}

/** LiveKit adds /rtc itself, so an address that already ends with it has to be shortened. */
fun cleanVideoUrl(url: String, allowInsecure: Boolean): String? {
    val cleaned = url.trim().trimEnd('/').removeSuffix("/rtc")
    val uri = try {
        URI(cleaned)
    } catch (_: URISyntaxException) {
        return null
    }
    val secure = uri.scheme == "wss" || (uri.scheme == "ws" && allowInsecure)
    return cleaned.takeIf { secure && uri.host != null }
}
