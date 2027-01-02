package live.botparty.robot.control

/** Command names, the same rules as in hardware/common.py. */
private val ALIASES = mapOf(
    "f" to "forward", "forwards" to "forward",
    "b" to "backward", "back" to "backward", "backwards" to "backward", "reverse" to "backward",
    "l" to "left",
    "r" to "right",
    "s" to "stop",
)
private val SEPARATORS = Regex("[\\s-]+")
private val MOVEMENT = Regex(
    "(^|_)(forwards?|backwards?|back|reverse|left|right|up|down|drive|move|turn|rotate|spin" +
        "|strafe|steer|throttle|joystick|go|run)(_|$)",
)

fun canonicalCommand(command: String): String {
    val name = command.trim().lowercase().replace(SEPARATORS, "_")
    return ALIASES[name] ?: name
}

/** True for names such as forward, turn_left or arm_up. They stop by themselves. */
fun isMovement(command: String): Boolean = MOVEMENT.containsMatchIn(canonicalCommand(command))

private val SPEECH_COMMANDS = setOf("say", "speak", "tts")
private val SPEECH_PREFIXES = listOf("tts:", "tts.", "tts_", "say:", "speak:")
private val SPEECH_SUFFIXES = listOf("_tts")

/** Commands for a robot that talks. The phone does not, and the board must not see them as its own. */
fun isSpeech(command: String): Boolean {
    val name = command.trim().lowercase()
    return name in SPEECH_COMMANDS || SPEECH_PREFIXES.any(name::startsWith) || SPEECH_SUFFIXES.any(name::endsWith)
}
