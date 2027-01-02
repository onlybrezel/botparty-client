import XCTest

/// The app in the simulator and what its tests need.
class AppTest: XCTestCase {
    let app = XCUIApplication()
    let website = Website()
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

    func picture(_ name: String, _ screen: @autoclosure () -> XCUIScreenshot? = nil) {
        count += 1
        Thread.sleep(forTimeInterval: 1) // until the camera picture is there
        let attachment = XCTAttachment(screenshot: screen() ?? app.screenshot())
        attachment.name = String(format: "%02d-%@", count, name)
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    func note(_ name: String, _ value: Any) {
        let attachment = XCTAttachment(string: "\(value)")
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
        print("NOTE \(name): \(value)")
    }

    func wait(
        _ what: String, _ seconds: Double = 20, line: UInt = #line, _ condition: () -> Bool
    ) {
        let end = Date().addingTimeInterval(seconds)
        while !condition() {
            if Date() > end { return XCTFail("timeout: \(what)", line: line) }
            Thread.sleep(forTimeInterval: 0.1)
        }
    }

    /// As a text, or on a button.
    private func shows(_ label: String) -> Bool {
        let fits = NSPredicate(format: "label CONTAINS %@", label)
        return app.staticTexts.matching(fits).firstMatch.exists || app.buttons.matching(fits).firstMatch.exists
    }

    func see(_ label: String, _ seconds: Double = 20, line: UInt = #line) {
        wait("missing: \(label)", seconds, line: line) { shows(label) }
    }

    func gone(_ label: String, _ seconds: Double = 20, line: UInt = #line) {
        wait("still there: \(label)", seconds, line: line) { !shows(label) }
    }

    /// Scrolls until the button can be reached, as a person would.
    func tap(_ label: String, line: UInt = #line) {
        let button = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", label)).firstMatch
        guard button.waitForExistence(timeout: 20) else { return XCTFail("no button: \(label)", line: line) }
        // Something below the bar at the bottom counts as hittable, but the bar would get the tap.
        let bar = app.buttons["Switch off"].firstMatch
        func covered() -> Bool {
            !button.isHittable || label != "Emergency stop" && label != "Switch off" && bar.exists
                && button.frame.midY > bar.frame.minY - 8
        }
        for _ in 0 ..< 6 where covered() {
            (app.scrollViews.allElementsBoundByIndex.last ?? app).swipeUp(velocity: .slow)
        }
        button.tap()
    }

    func type(_ text: String, into label: String) {
        let field = app.textFields[label]
        XCTAssertTrue(field.waitForExistence(timeout: 20), label)
        field.tap()
        field.typeText(text)
    }

    /// Instead of what is in the field. A tap may put the cursor into the middle of the text.
    func replace(with text: String, in label: String) {
        let field = app.textFields[label]
        for _ in 0 ..< 5 where !field.isHittable { app.swipeDown(velocity: .slow) }
        for _ in 0 ..< 4 where field.value as? String != "" {
            field.coordinate(withNormalizedOffset: CGVector(dx: 0.97, dy: 0.5)).tap()
            field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 30))
        }
        field.typeText(text)
    }

    /// Without the setup screens, for the tests that are about something else.
    func connected(board: Bool = true) {
        app.launchEnvironment["SIMULATION_LINK"] =
            "botparty-robot://connect?server=\(Website.address.addingPercentEncoding(withAllowedCharacters: .alphanumerics)!)"
            + "&code=0123abcd-simulated-code"
        if board { app.launchEnvironment["SIMULATION_BOARD"] = "Robot car" }
        app.launch()
        see("Connect this phone to a robot?")
        app.alerts.buttons["Connect"].tap()
        see("Rover")
    }

    func start() {
        tap("Start")
        see("Online")
        wait("server has the robot") { website.online }
    }
}
