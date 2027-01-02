import Foundation
@testable import RobotKit
import XCTest

final class ProtocolTests: XCTestCase {
    func testReadsAndWritesJSON() {
        let text = #"{"b":1,"a":[true,null,-2.50e+3,"\u00e4\n\"\ud83e\udd16"],"c":{}}"#
        XCTAssertEqual(JSON(parsing: " " + text + "\n")?.serialized, text)
        XCTAssertEqual(JSON(parsing: #"{"a":1,"a":2}"#)?["a"], .number(2))
        XCTAssertNil(JSON(parsing: #"{"a":null}"#)?["a"])
        XCTAssertEqual(JSON(parsing: #""\ud83e!""#)?.text, "\u{FFFD}!")
        XCTAssertEqual(JSON.number(0.5).serialized + JSON.number(25.0).serialized, "0.525")
    }

    func testRefusesWhatIsNotJSON() {
        let broken = [
            "", "{", "[1,]", #"{"a" 1}"#, "01", "1.", "-", "+1", ".5", "1e", "nul", "[1]2", #"{"v":NaN}"#, "[Infinity]",
            "[-Infinity]", "1e999", "\"a\nb\"", #""\x""#, #""\u12g4""#, #""\u+123""#, "\"open", "{1:2}",
            String(repeating: "[", count: 50_000),
        ]
        for text in broken { XCTAssertNil(JSON(parsing: text), text.prefix(20).description) }
    }

    func testMessages() {
        let message = Message(reading: #"{"event":"control:command","data":{"command":"speed","commandId":"7","value":{"level":3},"new":[1]}}"#)
        XCTAssertEqual(message.event, "control:command")
        XCTAssertEqual(ControlCommand(message.data), ControlCommand("speed", id: "7", value: ["level": .number(3)]))
        XCTAssertNil(ControlCommand(["command": "forward", "value": .null])?.value)
        XCTAssertNil(ControlCommand(["command": ""]))
        XCTAssertNil(ControlCommand(["command": .string(String(repeating: "x", count: 65))]))
        for text in ["nonsense", "[]", #"{"event":5,"data":[]}"#, String(repeating: " ", count: maxMessageBytes) + "{}"] {
            XCTAssertEqual(Message(reading: text).event, "")
            XCTAssertEqual(Message(reading: text).data, [:])
        }
    }

    func testStreamPolicyAndPictures() {
        XCTAssertEqual(StreamPolicy([:]), StreamPolicy())
        let limited = StreamPolicy(["targetBitrateKbps": .number(800), "pictures": .null, "efficiencyMode": false])
        XCTAssertEqual(limited, StreamPolicy(bitrateLimit: 800, efficiencyMode: false))
        XCTAssertEqual(Picture(limited), Picture(1280, 720, 25, 800))
        XCTAssertEqual(Picture(StreamPolicy(bitrateLimit: 9_000)), .standard)
        XCTAssertNil(StreamPolicy(["targetBitrateKbps": .number(1e300)]).bitrateLimit)
        let sharp = StreamPolicy(["targetBitrateKbps": .number(800), "pictures": ["front": "SHARP", "rear": "SMOOTH"]])
        XCTAssertEqual(Picture(sharp), Picture(1920, 1080, 30, 5000))
        XCTAssertEqual(Picture(StreamPolicy(pictures: ["front": "NEW"])), .standard)
    }

    func testAHotPhoneSendsSmallerPictures() {
        let sharp = Picture(1920, 1080, 30, 5000)
        XCTAssertEqual(sharp.cooler(0), sharp)
        XCTAssertEqual(sharp.cooler(1), Picture(1280, 720, 25, 5000))
        XCTAssertEqual(sharp.cooler(3), Picture(640, 360, 15, 5000))
        XCTAssertEqual(Picture(864, 480, 30, 2500).cooler(9), Picture(640, 360, 15, 2500))
    }

    func testHeat() {
        var heat = Heat()
        XCTAssertFalse(heat.update(.fine, now: 0))
        XCTAssertTrue(heat.update(.hot, now: 10))
        XCTAssertFalse(heat.update(.hot, now: 69))
        XCTAssertTrue(heat.update(.hot, now: 70))
        XCTAssertEqual(heat.steps, 2)
        XCTAssertTrue(heat.update(.critical, now: 71))
        XCTAssertEqual(heat.steps, 3)
        XCTAssertFalse(heat.update(.hot, now: 300))
        XCTAssertFalse(heat.update(.fine, now: 400)) // three minutes after it was hot last
        XCTAssertTrue(heat.update(.fine, now: 480))
        XCTAssertFalse(heat.update(.fine, now: 600))
        XCTAssertTrue(heat.update(.fine, now: 660))
        XCTAssertEqual(heat.steps, 1)
    }

    func testRestsAMinuteAfterTheLastViewer() {
        var rest = RestTimer(now: 0)
        XCTAssertFalse(rest.shouldRest(watched: false, efficiencyMode: true, now: 59))
        XCTAssertTrue(rest.shouldRest(watched: false, efficiencyMode: true, now: 60))
        XCTAssertFalse(rest.shouldRest(watched: true, efficiencyMode: true, now: 61))
        XCTAssertFalse(rest.shouldRest(watched: false, efficiencyMode: true, now: 120))
        XCTAssertFalse(rest.shouldRest(watched: false, efficiencyMode: false, now: 200))
        XCTAssertEqual(countViewers(["user-1:a", "robot-1", "robot-1-cam", "guest-2"]), 2)
    }

    func testDelivery() {
        var delivery = Delivery(now: 0)
        XCTAssertEqual(delivery.update(packets: 0, framesSent: 0, now: 12), .waiting)
        XCTAssertEqual(delivery.update(packets: 0, framesSent: 0, now: 13), .blocked)
        XCTAssertEqual(delivery.update(packets: 9, framesSent: 3, now: 14), .live)
        XCTAssertEqual(delivery.newFrames, 3)
        XCTAssertEqual(delivery.update(packets: 90, framesSent: 128, now: 19), .live)
        XCTAssertEqual(delivery.fps, 25)
        XCTAssertEqual(delivery.update(packets: 90, framesSent: 128, now: 27), .live)
        XCTAssertEqual(delivery.update(packets: 90, framesSent: 128, now: 27.5), .stuck)
        delivery.excuse(now: 28)
        XCTAssertEqual(delivery.update(packets: 90, framesSent: 128, now: 30), .live)
    }

    func testClaimAnswer() throws {
        let middle = Data(#"{"name":"Rover ä","sub":"robot-1"}"#.utf8).base64EncodedString()
            .replacingOccurrences(of: "=", with: "").replacingOccurrences(of: "+", with: "-")
        let answer: JSON = [
            "robotId": "r", "token": .string("a.\(middle).c"), "livekitUrl": " wss://live.example/rtc/ ",
            "robotAuthToken": "secret-login", "stream": .null,
        ]
        let claim = try XCTUnwrap(Claim(answer, allowInsecure: false))
        XCTAssertEqual(claim.robotName, "Rover ä")
        XCTAssertEqual(claim.videoURL, "wss://live.example")
        var dumped = "\(claim)"
        dump(claim, to: &dumped)
        XCTAssertFalse(dumped.contains("secret-login"))
        XCTAssertNil(Claim(["robotId": "r"], allowInsecure: false))
        XCTAssertNil(cleanVideoURL("ws://live.example", allowInsecure: false))
        XCTAssertEqual(cleanVideoURL("ws://10.0.2.2:7880", allowInsecure: true), "ws://10.0.2.2:7880")
        XCTAssertNil(cleanVideoURL("https://live.example", allowInsecure: true))
    }

    func testConnectLinks() {
        let link = "botparty-robot://connect?server=https%3A%2F%2Fbotparty.live&code=0123abcd%2B-_"
        XCTAssertEqual(Connection(link: link + "\n"), Connection(server: defaultServer, code: "0123abcd+-_"))
        let wrong = [
            "https://botparty.live", "botparty-robot://other?server=https://botparty.live&code=0123abcd",
            "botparty-robot://connect?server=http%3A%2F%2Fbotparty.live&code=0123abcd",
            "botparty-robot://connect?server=https%3A%2F%2Fbotparty.live", "botparty-robot://connect?code=0123abcd",
            "botparty-robot://connect?server=https%3A%2F%2Fbotparty.live%2Fpath&code=0123abcd", "", "hello",
        ]
        for text in wrong { XCTAssertNil(Connection(link: text), text) }
        let secret = Connection(server: defaultServer, code: "0123abcd")
        var dumped = "\(secret)"
        dump(secret, to: &dumped)
        XCTAssertFalse(dumped.contains("0123abcd"))
    }

    func testCodesAndServers() {
        XCTAssertEqual(cleanCode(" 0123 abcd\n"), "0123abcd")
        XCTAssertNil(cleanCode("short"))
        XCTAssertNil(cleanCode("0123äbcd"))
        XCTAssertNil(cleanCode(String(repeating: "x", count: 513)))
        XCTAssertEqual(cleanServer(" Robots.Example.com/ "), "https://robots.example.com")
        XCTAssertEqual(cleanServer("https://robots.example.com:8443"), "https://robots.example.com:8443")
        XCTAssertEqual(cleanServer("http://localhost:3001", allowInsecure: true), "http://localhost:3001")
        for text in ["", "http://robots.example.com", "https://a@b.c", "https://b.c/x", "https://b.c?x", "ftp://b.c", "a b"] {
            XCTAssertNil(cleanServer(text), text)
        }
        XCTAssertEqual(webSocketURL("https://botparty.live"), "wss://botparty.live/ws")
        XCTAssertEqual(webSocketURL("http://127.0.0.1:4000"), "ws://127.0.0.1:4000/ws")
    }

    func testRedaction() {
        let key = String(repeating: "a1", count: 32)
        XCTAssertEqual(redact("claim_token: abc def"), "claim_token: (hidden)")
        XCTAssertEqual(redact("key \(key)!"), "key (hidden)!")
        XCTAssertEqual(redact("Bearer abc.def, next"), "Bearer (hidden), next")
        XCTAssertEqual(redact("open eyJhbGci.eyJzdWIi.c2ln now"), "open (hidden) now")
        XCTAssertEqual(redact("https://me:pw@host/x"), "https://(hidden)@host/x")
        XCTAssertEqual(redact("botparty-robot://connect?code=short-one&server=x"), "botparty-robot://connect?code=(hidden)&server=x")
        XCTAssertEqual(redact("The robot is online"), "The robot is online")
    }

    /// The file is written by hardware/serial.py of the Python client.
    func testBoardLinesAreTheOnesOfThePythonClient() throws {
        let file = try XCTUnwrap(Bundle.module.url(forResource: "board-lines", withExtension: "json"))
        let cases = try XCTUnwrap(JSON(parsing: String(contentsOf: file, encoding: .utf8))).items
        XCTAssertGreaterThan(cases.count, 20)
        for item in cases {
            let value = item["value"]?.text.flatMap(JSON.init(parsing:))
            XCTAssertEqual(boardLine(item["command"]?.text ?? "", value), item["line"]?.text)
        }
        XCTAssertEqual(boardLine("forward", .null), "forward")
        XCTAssertEqual(boardLine("speed", JSON(parsing: "-0.0")), "speed 0")
        XCTAssertEqual(boardLine("a\u{1F}b", "c\u{1C}\nd"), "a b c d")
    }

    func testCommandNames() {
        XCTAssertEqual(canonicalCommand(" Turn - Left "), "turn_left")
        XCTAssertEqual(["F", "back", "R", "s"].map(canonicalCommand), ["forward", "backward", "right", "stop"])
        for name in ["forward", "B", "turn_left", "arm-up", "Spin fast", "go", "-forward", "left -"] { XCTAssertTrue(isMovement(name), name) }
        for name in ["horn", "lights", "speed", "stop", "leftover", "upload"] { XCTAssertFalse(isMovement(name), name) }
        for name in ["say", "tts:mute", "mute_tts", "tts.volume", "say:hello"] { XCTAssertTrue(isSpeech(name), name) }
        XCTAssertFalse(isSpeech("sayonara"))
    }

    func testLogIsSentInBatchesUntilItArrives() {
        let log = RobotLog.shared
        log.enable(seconds: -1)
        XCTAssertEqual(log.nextBatch(), [])
        RobotLog.info("token: secret")
        log.enable(seconds: 5)
        var batch = log.nextBatch()
        while !batch.isEmpty, !batch.contains(where: { $0.hasSuffix("[INFO] token: (hidden)") }) { // other tests log too
            log.delivered()
            batch = log.nextBatch()
        }
        XCTAssertFalse(batch.isEmpty)
        XCTAssertEqual(log.nextBatch(), batch)
        log.delivered()
        XCTAssertNotEqual(log.nextBatch(), batch)
        log.enable(seconds: -1)
    }
}
