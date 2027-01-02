import Foundation
import RobotKit
import Security
import UIKit

/// Secrets in the keychain of this phone. They are in no backup and do not move to a new phone.
enum Vault {
    private static func query(_ name: String) -> [CFString: Any] {
        [
            kSecClass: kSecClassGenericPassword, kSecAttrService: "live.botparty.robot", kSecAttrAccount: name,
            kSecAttrSynchronizable: false,
        ]
    }

    static func get(_ name: String) -> String? {
        var query = query(name)
        query[kSecReturnData] = true
        var found: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &found)
        if status != errSecSuccess, status != errSecItemNotFound {
            RobotLog.warn("The keychain does not answer (\(status))")
        }
        return (found as? Data).map { String(decoding: $0, as: UTF8.self) }
    }

    /// False if the phone did not keep it.
    @discardableResult
    static func put(_ name: String, _ text: String?) -> Bool {
        SecItemDelete(query(name) as CFDictionary)
        guard let text else { return true }
        var item = query(name)
        item[kSecValueData] = Data(text.utf8)
        item[kSecAttrAccessible] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(item as CFDictionary, nil)
        if status != errSecSuccess { RobotLog.warn("The keychain does not keep the connection (\(status))") }
        return status == errSecSuccess
    }
}

/// What the owner has chosen. None of it is secret.
struct Settings: Codable, Equatable {
    var robotName = ""
    var robotID = ""
    var frontCamera = false
    var microphone = false
    var turn = 0
    var board: PickedBoard?
    /// The emergency stop was pressed on the phone and not released yet.
    var emergency = false
    /// The robot is on. Still true after a restart if nobody switched it off.
    var running = false
}

struct Store {
    private let defaults = UserDefaults.standard

    func settings() -> Settings {
        defaults.data(forKey: "settings").flatMap { try? JSONDecoder().decode(Settings.self, from: $0) } ?? Settings()
    }

    func save(_ settings: Settings) {
        defaults.set(try? JSONEncoder().encode(settings), forKey: "settings")
    }

    @MainActor func connection() -> Connection? {
        // After a restart iOS can start the app before anybody has unlocked the phone. Nothing can be read then.
        guard UIApplication.shared.isProtectedDataAvailable || defaults.bool(forKey: "installed") else { return nil }
        // The keychain outlives the app. After a new installation the phone starts from the beginning.
        if !defaults.bool(forKey: "installed") {
            Vault.put("connection", nil)
            Vault.put("device", nil)
            defaults.set(true, forKey: "installed")
        }
        guard let data = Vault.get("connection").flatMap(JSON.init(parsing:)),
              let server = data["server"]?.text, let code = data["code"]?.text else { return nil }
        return Connection(server: server, code: code)
    }

    func save(_ connection: Connection?) -> Bool {
        let data = connection.map { JSON.object([.init("server", .string($0.server)), .init("code", .string($0.code))]) }
        return Vault.put("connection", data?.serialized)
    }

    /// The phone's own key. The server ties the robot to it with the first sign-in.
    func deviceKey() -> String? {
        if let key = Vault.get("device") { return key }
        var bytes = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else { return nil }
        let key = bytes.map { String(format: "%02x", $0) }.joined()
        return Vault.put("device", key) ? key : nil
    }
}
