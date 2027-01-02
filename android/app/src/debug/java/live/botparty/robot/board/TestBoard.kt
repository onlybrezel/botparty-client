package live.botparty.robot.board

import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket
import kotlin.concurrent.thread

/**
 * A board on the network instead of USB, for the emulator: every line goes to this address.
 * See docs/development.md.
 */
object TestBoard : SerialDevices {
    @Volatile private var device: Device? = null

    fun use(address: String?) {
        if (address != null) device = Device(address)
    }

    override fun first(): SerialDevice? = device?.takeIf { it.reachable }

    private class Device(private val address: String) : SerialDevice {
        override val id = address
        override val name = "Test board"
        override val allowed = true
        override fun requestPermission() = Unit

        @Volatile var reachable = true

        override fun open(baudRate: Int, onLost: () -> Unit): SerialPort {
            val socket = Socket()
            socket.connect(InetSocketAddress(address.substringBefore(':'), address.substringAfter(':').toInt()), 1_000)
            socket.tcpNoDelay = true
            thread(isDaemon = true) {
                try {
                    while (socket.getInputStream().read() >= 0) Unit
                } catch (_: IOException) {
                    // closed
                }
                onLost()
            }
            return object : SerialPort {
                override fun write(data: ByteArray) = socket.getOutputStream().write(data)
                override fun close() = socket.close()
            }
        }
    }
}
