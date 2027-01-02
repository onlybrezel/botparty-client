package live.botparty.robot

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.core.content.edit
import java.security.GeneralSecurityException
import java.security.KeyStore
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import live.botparty.robot.board.BluetoothBoard
import live.botparty.robot.net.Connection
import live.botparty.robot.net.RobotLog

/** Encrypts texts with a key that never leaves the phone's keystore. */
class Vault(private val files: SharedPreferences) {
    private val keystore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    private fun key(): SecretKey {
        (keystore.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val purposes = KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
        val spec = KeyGenParameterSpec.Builder(ALIAS, purposes)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply { init(spec) }.generateKey()
    }

    fun put(name: String, text: String?) {
        if (text == null) return files.edit(commit = true) { remove(name) }
        val cipher = Cipher.getInstance(CIPHER).apply {
            init(Cipher.ENCRYPT_MODE, key())
            updateAAD(name.toByteArray())
        }
        val sealed = cipher.iv + cipher.doFinal(text.toByteArray())
        files.edit(commit = true) { putString(name, Base64.encodeToString(sealed, Base64.NO_WRAP)) }
    }

    /** Null if there is nothing or if the key of the phone has changed. */
    fun get(name: String): String? {
        val stored = files.getString(name, null) ?: return null
        return try {
            val sealed = Base64.decode(stored, Base64.NO_WRAP)
            val cipher = Cipher.getInstance(CIPHER).apply {
                init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, sealed, 0, IV))
                updateAAD(name.toByteArray())
            }
            String(cipher.doFinal(sealed, IV, sealed.size - IV))
        } catch (error: GeneralSecurityException) {
            RobotLog.warn("A stored secret cannot be read any more (${error.javaClass.simpleName})")
            null
        } catch (error: IllegalArgumentException) {
            null
        }
    }

    private companion object {
        const val ALIAS = "botparty"
        const val CIPHER = "AES/GCM/NoPadding"
        const val IV = 12
    }
}

/** What the person has chosen. None of it is secret. */
data class Settings(
    val robotName: String = "",
    val robotId: String = "",
    val frontCamera: Boolean = false,
    val microphone: Boolean = false,
    val rotation: Int = 0,
    val baudRate: Int = 115_200,
    /** The board the person has picked. No other one is ever connected. */
    val bluetooth: BluetoothBoard? = null,
    /** The emergency stop was pressed on the phone and the server does not know it yet. */
    val emergency: Boolean = false,
    /** The robot is on. Still true after a restart if nobody switched it off. */
    val running: Boolean = false,
)

class Store(context: Context) {
    private val files = context.getSharedPreferences("settings", Context.MODE_PRIVATE)
    private val vault by lazy { Vault(context.getSharedPreferences("secrets", Context.MODE_PRIVATE)) }

    fun settings() = Settings(
        robotName = files.getString("robotName", null).orEmpty(),
        robotId = files.getString("robotId", null).orEmpty(),
        frontCamera = files.getBoolean("frontCamera", false),
        microphone = files.getBoolean("microphone", false),
        rotation = files.getInt("rotation", 0),
        baudRate = files.getInt("baudRate", 115_200),
        bluetooth = files.getString("bluetoothAddress", null)
            ?.let { BluetoothBoard(it, files.getString("bluetoothName", null).orEmpty()) },
        emergency = files.getBoolean("emergency", false),
        running = files.getBoolean("running", false),
    )

    fun save(settings: Settings) = files.edit {
        putString("robotName", settings.robotName)
        putString("robotId", settings.robotId)
        putBoolean("frontCamera", settings.frontCamera)
        putBoolean("microphone", settings.microphone)
        putInt("rotation", settings.rotation)
        putInt("baudRate", settings.baudRate)
        putString("bluetoothAddress", settings.bluetooth?.address)
        putString("bluetoothName", settings.bluetooth?.name)
        putBoolean("emergency", settings.emergency)
        putBoolean("running", settings.running)
    }

    fun connection(): Connection? {
        return Connection(vault.get("server") ?: return null, vault.get("code") ?: return null)
    }

    fun saveConnection(connection: Connection?) {
        vault.put("server", connection?.server)
        vault.put("code", connection?.code)
    }

    /** The phone's own key. The server ties the robot to it with the first sign-in. */
    fun deviceKey(): String = vault.get("device") ?: run {
        val bytes = ByteArray(32).also(SecureRandom()::nextBytes)
        bytes.joinToString("") { "%02x".format(it) }.also { vault.put("device", it) }
    }
}
