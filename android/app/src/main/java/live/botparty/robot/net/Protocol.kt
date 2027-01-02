package live.botparty.robot.net

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.put

/** The same messages as in botparty_robot/protocol.py. Null means the same as a missing field. */
object Protocol {
    const val VERSION = 1
    const val MAX_MESSAGE_CHARS = 64 * 1024

    const val ERROR = "error"
    const val ROBOT_CLAIM = "robot:claim"
    const val ROBOT_HEARTBEAT = "robot:heartbeat"
    const val ROBOT_TELEMETRY = "robot:telemetry"
    const val ROBOT_ACTIONS_PULL = "robot:actions:pull"
    const val ROBOT_ACTIONS = "robot:actions"
    const val CONTROL_COMMAND = "control:command"
    const val CONTROL_ACK = "control:ack"
    const val CONTROL_EMERGENCY_STOP = "control:emergency-stop"
    const val SERVER_SHUTDOWN = "server:shutdown"
}

/** Null if the text is not a JSON object. */
fun parseObject(raw: String): JsonObject? =
    try {
        Json.parseToJsonElement(raw) as? JsonObject
    } catch (_: IllegalArgumentException) {
        null
    } catch (_: StackOverflowError) {
        null // thousands of nested brackets
    }

fun JsonObject.value(key: String): JsonElement? = get(key)?.takeIf { it !is JsonNull }

fun JsonObject.obj(key: String): JsonObject? = get(key) as? JsonObject

fun JsonObject.text(key: String): String? = (value(key) as? JsonPrimitive)?.takeIf { it.isString }?.contentOrNull

fun JsonObject.number(key: String): Double? =
    (value(key) as? JsonPrimitive)?.takeIf { !it.isString }?.doubleOrNull?.takeIf { it.isFinite() }

fun JsonObject.flag(key: String): Boolean? = (value(key) as? JsonPrimitive)?.takeIf { !it.isString }?.booleanOrNull

class Message(val event: String, val data: JsonObject)

fun readMessage(raw: String): Message {
    val payload = if (raw.length <= Protocol.MAX_MESSAGE_CHARS) parseObject(raw) else null
    return Message(payload?.text("event").orEmpty(), payload?.obj("data") ?: JsonObject(emptyMap()))
}

fun writeMessage(event: String, data: JsonObject): String =
    buildJsonObject {
        put("event", event)
        put("data", data)
    }.toString()

data class ControlCommand(val command: String, val id: String? = null, val value: JsonElement? = null) {
    companion object {
        fun from(data: JsonObject): ControlCommand? {
            val command = data.text("command")?.takeIf { it.length in 1..64 } ?: return null
            return ControlCommand(command, data.text("commandId"), data.value("value"))
        }
    }
}

/** What the owner chose on the website. */
data class StreamPolicy(
    val bitrateLimit: Int? = null,
    /** Camera ID to a name from [Picture]. */
    val pictures: Map<String, String> = emptyMap(),
    /** Pause the camera and the microphone while nobody is watching. */
    val efficiencyMode: Boolean = true,
) {
    companion object {
        fun from(data: JsonObject) = StreamPolicy(
            bitrateLimit = data.number("targetBitrateKbps")?.toInt()?.takeIf { it > 0 },
            pictures = data.obj("pictures").orEmpty().mapNotNull { (id, name) ->
                (name as? JsonPrimitive)?.contentOrNull?.let { id to it }
            }.toMap(),
            efficiencyMode = data.flag("efficiencyMode") ?: true,
        )
    }
}

/** Written by hand so that no secret can end up in a log by printing the object. */
class Claim(
    val robotId: String,
    val videoToken: String,
    val videoUrl: String,
    val robotToken: String,
    val stream: StreamPolicy?,
) {
    companion object {
        fun from(data: JsonObject): Claim? {
            fun required(key: String) = data.text(key)?.takeIf { it.isNotEmpty() }
            return Claim(
                robotId = required("robotId") ?: return null,
                videoToken = required("token") ?: return null,
                videoUrl = required("livekitUrl") ?: return null,
                robotToken = required("robotAuthToken") ?: return null,
                stream = data.obj("stream")?.let(StreamPolicy::from),
            )
        }
    }
}

class RemoteAction(val id: String, val type: String, val durationSec: Double?)

/** Unreadable entries are left out, the others still count. */
fun readActions(data: JsonObject): List<RemoteAction> =
    (data["actions"] as? JsonArray).orEmpty().mapNotNull { item ->
        val action = item as? JsonObject ?: return@mapNotNull null
        val id = action.text("id")?.takeIf { it.isNotEmpty() } ?: return@mapNotNull null
        RemoteAction(id, action.text("type") ?: return@mapNotNull null, action.number("durationSec"))
    }
