import XCTest

/// One walk through the whole app, with a picture of every screen. Runs on several phones and looks.
final class TourTests: XCTestCase {
    private let app = XCUIApplication()
    private let website = Website()
    private var count = 0

    override func setUp() {
        continueAfterFailure = true
        website.call("reset")
        app.launchEnvironment = ["SIMULATION_SERVER": Website.address, "SIMULATION_RESET": "1"]
        XCUIDevice.shared.orientation = .portrait
    }

    override func tearDown() {
        XCUIDevice.shared.orientation = .portrait
        app.terminate()
        website.call("reset")
    }

    // MARK: Tools

    private func picture(_ name: String) {
        count += 1
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = String(format: "%02d-%@", count, name)
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    private func note(_ name: String, _ value: Any) {
        let attachment = XCTAttachment(string: "\(value)")
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
        print("NOTE \(name): \(value)")
    }

    private func wait(
        _ what: String, _ seconds: Double = 20, line: UInt = #line, _ condition: () -> Bool
    ) {
        let end = Date().addingTimeInterval(seconds)
        while !condition() {
            if Date() > end { return XCTFail("timeout: \(what)", line: line) }
            Thread.sleep(forTimeInterval: 0.1)
        }
    }

    private func text(_ text: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", text)).firstMatch
    }

    private func see(_ label: String, _ seconds: Double = 20, line: UInt = #line) {
        XCTAssertTrue(text(label).waitForExistence(timeout: seconds), "missing: \(label)", line: line)
    }

    private func gone(_ label: String, _ seconds: Double = 20, line: UInt = #line) {
        wait("still there: \(label)", seconds, line: line) { !text(label).exists }
    }

    /// Scrolls until the button can be reached, as a person would.
    private func tap(_ label: String, line: UInt = #line) {
        let button = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", label)).firstMatch
        guard button.waitForExistence(timeout: 20) else { return XCTFail("no button: \(label)", line: line) }
        for _ in 0 ..< 6 where !button.isHittable {
            (app.scrollViews.allElementsBoundByIndex.last ?? app).swipeUp(velocity: .slow)
        }
        button.tap()
    }

    private func type(_ text: String, into label: String) {
        let field = app.textFields[label]
        XCTAssertTrue(field.waitForExistence(timeout: 20), label)
        field.tap()
        field.typeText(text)
    }

    /// Without the setup screens, for the tests that are about something else.
    private func connected(board: Bool = true) {
        app.launchEnvironment["SIMULATION_LINK"] =
            "botparty-robot://connect?server=\(Website.address.addingPercentEncoding(withAllowedCharacters: .alphanumerics)!)"
            + "&code=0123abcd-simulated-code"
        if board { app.launchEnvironment["SIMULATION_BOARD"] = "Robot car" }
        app.launch()
        see("Connect this phone to a robot?")
        app.alerts.buttons["Connect"].tap()
        see("Rover")
    }

    private func start() {
        tap("Start")
        see("Online")
        wait("server has the robot") { website.online }
    }

    // MARK: The tour

    func testTour() {
        app.launch()
        see("This phone becomes your robot")
        picture("setup")
        tap("Use another server")
        type("http://127.0.0.1:8088", into: "Server")
        type("0000-wrong-code", into: "Connection code")
        picture("setup-keyboard")
        app.keyboards.buttons["done"].firstMatch.tap()
        see("This code does not work")
        picture("setup-wrong-code")

        let field = app.textFields["Connection code"]
        for _ in 0 ..< 5 where !field.isHittable { app.swipeDown(velocity: .slow) }
        field.tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 20) + "0123abcd-simulated-code\n")
        see("Rover")
        see("No board")
        picture("main-off")

        tap("No board")
        see("For an ESP32")
        picture("board")
        tap("Find board")
        see("Robot car")
        see("HM-10 car")
        picture("board-search")
        tap("HM-10 car")
        see("Connects when you press Start")
        picture("board-picked")
        app.navigationBars.buttons.firstMatch.tap()

        start()
        see("Ready to drive")
        picture("main-online")
        XCTAssertEqual(website.press("forward"), "ACK")
        XCTAssertEqual(website.press("arm", ["x": 10, "y": -20]), "ACK")
        XCTAssertEqual(website.press("light", ["color": "green", "level": 1]), "ACK")
        XCTAssertEqual(website.press("stop"), "ACK")
        wait("lines on the board") { website.lines.last == "HM-10 car: stop" }
        XCTAssertEqual(
            Array(website.lines.suffix(4)),
            ["forward", "arm 10 -20", #"light {"color":"green","level":1}"#, "stop"].map { "HM-10 car: \($0)" }
        )

        tap("Settings")
        see("Turn the picture")
        picture("settings")
        tap("Open source licences")
        see("LiveKit")
        picture("licences")
        app.navigationBars.buttons.firstMatch.tap()
        app.navigationBars.buttons.firstMatch.tap()

        tap("Emergency stop")
        see("The robot does not move")
        picture("emergency-stop")
        XCTAssertEqual(website.press("forward"), "NACK emergency_stopped")
        website.call("action", ["type": "reset_safety"])
        gone("The robot does not move")
        XCTAssertEqual(website.press("forward"), "ACK")

        XCUIDevice.shared.orientation = .landscapeLeft
        Thread.sleep(forTimeInterval: 2)
        picture("landscape")
        XCUIDevice.shared.orientation = .portrait

        tap("Dark screen")
        see("Tap the screen to go back")
        picture("dark-screen")
        XCTAssertTrue(app.buttons["Emergency stop"].firstMatch.isHittable)
        tap("Tap the screen to go back")
        gone("Tap the screen to go back")

        website.phone(["heat": "hot", "call": true])
        see("The phone is hot")
        see("The robot waits during the call")
        picture("hot-and-call")
        website.phone()
        gone("The robot waits during the call")

        tap("Switch off")
        see("Off")
        wait("offline") { !website.online }
        XCTAssertEqual(website.lines.last, "HM-10 car: stop")
    }

    // MARK: Video

    func testVideoArrivesAndFollowsTheWebsite() {
        connected()
        start()
        website.call("viewer", ["on": true])
        see("1 viewer")
        wait("pictures", 40) { website.viewer["fps"] as? Double ?? 0 > 15 }
        wait("camera is live") { website.camera["state"] as? String == "live" }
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

        // No new command for a second.
        XCTAssertEqual(website.press("forward"), "ACK")
        wait("stop after a second", 5) { website.lines.last == "Robot car: stop" }

        // The website presses the emergency stop, then the connection breaks.
        website.call("emergency")
        see("The robot does not move")
        website.call("disconnect")
        wait("back online") { website.online }
        XCTAssertEqual(website.press("forward"), "NACK emergency_stopped")
        website.call("action", ["type": "reset_safety"])
        wait("released") { website.press("forward") == "ACK" }

        website.call("disconnect")
        wait("stop without a server", 5) { website.lines.last == "Robot car: stop" }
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

    func testAWithdrawnCode() {
        connected(board: false)
        start()
        website.call("withdraw")
        see("The connection code is no longer valid", 30)
        picture("code-invalid")
    }

    // MARK: Setup

    func testScansTheCode() {
        app.launch()
        website.phone(["code": "https://example.com"])
        tap("Scan QR code")
        see("This is not a code for a robot")
        picture("scan-other")
        website.phone(["code": "botparty-robot://connect?server=http%3A%2F%2F127.0.0.1%3A8088&code=0123abcd-simulated-code"])
        see("This code is for another server")
        picture("other-server")
        app.alerts.buttons["Connect"].tap()
        see("Rover")
    }

    func testWithoutPermissionForTheCamera() {
        app.launchEnvironment["SIMULATION_CAMERA"] = "denied"
        connected(board: false)
        see("The robot sees through the camera")
        picture("no-camera")
        tap("Start")
        see("The phone does not allow the camera")
        picture("camera-denied")
    }
}
