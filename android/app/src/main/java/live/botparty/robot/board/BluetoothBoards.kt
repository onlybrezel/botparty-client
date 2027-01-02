package live.botparty.robot.board

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.location.LocationManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.ParcelUuid
import androidx.core.location.LocationManagerCompat
import java.io.IOException
import java.util.UUID
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ExecutionException
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import java.util.concurrent.atomic.AtomicBoolean
import live.botparty.robot.Texts
import live.botparty.robot.allowed

/** A board that the person has picked. */
data class BluetoothBoard(val address: String, val name: String)

/** The two usual ways to send text over Bluetooth LE: service and the characteristic to write to. */
private enum class TextService(service: String, write: String) {
    NORDIC_UART("6E400001-B5A3-F393-E0A9-E50E24DCCA9E", "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"), // ESP32 and similar
    HM_10("0000FFE0-0000-1000-8000-00805F9B34FB", "0000FFE1-0000-1000-8000-00805F9B34FB"); // module for an Arduino

    val service: UUID = UUID.fromString(service)
    val write: UUID = UUID.fromString(write)
}

/** What the app has to ask for before it may look for boards. Older versions call it location. */
val bluetoothPermissions: List<String> =
    if (Build.VERSION.SDK_INT >= 31) {
        listOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
    } else {
        listOf(Manifest.permission.ACCESS_FINE_LOCATION)
    }

/** The picked board on Bluetooth LE. Others are never connected. */
@SuppressLint("MissingPermission") // [SerialDevice.allowed] is checked before
class BluetoothBoards(private val context: Context, private val picked: () -> BluetoothBoard?) : SerialDevices {
    private val adapter = context.getSystemService(BluetoothManager::class.java)?.adapter

    override fun first(): SerialDevice? = picked()?.let(::Device)

    private inner class Device(private val board: BluetoothBoard) : SerialDevice {
        override val id = board.address
        override val name = board.name
        override val wireless = true
        override val bootMillis = 0L
        override val allowed
            get() = Build.VERSION.SDK_INT < 31 || context.allowed(Manifest.permission.BLUETOOTH_CONNECT)

        override fun requestPermission() = Unit // only a screen can ask, it shows a button

        override fun open(baudRate: Int, onLost: () -> Unit): SerialPort {
            val adapter = adapter ?: throw BoardException(Texts.NO_BLUETOOTH)
            if (!adapter.isEnabled) throw BoardException(Texts.BLUETOOTH_OFF)
            return try {
                BluetoothPort(context, adapter.getRemoteDevice(board.address), onLost).apply { connect() }
            } catch (_: IOException) {
                // The phone may have forgotten what kind of address this is. It knows again after seeing the board.
                val found = find() ?: throw BoardException(Texts.BLUETOOTH_SILENT)
                try {
                    BluetoothPort(context, found, onLost).apply { connect() }
                } catch (error: IOException) {
                    throw BoardException(Texts.BLUETOOTH_SILENT, error)
                }
            }
        }

        private fun find(): BluetoothDevice? {
            val scanner = adapter?.bluetoothLeScanner ?: return null
            val found = CompletableFuture<BluetoothDevice>()
            val callback = object : ScanCallback() {
                override fun onScanResult(type: Int, result: ScanResult) {
                    found.complete(result.device)
                }
            }
            return try {
                scanner.startScan(listOf(ScanFilter.Builder().setDeviceAddress(board.address).build()), FAST, callback)
                found.get(5, TimeUnit.SECONDS)
            } catch (_: TimeoutException) {
                null
            } catch (_: SecurityException) {
                null
            } finally {
                runCatching { scanner.stopScan(callback) }
            }
        }
    }
}

/** Sends lines to one board. Every write waits until the board or the phone has taken it. */
@SuppressLint("MissingPermission")
private class BluetoothPort(
    private val context: Context,
    private val device: BluetoothDevice,
    private val onLost: () -> Unit,
) : BluetoothGattCallback(), SerialPort {
    private val ready = CompletableFuture<BluetoothGattCharacteristic>()
    private val closed = AtomicBoolean()
    private val main = Handler(Looper.getMainLooper())

    @Volatile private var written = CompletableFuture<Unit>()
    private lateinit var gatt: BluetoothGatt
    private lateinit var target: BluetoothGattCharacteristic
    private var type = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT

    fun connect() {
        try {
            gatt = device.connectGatt(context, false, this, BluetoothDevice.TRANSPORT_LE)
                ?: throw IOException("Bluetooth is off")
            target = ready.wait(CONNECT_TIMEOUT)
            // With an answer from the board if it can, so that a stop is known to have arrived.
            val canAnswer = target.properties and BluetoothGattCharacteristic.PROPERTY_WRITE != 0
            if (!canAnswer) type = BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE
        } catch (error: Exception) {
            if (::gatt.isInitialized) close()
            throw error
        }
    }

    override fun write(data: ByteArray) {
        for (part in data.asList().chunked(WRITE_LENGTH)) {
            written = CompletableFuture()
            if (!send(part.toByteArray())) throw IOException("the phone did not take the text")
            written.wait(WRITE_TIMEOUT)
        }
    }

    private fun send(part: ByteArray): Boolean =
        if (Build.VERSION.SDK_INT >= 33) {
            gatt.writeCharacteristic(target, part, type) == BluetoothStatusCodes.SUCCESS
        } else {
            @Suppress("DEPRECATION")
            gatt.writeCharacteristic(target.apply { value = part; writeType = type })
        }

    override fun close() {
        if (!closed.compareAndSet(false, true)) return
        gatt.disconnect()
        main.postDelayed({ gatt.close() }, 1_000) // closing at once can keep the board connected
    }

    override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
        if (newState == BluetoothProfile.STATE_CONNECTED) {
            gatt.requestConnectionPriority(BluetoothGatt.CONNECTION_PRIORITY_HIGH)
            if (!gatt.discoverServices()) ready.completeExceptionally(IOException("no services"))
        } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
            val lost = IOException("disconnected (status $status)")
            val wasReady = ready.isDone && !ready.isCompletedExceptionally
            ready.completeExceptionally(lost)
            written.completeExceptionally(lost) // first, a write may be waiting
            if (wasReady && !closed.get()) onLost()
        }
    }

    override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
        val found = TextService.entries.firstNotNullOfOrNull { gatt.getService(it.service)?.getCharacteristic(it.write) }
        if (found != null) ready.complete(found)
        else ready.completeExceptionally(BoardException(Texts.BLUETOOTH_FOREIGN))
    }

    override fun onCharacteristicWrite(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, status: Int) {
        if (status == BluetoothGatt.GATT_SUCCESS) written.complete(Unit)
        else written.completeExceptionally(IOException("write failed (status $status)"))
    }

    private fun <T> CompletableFuture<T>.wait(millis: Long): T = try {
        get(millis, TimeUnit.MILLISECONDS)
    } catch (error: ExecutionException) {
        throw error.cause ?: error
    } catch (_: TimeoutException) {
        throw IOException("the board does not answer")
    }

    private companion object {
        const val CONNECT_TIMEOUT = 8_000L
        const val WRITE_TIMEOUT = 800L
        const val WRITE_LENGTH = 20 // every Bluetooth LE device takes this much at once
    }
}

/** Looks for boards that take text. Only while [stop] has not been called. */
@SuppressLint("MissingPermission") // the screen has asked before
class BluetoothSearch(private val context: Context, private val onFound: (BluetoothBoard) -> Unit) {
    private val scanner = context.getSystemService(BluetoothManager::class.java)?.adapter?.bluetoothLeScanner

    private val callback = object : ScanCallback() {
        override fun onScanResult(type: Int, result: ScanResult) {
            val name = result.scanRecord?.deviceName ?: result.device.name
            onFound(BluetoothBoard(result.device.address, name?.trim().orEmpty()))
        }
    }

    /** What stands in the way, or null if it has started. */
    fun start(): String? {
        if (!context.packageManager.hasSystemFeature(PackageManager.FEATURE_BLUETOOTH_LE)) return Texts.NO_BLUETOOTH
        scanner ?: return Texts.BLUETOOTH_OFF
        if (Build.VERSION.SDK_INT < 31) {
            val location = context.getSystemService(LocationManager::class.java)
            if (!LocationManagerCompat.isLocationEnabled(location)) return Texts.LOCATION_OFF
        }
        val filters = TextService.entries.map { ScanFilter.Builder().setServiceUuid(ParcelUuid(it.service)).build() }
        scanner.startScan(filters, FAST, callback)
        return null
    }

    fun stop() {
        runCatching { scanner?.stopScan(callback) } // Bluetooth may have been switched off
    }
}

private val FAST = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
