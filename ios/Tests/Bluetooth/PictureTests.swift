import CoreVideo
@testable import RobotKit
@testable import RobotSimulation
import XCTest

final class PictureTests: XCTestCase {
    /// Waits for one picture that passes the test.
    private func picture(from source: TestPicture, _ wanted: @escaping (Shot) -> Bool = { _ in true }) -> Shot? {
        let arrived = expectation(description: "picture")
        arrived.assertForOverFulfill = false
        let result = Shared<Shot?>(nil)
        source.onShot = { shot in
            guard result.value == nil, wanted(shot) else { return }
            result.value = shot
            arrived.fulfill()
        }
        source.start(front: false, picture: .standard)
        wait(for: [arrived], timeout: 20)
        source.stop()
        return result.value
    }

    func testAllPictureSizesComeOutAsTheWebsiteWantsThem() throws {
        let shot = try XCTUnwrap(picture(from: TestPicture()))
        let scaler = Scaler()
        for (width, height) in [(1280, 720), (864, 480), (640, 360)] {
            let result = try XCTUnwrap(scaler.scale(shot.pixels, to: (width, height)))
            XCTAssertEqual(CVPixelBufferGetWidth(result), width)
            XCTAssertEqual(CVPixelBufferGetHeight(result), height)
            XCTAssertEqual(CVPixelBufferGetPixelFormatType(result), kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)
        }
    }

    /// The code runs through the same pictures and the same detection as with the camera.
    func testReadsTheCodeFromThePicture() throws {
        let link = "botparty-robot://connect?server=https%3A%2F%2Fbotparty.live&code=0123abcd-simulated-code"
        let source = TestPicture()
        source.simulate(problem: nil, frozen: false, code: link)
        let camera = PhoneCamera(source: source)
        let found = expectation(description: "code")
        found.assertForOverFulfill = false
        camera.scan { text in
            XCTAssertEqual(Connection(link: text), Connection(server: defaultServer, code: "0123abcd-simulated-code"))
            found.fulfill()
        }
        wait(for: [found], timeout: 20)
        camera.scan(nil)
    }

    /// A camera without pictures.
    private final class Source: PictureSource {
        var onShot: ((Shot) -> Void)?
        var onProblem: ((String?) -> Void)?
        var answer: String?
        let log = Shared<[String]>([])
        func start(front: Bool, picture: Picture) {
            log.change { $0.append("\(front) \(picture.width)") }
            onProblem?(answer)
        }
        func stop() { log.change { $0.append("stop") } }
    }

    func testACameraWithoutPicturesIsStartedAgain() {
        for (answer, shown) in [(nil, Texts.cameraFrozen), (Texts.cameraFailed, Texts.cameraFailed)] {
            let source = Source()
            source.answer = answer
            let camera = PhoneCamera(source: source, patience: 0.3)
            let problems = Shared<[String?]>([])
            camera.onProblem = { problem in problems.change { $0.append(problem) } }
            camera.use(.preview, true)
            for _ in 0 ..< 500 where source.log.value.count < 5 { Thread.sleep(forTimeInterval: 0.01) }
            XCTAssertEqual(source.log.value.prefix(5), ["false 1280", "stop", "false 1280", "stop", "false 1280"])
            XCTAssertEqual(problems.value, [shown]) // it does not flicker
            camera.use(.preview, false)
        }
    }

    func testTheCameraRunsOnlyWhileSomebodyNeedsIt() {
        let source = Source()
        let camera = PhoneCamera(source: source)
        camera.use(.preview, true)
        camera.use(.preview, true) // the phone is turned
        camera.use(.preview, false)
        camera.startVideo(Picture(1920, 1080, 30, 5000)) { _ in }
        camera.settings(front: true, turn: 90)
        camera.use(.preview, false)
        camera.stopVideo()
        for _ in 0 ..< 200 where source.log.value.last != "stop" { Thread.sleep(forTimeInterval: 0.01) }
        XCTAssertEqual(source.log.value, ["false 1280", "false 1920", "true 1920", "stop"])
        XCTAssertFalse(camera.upright)
    }
}
