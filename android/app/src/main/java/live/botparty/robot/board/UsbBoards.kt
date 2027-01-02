package live.botparty.robot.board

import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import com.hoho.android.usbserial.driver.UsbSerialDriver
import com.hoho.android.usbserial.driver.UsbSerialPort
import com.hoho.android.usbserial.driver.UsbSerialProber
import java.io.IOException
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/** Boards on the USB port: everything with a CDC/ACM, CH340, CP210x, FTDI or PL2303 chip. */
class UsbBoards(private val context: Context) : SerialDevices {
    private val manager = context.getSystemService(UsbManager::class.java)
    private val prober = UsbSerialProber.getDefaultProber()

    override fun first(): SerialDevice? =
        manager.deviceList.values.sortedBy { it.deviceName }.firstNotNullOfOrNull { device ->
            prober.probeDevice(device)?.let { Board(device, it) }
        }

    private inner class Board(private val device: UsbDevice, private val driver: UsbSerialDriver) : SerialDevice {
        override val id = "${device.deviceName}#${device.deviceId}"
        override val name = boardName(device.vendorId, device.productId, device.productName)
        override val allowed get() = manager.hasPermission(device)

        override fun requestPermission() {
            val answer = Intent(PERMISSION).setPackage(context.packageName)
            // The system adds the answer to the intent, so it has to be changeable.
            val flags = if (android.os.Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            manager.requestPermission(device, PendingIntent.getBroadcast(context, 0, answer, flags))
        }

        override fun open(baudRate: Int, onLost: () -> Unit): SerialPort {
            val connection = manager.openDevice(device) ?: throw IOException("no access to the device")
            val port = driver.ports.first()
            try {
                port.open(connection)
                port.setParameters(baudRate, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
                // Like a serial monitor: restarts an Uno, and a Leonardo only talks when DTR is set.
                try {
                    port.dtr = true
                    port.rts = true
                } catch (_: UnsupportedOperationException) {
                    // some chips have no such lines
                }
            } catch (error: Exception) {
                runCatching { port.close() }
                connection.close()
                throw error as? IOException ?: IOException(error)
            }
            return Port(port, onLost)
        }
    }

    private class Port(private val port: UsbSerialPort, private val onLost: () -> Unit) : SerialPort {
        private val closed = AtomicBoolean()

        init {
            // Nobody needs the answers, but a board with its own USB waits if they are not fetched.
            thread(name = "board-answers", isDaemon = true) {
                val buffer = ByteArray(maxOf(port.readEndpoint?.maxPacketSize ?: 64, 64))
                try {
                    while (!closed.get()) port.read(buffer, 0)
                } catch (_: IOException) {
                    if (!closed.get()) onLost()
                } catch (_: RuntimeException) {
                    if (!closed.get()) onLost()
                }
            }
        }

        override fun write(data: ByteArray) = port.write(data, WRITE_TIMEOUT)

        override fun close() {
            if (!closed.compareAndSet(false, true)) return
            try {
                port.close()
            } catch (_: IOException) {
                // already unplugged
            }
        }
    }

    companion object {
        const val PERMISSION = "live.botparty.robot.USB_PERMISSION"
        private const val WRITE_TIMEOUT = 500

        fun isSerial(device: UsbDevice): Boolean =
            device.deviceClass == UsbConstants.USB_CLASS_COMM || UsbSerialProber.getDefaultProber().probeDevice(device) != null
    }
}

/** A name that people know. Cheap boards only give the name of their USB chip or none at all. */
fun boardName(vendor: Int, product: Int, reported: String?): String {
    val name = reported?.trim().orEmpty()
    return when (vendor) {
        0x2341, 0x2A03 -> ARDUINOS[product and 0xFF] ?: name.ifEmpty { "Arduino" }
        0x1A86 -> "Board with CH340 chip"
        0x10C4 -> "Board with CP210x chip"
        0x0403 -> "Board with FTDI chip"
        0x067B -> "Board with PL2303 chip"
        else -> name.ifEmpty { "USB board" }
    }
}

private val ARDUINOS = mapOf(
    0x43 to "Arduino Uno", 0x01 to "Arduino Uno",
    0x42 to "Arduino Mega", 0x10 to "Arduino Mega",
    0x36 to "Arduino Leonardo", 0x37 to "Arduino Micro",
)
