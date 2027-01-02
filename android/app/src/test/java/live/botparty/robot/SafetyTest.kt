package live.botparty.robot

import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread
import live.botparty.robot.control.RobotStopped
import live.botparty.robot.control.Safety
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class SafetyTest {
    private val safety = Safety()

    @Test
    fun `a stop ends running commands and rearming allows new ones`() {
        val permit = safety.issuePermit()
        safety.stop()
        assertThrows(RobotStopped::class.java) { permit.ensureActive() }
        assertThrows(RobotStopped::class.java) { safety.issuePermit() }
        safety.rearm()
        safety.issuePermit().ensureActive()
        assertThrows(RobotStopped::class.java) { permit.ensureActive() }
    }

    @Test
    fun `only a release ends an emergency stop`() {
        safety.stop(emergency = true)
        safety.stop()
        safety.rearm()
        assertThrows(RobotStopped::class.java) { safety.issuePermit() }
        assertTrue(safety.release(safety.emergencies))
        safety.issuePermit()
    }

    @Test
    fun `a release does not end a stop that was pressed after it`() {
        safety.stop(emergency = true)
        val seen = safety.emergencies
        safety.stop(emergency = true)
        assertFalse(safety.release(seen))
        assertTrue(safety.emergency)
    }

    @Test
    fun `an emergency stop wins against threads that rearm`() {
        repeat(200) {
            val safety = Safety()
            val running = AtomicBoolean(true)
            val others = List(3) {
                thread {
                    while (running.get()) {
                        safety.stop()
                        safety.rearm()
                    }
                }
            }
            val permit = runCatching { safety.issuePermit() }.getOrNull()
            safety.stop(emergency = true)
            assertFalse(permit?.active ?: false)
            running.set(false)
            others.forEach(Thread::join)
            assertThrows(RobotStopped::class.java) { safety.issuePermit() }
        }
    }
}
