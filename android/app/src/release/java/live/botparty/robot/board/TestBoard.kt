package live.botparty.robot.board

/** Only debug builds have a test board. */
object TestBoard : SerialDevices {
    fun use(@Suppress("UNUSED_PARAMETER") address: String?) = Unit

    override fun first(): SerialDevice? = null
}
