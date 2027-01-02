package live.botparty.robot.media

/**
 * How many steps smaller the picture has to be. Goes up at once and comes down one step
 * at a time, so that the picture does not jump back and forth.
 */
class Heat(private val calmMillis: Long = 180_000, private val now: () -> Long) {
    var steps = 0
        private set
    private var changedAt = now()

    /** True if the steps have changed. */
    fun update(level: Int): Boolean {
        val target = level.coerceIn(0, MAX_STEPS)
        val before = steps
        when {
            target > steps -> steps = target
            target == steps -> changedAt = now()
            now() - changedAt >= calmMillis -> steps--
        }
        if (steps != before) changedAt = now()
        return steps != before
    }

    companion object {
        const val MAX_STEPS = 3

        /** PowerManager.THERMAL_STATUS_...: moderate is 2, severe 3, critical 4. */
        fun fromThermalStatus(status: Int): Int = status - 1

        /** For phones before Android 10, which only know the temperature of the battery. */
        fun fromBattery(celsius: Double?): Int = when {
            celsius == null || celsius < 43 -> 0
            celsius < 46 -> 1
            celsius < 49 -> 2
            else -> 3
        }
    }
}
