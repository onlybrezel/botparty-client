package live.botparty.robot.media

/** Efficiency mode: everything rests a minute after the last viewer has left. */
class RestTimer(private val restAfterMillis: Long = 60_000, private val now: () -> Long) {
    private var watchedAt = now()

    fun start() {
        watchedAt = now()
    }

    fun shouldRest(watched: Boolean, efficiencyMode: Boolean): Boolean {
        if (watched || !efficiencyMode) watchedAt = now()
        return now() - watchedAt >= restAfterMillis
    }
}

/** Cameras from OBS are in the room too, but they are named robot-... and watch nothing. */
fun countViewers(identities: Iterable<String>): Int = identities.count { !it.startsWith("robot-") }
