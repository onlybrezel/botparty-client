import Foundation
import XCTest

/// The buttons of the website and what it shows, from the test server on the Mac.
struct Website {
    static let address = "http://127.0.0.1:8088"

    @discardableResult
    func call(_ name: String, _ body: [String: Any] = [:]) -> [String: Any] {
        var request = URLRequest(url: URL(string: "\(Self.address)/test/\(name)")!, timeoutInterval: 30)
        request.httpMethod = "POST"
        request.httpBody = try? JSONSerialization.data(withJSONObject: body, options: .sortedKeys)
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        var answer: [String: Any] = [:]
        let done = DispatchSemaphore(value: 0)
        URLSession.shared.dataTask(with: request) { data, _, error in
            if let data { answer = (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:] }
            if let error { print("The test server does not answer: \(error)") }
            done.signal()
        }.resume()
        done.wait()
        return answer
    }

    /// "ACK", or "NACK" with the reason.
    func press(_ command: String, _ value: Any? = nil) -> String {
        let answer = call("press", ["command": command, "value": value ?? NSNull()])
        return [answer["status"], answer["message"]].compactMap { $0 as? String }.joined(separator: " ")
    }

    var telemetry: [String: Any] { call("state")["telemetry"] as? [String: Any] ?? [:] }
    var camera: [String: Any] { (telemetry["cameras"] as? [[String: Any]])?.first ?? [:] }
    var viewer: [String: Any] { call("state")["viewer"] as? [String: Any] ?? [:] }
    var lines: [String] { call("state")["lines"] as? [String] ?? [] }
    var online: Bool { call("state")["online"] as? Bool ?? false }

    func phone(_ state: [String: Any] = [:]) { call("phone", state) }
}
