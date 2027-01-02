import XCTest

/// A robot that streams and drives.
final class DriveTests: AppTest {
    // MARK: Video

    func testVideoArrivesAndFollowsTheWebsite() {
        connected()
        start()
        website.call("viewer", ["on": true])
        see("1 viewer")
        wait("pictures", 40) { website.viewer["fps"] as? Double ?? 0 > 15 }
        wait("camera is live", 40) { website.camera["state"] as? String == "live" }
        wait("full size", 40) { website.viewer["width"] as? Int == 720 }
        Thread.sleep(forTimeInterval: 4)
        website.call("save", ["name": "portrait"])
        let first = website.viewer
        note("video-standard", first)
        XCTAssertEqual(first["width"] as? Int, 720)
        XCTAssertEqual(first["height"] as? Int, 1280)
        XCTAssertLessThan(first["delay"] as? Double ?? 99, 1.5)
        picture("watched")

        website.call("stream", ["pictures": ["front": "DATA_SAVER"]])
        wait("small picture", 40) { website.viewer["width"] as? Int == 360 && website.viewer["fps"] as? Double ?? 0 > 10 }
        website.call("save", ["name": "data-saver"])
        note("video-data-saver", website.viewer)

        website.call("stream", ["pictures": ["front": "BALANCED"]])
        wait("normal picture", 40) { website.viewer["width"] as? Int == 720 }
        website.phone(["heat": "critical"])
        wait("smaller when hot", 40) { website.viewer["width"] as? Int == 360 }
        website.phone()

        tap("Rear camera")
        see("Front camera")
        Thread.sleep(forTimeInterval: 3)
        website.call("save", ["name": "front-camera"])
        XCTAssertEqual(website.viewer["fps"] as? Double ?? 0, 15, accuracy: 4)

        website.phone(["camera": "busy"])
        see("Another app is using the camera.")
        XCTAssertEqual(website.press("forward"), "NACK stopped")
        picture("camera-busy")
        website.phone()
        gone("Another app is using the camera.")
        wait("drives again") { website.press("forward") == "ACK" }
        note("telemetry", website.telemetry)
    }

    /// Nobody watches for a minute: the camera rests, and comes back with the next viewer.
    func testTheCameraRestsWhileNobodyWatches() {
        connected()
        start()
        see("The camera rests", 90)
        picture("resting")
        wait("paused on the website", 40) { website.camera["paused"] as? Bool == true }
        website.call("viewer", ["on": true])
        gone("The camera rests")
        wait("pictures again", 40) { website.viewer["fps"] as? Double ?? 0 > 10 }
    }

    // MARK: Safety

    func testEverythingThatStopsTheRobot() {
        connected()
        start()
        see("Ready to drive")
        let stopped = ["Robot car: forward", "Robot car: stop"][...]

        // No new command for a second.
        XCTAssertEqual(website.press("forward"), "ACK")
        wait("stop after a second", 5) { website.lines.suffix(2) == stopped }

        // The website presses the emergency stop, then the connection breaks.
        website.call("emergency")
        see("The robot does not move")
        website.call("disconnect")
        wait("back online") { website.online }
        XCTAssertEqual(website.press("forward"), "NACK emergency_stopped")
        website.call("action", ["type": "reset_safety"])
        wait("released") { website.press("forward") == "ACK" }

        website.call("disconnect")
        wait("stop without a server", 5) { website.lines.suffix(2) == stopped }
        wait("back online") { website.online }

        website.phone(["call": true])
        see("The robot waits during the call")
        XCTAssertEqual(website.press("forward"), "NACK stopped")
        website.phone()
        wait("drives after the call") { website.press("forward") == "ACK" }

        website.phone(["board": "away"])
        see("Robot car does not respond")
        picture("board-silent")
        website.phone()
        gone("Robot car does not respond")
        wait("drives again") { website.press("forward") == "ACK" }

        website.phone(["bluetooth": "off"])
        see("Bluetooth is off")
        website.phone()
        wait("drives again") { website.press("left") == "ACK" }
        note("answer-time", website.call("press", ["command": "left", "value": NSNull()]))

        // Another app comes to the front.
        XCUIDevice.shared.press(.home)
        wait("offline") { !website.online }
        XCTAssertEqual(website.lines.last, "Robot car: stop")
        Thread.sleep(forTimeInterval: 3)
        app.activate()
        see("The robot was off for a moment")
        see("Online")
        picture("came-back")
        wait("drives again") { website.press("forward") == "ACK" }

        // The app is closed for good.
        app.terminate()
        app.launchEnvironment["SIMULATION_RESET"] = nil
        app.launchEnvironment["SIMULATION_LINK"] = nil
        app.launch()
        see("The app was closed.")
        picture("closed")
    }
}
