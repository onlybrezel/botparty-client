import Foundation
import RobotKit

// The simulation runs the same code against boards that only exist in software.
#if SIMULATION
import CoreBluetoothMock

typealias CBCentralManager = CBMCentralManager
typealias CBCentralManagerDelegate = CBMCentralManagerDelegate
typealias CBPeripheral = CBMPeripheral
typealias CBPeripheralDelegate = CBMPeripheralDelegate
typealias CBService = CBMService
typealias CBCharacteristic = CBMCharacteristic
typealias CBUUID = CBMUUID
let CBAdvertisementDataLocalNameKey = CBMAdvertisementDataLocalNameKey

func makeCentral(_ delegate: CBCentralManagerDelegate, _ queue: DispatchQueue) -> CBCentralManager {
    CBMCentralManagerFactory.instance(delegate: delegate, queue: queue, forceMock: true)
}
#else
import CoreBluetooth

func makeCentral(_ delegate: CBCentralManagerDelegate, _ queue: DispatchQueue) -> CBCentralManager {
    CBCentralManager(delegate: delegate, queue: queue)
}
#endif

/// The serial connections that boards offer over Bluetooth.
enum SerialService {
    static let nordic = CBUUID(string: "6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
    static let nordicWrite = CBUUID(string: "6E400002-B5A3-F393-E0A9-E50E24DCCA9E")
    static let hm10 = CBUUID(string: "FFE0")
    static let hm10Write = CBUUID(string: "FFE1")
    static let all = [nordic, hm10]

    static func write(of service: CBUUID) -> CBUUID { service == nordic ? nordicWrite : hm10Write }
}

/// A board the owner has picked. iOS gives it a number that only this phone knows.
struct PickedBoard: Codable, Equatable, Identifiable {
    let id: UUID
    var name: String
}

/// Drives the board the owner has picked, and no other one.
///
/// Everything happens on one queue, so that no line can slip in after a stop.
final class BluetoothBoard: NSObject, Board, LineTransport, @unchecked Sendable {
    struct Timing {
        /// A line that has not left after this time is too old.
        var line = 1.0
        /// Until the owner is told that the board does not respond.
        var patience = 8.0
        /// Until the services of a connected board have to be known.
        var setup = 10.0
    }

    /// Called on any thread.
    var onState: (@Sendable (BoardState) -> Void)?

    private let queue = DispatchQueue(label: "live.botparty.robot.board", qos: .userInteractive)
    private let lock = NSLock()
    private let timing: Timing
    private var shownState = BoardState.none

    // Only used on the queue.
    private var picked: PickedBoard?
    private var active = false
    private var central: CBCentralManager?
    private var peripheral: CBPeripheral?
    private var characteristic: CBCharacteristic?
    private var writer: LineWriter?
    private var hasWritten = false
    private var unanswered = 0
    /// Ends timers that belong to an earlier connection.
    private var attempt = 0

    init(timing: Timing = Timing()) {
        self.timing = timing
    }

    // MARK: For the app

    var state: BoardState { lock.withLock { shownState } }

    func pick(_ board: PickedBoard?) {
        queue.async {
            guard board != self.picked else { return }
            let other = board?.id != self.picked?.id
            self.picked = board
            if other { self.disconnect() }
            self.connect()
        }
    }

    /// The robot is on: connect and stay connected.
    func open() {
        queue.async {
            self.active = true
            self.connect()
        }
    }

    /// The robot is off. The motors were stopped before.
    func close() {
        queue.async {
            self.active = false
            self.writer?.stop { _ in }
            self.disconnect()
            self.connect()
        }
    }

    // MARK: Board

    func send(_ line: String, permit: Permit) async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            queue.async {
                guard let writer = self.writer, self.state.isReady else {
                    return continuation.resume(throwing: BoardError.notConnected)
                }
                var finished = false
                writer.send(line, permit: permit) {
                    finished = true
                    continuation.resume(with: $0)
                }
                if finished { return }
                self.queue.asyncAfter(deadline: .now() + self.timing.line) {
                    if !finished { writer.dropCommands(.tooSlow) }
                }
            }
        }
    }

    func stop() async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            queue.async {
                guard let writer = self.writer else { return continuation.resume() }
                writer.stop { continuation.resume(with: $0) }
            }
        }
    }

    func stopNow() {
        queue.async { self.writer?.stop { _ in } }
    }

    func restart() async {
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
            queue.async {
                self.disconnect()
                self.connect()
                continuation.resume()
            }
        }
    }

    // MARK: Connection

    private func show(_ state: BoardState) {
        let changed = lock.withLock {
            defer { shownState = state }
            return shownState != state
        }
        if changed { onState?(state) }
    }

    /// Goes on from wherever the connection is now.
    private func connect() {
        guard let picked else { return show(.none) }
        guard active else { return show(.chosen(picked.name)) }
        guard let central else {
            show(.connecting(picked.name))
            central = makeCentral(self, queue) // answers with its state, and asks for permission the first time
            return
        }
        switch central.state {
        case .poweredOn: break
        case .poweredOff: return show(.bluetoothOff(picked.name))
        case .unauthorized: return show(.notAllowed(picked.name))
        default: return show(.connecting(picked.name))
        }
        guard peripheral == nil else { return }
        attempt += 1
        show(.connecting(picked.name))
        after(timing.patience) { if !self.state.isReady { self.show(.silent(picked.name)) } }
        if let known = central.retrievePeripherals(withIdentifiers: [picked.id]).first {
            connect(known)
        } else {
            central.scanForPeripherals(withServices: SerialService.all, options: nil)
        }
    }

    /// iOS keeps trying until the board is there.
    private func connect(_ found: CBPeripheral) {
        peripheral = found
        found.delegate = self
        central?.connect(found, options: nil)
    }

    private func disconnect() {
        attempt += 1
        let old = peripheral
        forgetConnection()
        if let central, central.state == .poweredOn {
            central.stopScan()
            if let old { central.cancelPeripheralConnection(old) }
        }
    }

    private func forgetConnection() {
        let old = writer
        writer = nil
        characteristic = nil
        peripheral = nil
        hasWritten = false
        unanswered = 0
        old?.close()
    }

    private func after(_ seconds: Double, _ work: @escaping () -> Void) {
        let now = attempt
        queue.asyncAfter(deadline: .now() + seconds) { if now == self.attempt { work() } }
    }

    private func reject(_ name: String) {
        RobotLog.warn("The board has no serial service that fits")
        disconnect()
        show(.unsuitable(name))
    }

    // MARK: LineTransport

    /// Longer writes with an answer are possible, but small boards do not put them together again.
    var maxLength: Int { peripheral?.maximumWriteValueLength(for: .withoutResponse) ?? 20 }

    var confirms: Bool { characteristic.map { !$0.properties.contains(.writeWithoutResponse) } ?? false }

    var hasRoom: Bool {
        guard let peripheral, characteristic != nil else { return false }
        if confirms { return unanswered == 0 }
        // Right after connecting, some versions of iOS say no until something was written.
        return peripheral.canSendWriteWithoutResponse || !hasWritten
    }

    func write(_ piece: Data) {
        guard let peripheral, let characteristic else { return }
        hasWritten = true
        if confirms { unanswered += 1 }
        peripheral.writeValue(piece, for: characteristic, type: confirms ? .withResponse : .withoutResponse)
    }
}

extension BluetoothBoard: CBCentralManagerDelegate {
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        if central.state != .poweredOn {
            attempt += 1
            forgetConnection() // iOS has ended it
        }
        connect()
    }

    func centralManager(
        _ central: CBCentralManager, didDiscover found: CBPeripheral, advertisementData: [String: Any], rssi: NSNumber
    ) {
        guard peripheral == nil, found.identifier == picked?.id else { return }
        central.stopScan()
        connect(found)
    }

    func centralManager(_ central: CBCentralManager, didConnect connected: CBPeripheral) {
        guard connected.identifier == peripheral?.identifier else { return }
        after(timing.setup) {
            if self.state.isReady { return }
            RobotLog.warn("The board did not answer after connecting")
            self.disconnect()
            self.connect()
        }
        connected.discoverServices(SerialService.all)
    }

    func centralManager(_ central: CBCentralManager, didFailToConnect failed: CBPeripheral, error: Error?) {
        lost(failed)
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral gone: CBPeripheral, error: Error?) {
        lost(gone)
    }

    private func lost(_ gone: CBPeripheral) {
        guard gone.identifier == peripheral?.identifier else { return }
        if state.isReady { RobotLog.warn("The connection to the board was lost") }
        forgetConnection()
        connect()
    }
}

extension BluetoothBoard: CBPeripheralDelegate {
    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        guard peripheral.identifier == self.peripheral?.identifier, let picked else { return }
        let services = peripheral.services ?? []
        guard let service = SerialService.all.lazy.compactMap({ id in services.first { $0.uuid == id } }).first else {
            return reject(picked.name)
        }
        peripheral.discoverCharacteristics([SerialService.write(of: service.uuid)], for: service)
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        guard peripheral.identifier == self.peripheral?.identifier, let picked, writer == nil else { return }
        let id = SerialService.write(of: service.uuid)
        guard let found = service.characteristics?.first(where: { $0.uuid == id }),
              !found.properties.isDisjoint(with: [.write, .writeWithoutResponse]) else { return reject(picked.name) }
        characteristic = found
        let writer = LineWriter(self)
        self.writer = writer
        // Whatever happened before: the board stands still when the connection starts.
        writer.begin { result in
            guard case .success = result, self.writer === writer else { return }
            RobotLog.info("The board is connected")
            self.show(.ready(picked.name))
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didModifyServices invalidatedServices: [CBService]) {
        guard peripheral.identifier == self.peripheral?.identifier, invalidatedServices.contains(where: {
            SerialService.all.contains($0.uuid)
        }) else { return }
        disconnect()
        connect()
    }

    func peripheralIsReady(toSendWriteWithoutResponse peripheral: CBPeripheral) {
        guard peripheral.identifier == self.peripheral?.identifier else { return }
        writer?.proceed()
    }

    func peripheral(_ peripheral: CBPeripheral, didWriteValueFor characteristic: CBCharacteristic, error: Error?) {
        guard peripheral.identifier == self.peripheral?.identifier, unanswered > 0 else { return }
        unanswered -= 1
        writer?.confirmed(error == nil)
    }
}

/// Lists the boards nearby, for the owner to pick one.
final class BoardSearch: NSObject, ObservableObject, CBCentralManagerDelegate {
    enum Phase {
        case idle, searching, finished, off, notAllowed, impossible
    }

    @Published private(set) var phase = Phase.idle
    @Published private(set) var found: [PickedBoard] = []
    private var central: CBCentralManager?
    private var round = 0
    private let seconds: Double

    init(seconds: Double = 15) {
        self.seconds = seconds
    }

    func start() {
        found = []
        phase = .searching
        if let central { centralManagerDidUpdateState(central) } else { central = makeCentral(self, .main) }
    }

    func stop() {
        round += 1
        if let central, central.state == .poweredOn { central.stopScan() }
        phase = .idle
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        guard phase != .idle else { return }
        round += 1
        switch central.state {
        case .poweredOn:
            phase = .searching
            central.scanForPeripherals(withServices: SerialService.all, options: nil)
            let now = round
            DispatchQueue.main.asyncAfter(deadline: .now() + seconds) {
                guard now == self.round else { return }
                central.stopScan()
                self.phase = .finished
            }
        case .poweredOff: phase = .off
        case .unauthorized: phase = .notAllowed
        case .unsupported: phase = .impossible
        default: break
        }
    }

    func centralManager(
        _ central: CBCentralManager, didDiscover peripheral: CBPeripheral, advertisementData: [String: Any], rssi: NSNumber
    ) {
        let name = advertisementData[CBAdvertisementDataLocalNameKey] as? String ?? peripheral.name ?? ""
        if let index = found.firstIndex(where: { $0.id == peripheral.identifier }) {
            // The name often comes a little later than the board itself.
            if !name.isEmpty, found[index].name != name { found[index].name = name }
        } else {
            found.append(PickedBoard(id: peripheral.identifier, name: name))
        }
    }
}
