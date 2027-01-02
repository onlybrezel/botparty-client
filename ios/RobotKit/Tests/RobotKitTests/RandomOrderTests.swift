import Foundation
@testable import RobotKit
import XCTest

/// Commands, stops, pauses and breaks in any order. Each number makes the same order again.
final class RandomOrderTests: XCTestCase {
    private struct Dice: RandomNumberGenerator {
        var state: UInt64

        mutating func next() -> UInt64 {
            state &+= 0x9E37_79B9_7F4A_7C15
            var mixed = state
            mixed = (mixed ^ (mixed >> 30)) &* 0xBF58_476D_1CE4_E5B9
            mixed = (mixed ^ (mixed >> 27)) &* 0x94D0_49BB_1331_11EB
            return mixed ^ (mixed >> 31)
        }
    }

    private final class Radio: LineTransport {
        var maxLength = 20
        var confirms = false
        var room = 0
        var unanswered = 0
        var bytes: [UInt8] = []
        var hasRoom: Bool { confirms ? unanswered == 0 : room > 0 }

        func write(_ piece: Data) {
            bytes += piece
            if confirms { unanswered += 1 } else { room -= 1 }
        }

        /// The phone has sent something and has room again.
        func proceed(_ writer: LineWriter, _ success: Bool) {
            if !confirms {
                room += 1
                writer.proceed()
            } else if unanswered > 0 {
                unanswered -= 1
                writer.confirmed(success)
            }
        }
    }

    private struct Line {
        let text: String
        let start: Int
        let end: Int
    }

    func testNoCommandBeginsAfterAStop() {
        for number in UInt64(1) ... 5_000 {
            if let mistake = play(Dice(state: number)) { return XCTFail("order \(number): \(mistake)") }
        }
    }

    /// Complete commands end with "e", so that the beginning of one can be told apart.
    private func play(_ start: Dice) -> String? {
        var dice = start
        let radio = Radio(), safety = Safety(), writer = LineWriter(radio)
        radio.maxLength = [1, 2, 5, 20, 182].randomElement(using: &dice)!
        radio.confirms = Bool.random(using: &dice)
        var stopsBefore: [Int] = [] // for every command
        var stops: [Int] = [] // how much had left the phone
        var answers: [Int: Int] = [:], stopAnswers = 0

        for _ in 0 ..< Int.random(in: 5 ... 40, using: &dice) {
            switch Int.random(in: 0 ..< 10, using: &dice) {
            case 0 ... 3:
                guard let permit = try? safety.issuePermit() else { continue }
                let number = stopsBefore.count
                stopsBefore.append(stops.count)
                let rest = String(repeating: "x", count: Int.random(in: 0 ... 30, using: &dice))
                writer.send("c\(number) \(rest)e", permit: permit) { _ in answers[number, default: 0] += 1 }
            case 4, 5:
                safety.stop()
                stops.append(radio.bytes.count)
                writer.stop { _ in stopAnswers += 1 }
                if Bool.random(using: &dice) { safety.rearm() }
            case 6: writer.dropCommands(.tooSlow)
            case 7: safety.rearm()
            default: radio.proceed(writer, Bool.random(using: &dice))
            }
        }
        for _ in 0 ..< 1_500 { radio.proceed(writer, true) }

        var lines: [Line] = [], begin = 0
        for (index, byte) in radio.bytes.enumerated() where byte == 0x0A {
            lines.append(Line(text: String(decoding: radio.bytes[begin ..< index], as: UTF8.self), start: begin, end: index))
            begin = index + 1
        }
        for line in lines where line.text != "stop" && !line.text.isEmpty {
            if !line.text.hasPrefix("c") || line.text.dropFirst().contains(where: "cst".contains) { return "mixed \(line.text)" }
            guard line.text.hasSuffix("e"), let number = Int(line.text.dropFirst().prefix { $0.isNumber }) else { continue }
            if stopsBefore[number] < stops.count, line.start >= stops[stopsBefore[number]] { return "\(line.text) after a stop" }
        }
        for stop in stops {
            // Only a line that had begun already may end before it.
            let next = lines.drop { $0.end < stop }.first { $0.text == "stop" || $0.start >= stop && !$0.text.isEmpty }
            if next?.text != "stop" { return "\(next?.text ?? "nothing") instead of a stop" }
        }
        if stopAnswers != stops.count { return "a stop without an answer" }
        if answers.count != stopsBefore.count || answers.values.contains(where: { $0 != 1 }) { return "a command without an answer" }
        return nil
    }
}
