package live.botparty.robot.media

/** Chooses the pictures to send. Cameras often deliver more than they were asked for. */
class Pace {
    private var next = Long.MIN_VALUE / 2

    fun takes(timestampNs: Long, fps: Int): Boolean {
        val interval = 1_000_000_000L / fps
        if (timestampNs < next - interval / 4) return false
        next = maxOf(next + interval, timestampNs + interval / 4)
        return true
    }
}
