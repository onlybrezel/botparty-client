package live.botparty.robot.control

/** A command wants to run while the robot is stopped. */
class RobotStopped : Exception("the robot is stopped")

/** Lets one command run until the next stop. */
class Permit internal constructor(private val stops: () -> Long) {
    private val issuedAt = stops()

    val active get() = stops() == issuedAt

    fun ensureActive() {
        if (!active) throw RobotStopped()
    }
}

/**
 * Every stop ends the permits of all running commands; only an emergency stop stays in force.
 *
 * Can be called from every thread: the red button must not wait for anything.
 */
class Safety {
    private val lock = Any()

    @Volatile private var stops = 0L
    private var stopped = false

    @Volatile var emergency = false
        private set

    /** How often an emergency stop was pressed. */
    @Volatile var emergencies = 0
        private set

    fun issuePermit(): Permit = synchronized(lock) {
        if (stopped) throw RobotStopped()
        Permit { stops }
    }

    fun stop(emergency: Boolean = false) = synchronized(lock) {
        stopped = true
        stops++
        if (emergency) {
            this.emergency = true
            emergencies++
        }
    }

    /** Allow commands again after a normal stop. Does nothing during an emergency stop. */
    fun rearm() = synchronized(lock) {
        if (!emergency) stopped = false
    }

    /** Release the emergency stop, but not one that was pressed after [seen] were counted. */
    fun release(seen: Int): Boolean = synchronized(lock) {
        if (emergencies == seen) {
            emergency = false
            stopped = false
        }
        !emergency
    }
}
