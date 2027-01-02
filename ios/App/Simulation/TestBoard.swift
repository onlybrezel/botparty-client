import CoreBluetoothMock
import Foundation

/// A board like the one in examples/arduino, but only in software: it takes bytes over Bluetooth, puts lines
/// together and stops by itself when no new command arrives for a second.
final class TestBoard: CBMPeripheralSpecDelegate, @unchecked Sendable {
    enum Service {
        case nordic, hm10, foreign
    }

    let name: String
    private let service: Service
    private let answers: Bool
    private let mtu: Int
    private let id: UUID

    private let lock = NSLock()
    private var bytes = Data()
    private var received: [String] = []
    private var sizes: [Int] = []
    private var moves = false
    private var movedAt = Date.distantPast

    /// Every complete line, on any thread.
    var onLine: ((String) -> Void)?

    /// With `answers` the board wants every write to be confirmed.
    init(_ name: String, _ service: Service, answers: Bool = false, mtu: Int = 23, id: UUID = UUID()) {
        self.name = name
        self.service = service
        self.answers = answers
        self.mtu = mtu
        self.id = id
    }

    private(set) lazy var spec: CBMPeripheralSpec = {
        let ids: (service: String, write: String) = switch service {
        case .nordic: ("6E400001-B5A3-F393-E0A9-E50E24DCCA9E", "6E400002-B5A3-F393-E0A9-E50E24DCCA9E")
        case .hm10: ("FFE0", "FFE1")
        case .foreign: ("180F", "2A19")
        }
        let characteristic = CBMCharacteristicMock(
            type: CBMUUID(string: ids.write), properties: answers ? [.write] : [.write, .writeWithoutResponse]
        )
        let offered = CBMServiceMock(type: CBMUUID(string: ids.service), primary: true, characteristics: characteristic)
        // A foreign board pretends to fit until someone looks closer.
        let advertised = CBMUUID(string: service == .foreign ? "FFE0" : ids.service)
        return CBMPeripheralSpec.simulatePeripheral(identifier: id, proximity: .near)
            .advertising(advertisementData: [
                CBMAdvertisementDataLocalNameKey: name,
                CBMAdvertisementDataServiceUUIDsKey: [advertised],
                CBMAdvertisementDataIsConnectable: true as NSNumber,
            ], withInterval: 0.1)
            .connectable(name: name, services: [offered], delegate: self, connectionInterval: 0.03, mtu: mtu)
            .build()
    }()

    var lines: [String] { lock.withLock { received } }
    var writeSizes: [Int] { lock.withLock { sizes } }
    /// What a viewer would see: the wheels turn.
    var isMoving: Bool { lock.withLock { moves && Date().timeIntervalSince(movedAt) < 1 } }

    func forget() {
        lock.withLock {
            received = []
            sizes = []
        }
    }

    private func take(_ data: Data) {
        let complete: [String] = lock.withLock {
            sizes.append(data.count)
            bytes.append(data)
            var lines: [String] = []
            while let end = bytes.firstIndex(of: 0x0A) {
                let line = String(decoding: bytes[bytes.startIndex ..< end], as: UTF8.self)
                bytes = Data(bytes[bytes.index(after: end)...])
                if line.isEmpty { continue } // as in the sketch
                lines.append(line)
                let word = line.split(separator: " ").first.map(String.init) ?? ""
                if word == "stop" { moves = false }
                if ["forward", "backward", "left", "right"].contains(word) {
                    moves = true
                    movedAt = Date()
                }
            }
            received += lines
            return lines
        }
        for line in complete { onLine?(line) }
    }

    func peripheral(
        _: CBMPeripheralSpec, didReceiveWriteRequestFor _: CBMCharacteristicMock, data: Data
    ) -> Result<Void, Error> {
        take(data)
        return .success(())
    }

    func peripheral(_: CBMPeripheralSpec, didReceiveWriteCommandFor _: CBMCharacteristicMock, data: Data) { take(data) }

    func peripheral(_: CBMPeripheralSpec, didDisconnect _: Error?) {
        lock.withLock { bytes = Data() }
    }
}
