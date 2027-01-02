import CoreBluetoothMock
import RobotKit
import UIKit

/// Replaces the hardware that a simulator does not have. What happens to it is told by the test server.
@MainActor final class Simulation {
    static let shared = Simulation()

    /// What the test server wants the phone to go through.
    private struct Phone: Decodable, Equatable {
        var heat = "fine"
        var call = false
        var camera = "fine"
        var code: String?
        var bluetooth = "on"
        var board = "near"
    }

    nonisolated(unsafe) static var cameraAllowed = true

    private let environment = ProcessInfo.processInfo.environment
    private let picture = TestPicture()
    private let boards = [
        TestBoard("Robot car", .nordic, mtu: 185, id: UUID(uuidString: "B0A2D000-0000-4000-8000-000000000001")!),
        TestBoard("HM-10 car", .hm10, mtu: 23, id: UUID(uuidString: "B0A2D000-0000-4000-8000-000000000002")!),
    ]
    private let lines = Shared<[String]>([])
    private var phone = Phone()
    private weak var robot: Robot?

    /// Nil when only the unit tests need the app.
    func prepare() -> PictureSource? {
        if environment["XCTestConfigurationFilePath"] != nil { return nil }
        if environment["SIMULATION_RESET"] != nil {
            UserDefaults.standard.removePersistentDomain(forName: Bundle.main.bundleIdentifier ?? "")
        }
        Self.cameraAllowed = environment["SIMULATION_CAMERA"] != "denied"
        CBMCentralManagerMock.simulateInitialState(.poweredOn)
        CBMCentralManagerMock.simulatePeripherals(boards.map(\.spec))
        for board in boards {
            board.onLine = { [lines] line in lines.change { $0.append("\(board.name): \(line)") } }
        }
        return picture
    }

    func start(_ robot: Robot) {
        self.robot = robot
        if let board = boards.first(where: { $0.name == environment["SIMULATION_BOARD"] }) {
            robot.change { $0.board = PickedBoard(id: board.spec.identifier, name: board.name) }
        }
        if let link = environment["SIMULATION_LINK"].flatMap(URL.init(string:)) {
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { UIApplication.shared.open(link) }
        }
        guard let server = environment["SIMULATION_SERVER"], let url = URL(string: server + "/simulation/phone") else { return }
        Task {
            while !Task.isCancelled {
                await talk(url)
                try? await Task.sleep(nanoseconds: 200_000_000)
            }
        }
    }

    private func talk(_ url: URL) async {
        picture.hold(UIApplication.shared.screenOrientation)
        var request = URLRequest(url: url, timeoutInterval: 5)
        request.httpMethod = "POST"
        let sent = lines.value
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["lines": sent])
        guard let (data, _) = try? await URLSession.shared.data(for: request),
              let wanted = try? JSONDecoder().decode(Phone.self, from: data) else { return }
        lines.change { $0.removeFirst(sent.count) }
        if wanted != phone { apply(wanted) }
    }

    private func apply(_ wanted: Phone) {
        let before = phone
        phone = wanted
        robot?.events.simulate(
            warmth: ["hot": .hot, "critical": .critical][wanted.heat] ?? .fine, call: wanted.call
        )
        picture.simulate(
            problem: ["busy": Texts.cameraBusy, "hot": Texts.cameraHot][wanted.camera], frozen: wanted.camera == "frozen",
            code: wanted.code
        )
        if wanted.bluetooth != before.bluetooth {
            if wanted.bluetooth == "on" {
                CBMCentralManagerMock.simulatePowerOn()
            } else {
                CBMCentralManagerMock.simulatePowerOff()
            }
        }
        if wanted.board != before.board {
            for board in boards { board.spec.simulateProximityChange(wanted.board == "near" ? .near : .outOfRange) }
        }
    }
}
