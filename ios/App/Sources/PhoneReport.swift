import Foundation
import RobotKit

/// What the phone can measure about itself. iOS tells no app the temperature.
final class PhoneReport: @unchecked Sendable {
    private let lock = NSLock()
    private var before: (busy: UInt64, all: UInt64)?

    func read() -> JSON {
        var members: [JSON.Member] = [.init("clientVersion", .string("iOS \(appVersion)"))]
        if let cpu = processor() { members.append(.init("cpuPercent", .number(cpu))) }
        if let memory = memory() { members.append(.init("memoryPercent", .number(memory))) }
        return .object(members)
    }

    /// The load of the whole phone since the last call.
    private func processor() -> Double? {
        var info = host_cpu_load_info()
        guard statistics(HOST_CPU_LOAD_INFO, &info, host_statistics) else { return nil }
        let (user, system, idle, nice) = info.cpu_ticks
        let busy = UInt64(user) + UInt64(system) + UInt64(nice)
        let now = (busy: busy, all: busy + UInt64(idle))
        return lock.withLock {
            defer { before = now }
            guard let before, now.all > before.all, now.busy >= before.busy else { return nil }
            return percent(Double(now.busy - before.busy) / Double(now.all - before.all))
        }
    }

    private func memory() -> Double? {
        var info = vm_statistics64()
        guard statistics(HOST_VM_INFO64, &info, host_statistics64) else { return nil }
        let free = Double(info.free_count) + Double(info.inactive_count)
        let all = Double(ProcessInfo.processInfo.physicalMemory) / Double(vm_kernel_page_size)
        return percent(1 - free / all)
    }

    private func percent(_ part: Double) -> Double { (min(max(part, 0), 1) * 1000).rounded() / 10 }

    private typealias Ask = (host_t, host_flavor_t, host_info_t?, UnsafeMutablePointer<mach_msg_type_number_t>?) -> kern_return_t

    private func statistics<T>(_ flavor: Int32, _ info: inout T, _ ask: Ask) -> Bool {
        let host = mach_host_self()
        defer { mach_port_deallocate(mach_task_self_, host) }
        let words = MemoryLayout<T>.size / MemoryLayout<integer_t>.size
        var count = mach_msg_type_number_t(words)
        return withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: words) { ask(host, flavor, $0, &count) }
        } == KERN_SUCCESS
    }
}

var appVersion: String { Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "" }
