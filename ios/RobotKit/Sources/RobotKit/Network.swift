import Foundation
#if canImport(FoundationNetworking)
    import FoundationNetworking
#endif

/// What the robot needs from the network. Replaced in the tests.
public protocol Network: Sendable {
    /// Status and text of the answer.
    func post(_ url: String, body: JSON, token: String?, timeout: Double) async throws -> (status: Int, text: String)
    func open(_ url: String) throws -> Socket
}

public protocol Socket: Sendable {
    func send(_ text: String) async throws
    /// The next message. Throws `SocketClosed` at the end of the connection.
    func receive() async throws -> String
    func close()
}

public struct SocketClosed: Error {
    public let reason: String

    public init(_ reason: String) { self.reason = reason }
}

public final class SystemNetwork: NSObject, Network, URLSessionTaskDelegate, @unchecked Sendable {
    private var session: URLSession!

    override public init() {
        super.init()
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpCookieStorage = nil
        configuration.urlCache = nil
        configuration.timeoutIntervalForRequest = 3_600 // the control connection is checked with pings
        session = URLSession(configuration: configuration, delegate: self, delegateQueue: nil)
    }

    public func post(_ url: String, body: JSON, token: String?, timeout: Double) async throws -> (status: Int, text: String) {
        guard let address = URL(string: url) else { throw URLError(.badURL) }
        var request = URLRequest(url: address, timeoutInterval: timeout)
        request.httpMethod = "POST"
        request.httpBody = Data(body.serialized.utf8)
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let (data, response) = try await session.data(for: request)
        return ((response as? HTTPURLResponse)?.statusCode ?? 0, String(decoding: data, as: UTF8.self))
    }

    public func open(_ url: String) throws -> Socket {
        guard let address = URL(string: url) else { throw URLError(.badURL) }
        let task = session.webSocketTask(with: address)
        task.maximumMessageSize = maxMessageBytes
        return SystemSocket(task)
    }

    /// A robot never follows the server to another address.
    public func urlSession(
        _: URLSession, task _: URLSessionTask, willPerformHTTPRedirection _: HTTPURLResponse,
        newRequest _: URLRequest, completionHandler: @escaping (URLRequest?) -> Void
    ) {
        completionHandler(nil)
    }
}

private final class SystemSocket: Socket, @unchecked Sendable {
    private let task: URLSessionWebSocketTask
    private let lock = NSLock()
    private var answered = true
    private var pings: Task<Void, Never>?

    init(_ task: URLSessionWebSocketTask) {
        self.task = task
        task.resume()
        pings = Task { [weak self] in
            while true {
                try? await Task.sleep(nanoseconds: 5_000_000_000)
                guard !Task.isCancelled, let self, self.ping() else { return }
            }
        }
    }

    deinit { pings?.cancel() }

    /// Notices a connection that silently died, for example after the phone has changed the network.
    private func ping() -> Bool {
        guard lock.withLock({ let was = answered; answered = false; return was }) else {
            close()
            return false
        }
        task.sendPing { [weak self] error in
            if error == nil { self?.lock.withLock { self?.answered = true } }
        }
        return true
    }

    func send(_ text: String) async throws {
        try await task.send(.string(text))
    }

    func receive() async throws -> String {
        do {
            while true {
                if case let .string(text) = try await task.receive() { return text }
            }
        } catch {
            let reason = task.closeReason.map { String(decoding: $0, as: UTF8.self) } ?? ""
            throw SocketClosed(reason.isEmpty ? "(code \(task.closeCode.rawValue))" : reason)
        }
    }

    func close() {
        pings?.cancel()
        task.cancel(with: .goingAway, reason: nil)
    }
}
