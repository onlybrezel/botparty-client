import Foundation

public enum ClaimResult: Sendable {
    case success(Claim)
    /// A new try does not help. The text comes from the server if a moderator took the robot offline.
    case rejected(String?)
    case unreachable(String)
}

/// Sign in with the connection code. Ties the robot to this phone the first time.
public func claim(
    _ connection: Connection, deviceKey: String, network: Network, allowInsecure: Bool = false
) async -> ClaimResult {
    let answer: (status: Int, text: String)
    do {
        answer = try await network.post(
            connection.server + "/api/v1/robots/claim",
            body: ["claimToken": .string(connection.code), "deviceKey": .string(deviceKey)], token: nil, timeout: 10
        )
    } catch {
        return .unreachable("The server cannot be reached.")
    }
    let data = JSON(parsing: answer.text)
    if answer.status == 401 || answer.status == 403 {
        let message = data?["message"]?.text.flatMap { $0.contains("moderator") ? $0 : nil }
        return .rejected(message.map { String(redact($0).prefix(200)) })
    }
    guard answer.status == 200 || answer.status == 201 else {
        return .unreachable("The server answered with HTTP \(answer.status).")
    }
    guard let data, let claim = Claim(data, allowInsecure: allowInsecure) else {
        return .unreachable("The server sent an unreadable answer.")
    }
    return .success(claim)
}
