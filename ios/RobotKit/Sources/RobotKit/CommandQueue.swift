struct Waiting {
    let command: ControlCommand
    let receivedAt: Double
    /// Drive commands are numbered; nil marks everything else (lights, horn, sliders).
    var motion: Int?
}

/// Waiting commands. Only the newest drive command is kept.
struct CommandQueue {
    let capacity: Int
    private(set) var pending: [Waiting] = []

    init(capacity: Int) { self.capacity = capacity }

    /// Whether the command fits and the drive commands it replaces.
    mutating func offer(_ item: Waiting) -> (accepted: Bool, replaced: [Waiting]) {
        let replaced = item.motion == nil ? [] : cancelMotion()
        guard pending.count < capacity else { return (false, replaced) }
        pending.append(item)
        return (true, replaced)
    }

    mutating func cancelMotion() -> [Waiting] {
        let cancelled = pending.filter { $0.motion != nil }
        pending.removeAll { $0.motion != nil }
        return cancelled
    }

    mutating func take() -> Waiting? { pending.isEmpty ? nil : pending.removeFirst() }
}
