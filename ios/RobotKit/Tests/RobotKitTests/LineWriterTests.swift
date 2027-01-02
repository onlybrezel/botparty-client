import Foundation
@testable import RobotKit
import XCTest

final class LineWriterTests: XCTestCase {
    private final class FakeTransport: LineTransport {
        var maxLength = 20
        var hasRoom = true
        var confirms = false
        var pieces: [String] = []
        /// Room for so many writes, then the phone is busy.
        var room: Int?

        func write(_ piece: Data) {
            XCTAssertLessThanOrEqual(piece.count, max(1, maxLength))
            pieces.append(String(decoding: piece, as: UTF8.self))
            if let left = room {
                room = left - 1
                hasRoom = left > 1
            }
        }
    }

    private let transport = FakeTransport()
    private lazy var writer = LineWriter(transport)
    private let safety = Safety()
    private var results: [String] = []

    private func note(_ name: String) -> (LineWriter.Result) -> Void {
        { result in
            switch result {
            case .success: self.results.append("\(name) ok")
            case let .failure(error): self.results.append("\(name) \(error)")
            }
        }
    }

    private func send(_ line: String) throws { try writer.send(line, permit: safety.issuePermit(), done: note(line)) }

    private func stop() {
        safety.stop()
        writer.stop(done: note("stop"))
        safety.rearm()
    }

    func testLinesAreCutIntoPieces() throws {
        transport.maxLength = 8
        try send("forward")
        try send("arm 100 -200")
        XCTAssertEqual(transport.pieces, ["forward\n", "arm 100 ", "-200\n"])
        XCTAssertEqual(results, ["forward ok", "arm 100 -200 ok"])
    }

    func testAStopOvertakesEverythingThatWaits() throws {
        transport.hasRoom = false
        try send("horn")
        try send("forward")
        stop()
        XCTAssertEqual(results, ["horn stopped", "forward stopped"])
        XCTAssertEqual(transport.pieces, [])
        try send("left")
        transport.hasRoom = true
        writer.proceed()
        XCTAssertEqual(transport.pieces, ["stop\n", "left\n"])
    }

    func testAStopEndsAHalfSentLine() throws {
        transport.maxLength = 8
        transport.room = 1
        try send("arm 100 -200")
        stop()
        transport.room = nil
        transport.hasRoom = true
        writer.proceed()
        // The board must not read "arm 100 stop".
        XCTAssertEqual(transport.pieces, ["arm 100 ", "\nstop\n"])
        XCTAssertEqual(results, ["arm 100 -200 stopped", "stop ok"])
    }

    func testAStopFitsIntoTheSmallestPieces() throws {
        transport.maxLength = 3
        writer.begin(done: note("stop"))
        XCTAssertEqual(transport.pieces, ["\nst", "op\n"])
        transport.maxLength = 0
        try send("go")
        XCTAssertEqual(transport.pieces.joined(), "\nstop\ngo\n")
    }

    func testAHalfSentStopIsFinishedOnce() {
        transport.maxLength = 3
        transport.room = 1
        stop()
        stop()
        stop()
        transport.room = nil
        transport.hasRoom = true
        writer.proceed()
        XCTAssertEqual(transport.pieces.joined(), "stop\n")
        XCTAssertEqual(results, ["stop ok", "stop ok", "stop ok"])
    }

    func testNothingWithAnOldPermitLeavesThePhone() throws {
        transport.hasRoom = false
        try send("forward")
        safety.stop() // the red button, before the writer knows about it
        transport.hasRoom = true
        writer.proceed()
        XCTAssertEqual(transport.pieces, [])
        XCTAssertEqual(results, ["forward stopped"])
    }

    func testConfirmedWrites() throws {
        transport.confirms = true
        transport.maxLength = 8
        try send("arm 100 -200")
        stop()
        XCTAssertEqual(transport.pieces, ["arm 100 ", "-200\n", "stop\n"])
        XCTAssertEqual(results, [])
        writer.confirmed(true)
        writer.confirmed(true)
        XCTAssertEqual(results, ["arm 100 -200 ok"])
        writer.confirmed(false)
        XCTAssertEqual(results.last, "stop notConnected")
        writer.confirmed(true) // one too many
        XCTAssertEqual(results.count, 2)
    }

    func testEverybodyIsToldWhenTheConnectionBreaks() throws {
        transport.confirms = true
        try send("forward")
        transport.hasRoom = false
        try send("horn")
        writer.stop(done: note("stop"))
        writer.close()
        XCTAssertEqual(Set(results), ["forward notConnected", "horn stopped", "stop notConnected"])
        XCTAssertEqual(results.count, 3)
    }

    func testGivesUpOnALineThatDoesNotLeave() throws {
        transport.maxLength = 4
        transport.room = 1
        try send("lights on")
        writer.dropCommands(.tooSlow)
        transport.room = nil
        transport.hasRoom = true
        try send("horn")
        XCTAssertEqual(transport.pieces, ["ligh", "\nhor", "n\n"])
        XCTAssertEqual(results, ["lights on tooSlow", "horn ok"])
    }
}
