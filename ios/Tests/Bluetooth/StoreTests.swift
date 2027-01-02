@testable import RobotKit
@testable import RobotSimulation
import XCTest

final class StoreTests: XCTestCase {
    @MainActor func testSecretsStayInTheKeychain() throws {
        let store = Store()
        _ = store.connection() // the first look after an installation clears old secrets
        let connection = Connection(server: "https://robots.example.com", code: "0123abcd-secret")
        XCTAssertTrue(store.save(connection))
        XCTAssertEqual(store.connection(), connection)
        let key = try XCTUnwrap(store.deviceKey())
        XCTAssertEqual(key.count, 64)
        XCTAssertEqual(store.deviceKey(), key)
        let defaults = UserDefaults.standard.dictionaryRepresentation().description
        XCTAssertFalse(defaults.contains("0123abcd-secret") || defaults.contains(key))
        XCTAssertTrue(store.save(nil))
        XCTAssertNil(store.connection())
    }

    func testThePhoneReportsWhatItCanMeasure() {
        let report = PhoneReport()
        _ = report.read()
        Thread.sleep(forTimeInterval: 0.3)
        let values = report.read()
        XCTAssertTrue(values["clientVersion"]?.text?.hasPrefix("iOS ") == true)
        for name in ["cpuPercent", "memoryPercent"] {
            XCTAssertTrue((0 ... 100).contains(values[name]?.double ?? -1), name)
        }
    }
}
