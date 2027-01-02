package live.botparty.robot

import live.botparty.robot.media.CameraReport
import live.botparty.robot.media.CameraState
import live.botparty.robot.media.Pace
import live.botparty.robot.media.Picture
import live.botparty.robot.media.RestTimer
import live.botparty.robot.media.Heat
import live.botparty.robot.net.StreamPolicy
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MediaTest {
    private var clock = 0L

    @Test
    fun `the picture follows the website`() {
        assertEquals(Picture(1280, 720, 25, 1200), Picture.from(StreamPolicy()))
        assertEquals(Picture(1280, 720, 25, 800), Picture.from(StreamPolicy(bitrateLimit = 800)))
        assertEquals(1200, Picture.from(StreamPolicy(bitrateLimit = 9000)).kbps)
        val chosen = StreamPolicy(bitrateLimit = 800, pictures = mapOf("front" to "SHARP"))
        assertEquals(Picture(1920, 1080, 30, 5000), Picture.from(chosen))
        assertEquals(Picture.DEFAULT, Picture.from(StreamPolicy(pictures = mapOf("front" to "NEW"))))
    }

    @Test
    fun `a hot phone sends smaller pictures`() {
        val sharp = Picture(1920, 1080, 30, 5000)
        assertEquals(sharp, sharp.cooler(0))
        assertEquals(Picture(1280, 720, 25, 5000), sharp.cooler(1))
        assertEquals(Picture(864, 480, 20, 5000), sharp.cooler(2))
        assertEquals(Picture(640, 360, 15, 5000), sharp.cooler(9))
        assertEquals(Picture(640, 360, 20, 500), Picture(640, 360, 20, 500).cooler(1))
    }

    @Test
    fun `the camera rests only when nobody has watched for a while`() {
        val rest = RestTimer { clock }
        rest.start()
        assertFalse(rest.shouldRest(watched = false, efficiencyMode = true))
        clock += 3_600_000
        assertTrue(rest.shouldRest(watched = false, efficiencyMode = true))
        assertFalse(rest.shouldRest(watched = false, efficiencyMode = false))
        assertFalse(rest.shouldRest(watched = true, efficiencyMode = true))
        assertFalse(rest.shouldRest(watched = false, efficiencyMode = true))
    }

    @Test
    fun `heat steps go down quickly and up slowly`() {
        val heat = Heat { clock }
        val hot = Heat.fromThermalStatus(3)
        assertTrue(heat.update(hot))
        val first = heat.steps
        assertTrue(first > 0)
        assertFalse(heat.update(Heat.fromThermalStatus(0)))
        clock += 181_000
        heat.update(Heat.fromThermalStatus(0))
        assertEquals(first - 1, heat.steps)
    }

    @Test
    fun `the report hides secrets and leaves out what is not known`() {
        val json = CameraReport("Phone", CameraState.ERROR, 720, 1280, 25, error = "token: abc").toJson()
        assertEquals("\"token: (hidden)\"", json["error"].toString())
        assertFalse("fps" in json)
        assertEquals("\"front\"", json["id"].toString())
    }

    @Test
    fun `sends as many pictures as wanted`() {
        val pace = Pace()
        fun sent(start: Long, cameraFps: Int, wanted: Int) =
            (0 until cameraFps * 4).count { pace.takes(start + it * 1_000_000_000L / cameraFps, wanted) } / 4
        assertEquals(15, sent(start = 5_000_000_000_000, cameraFps = 30, wanted = 15))
        assertEquals(25, sent(start = 7_000_000_000_000, cameraFps = 30, wanted = 25))
        assertEquals(24, sent(start = 9_000_000_000_000, cameraFps = 24, wanted = 30))
    }
}
