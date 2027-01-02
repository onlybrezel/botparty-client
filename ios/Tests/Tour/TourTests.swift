import XCTest

final class TourTests: AppTest {
    /// One walk through the whole app, with a picture of every screen. Runs on several phones and looks.
    func testTour() {
        app.launch()
        see("Make this phone your robot")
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
