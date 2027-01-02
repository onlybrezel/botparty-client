@testable import RobotKit
import XCTest

final class StatusTests: XCTestCase {
    private func view(_ link: Link = .online, _ change: (inout RobotView) -> Void = { _ in }) -> RobotView {
        var view = RobotView()
        view.running = true
        view.client.link = link
        change(&view)
        return view
    }

    func testTheStateInAFewWords() {
        XCTAssertEqual(statusLine(RobotView()), "Off")
        XCTAssertEqual(statusLine(view(.connecting)), "Connecting")
        XCTAssertEqual(statusLine(view()), "Online, no viewers")
        XCTAssertEqual(statusLine(view { $0.media.viewers = 1 }), "Online, 1 viewer")
        XCTAssertEqual(statusLine(view { $0.media.viewers = 3 }), "Online, 3 viewers")
        XCTAssertEqual(statusLine(view { $0.client.emergency = true }), "Emergency stop")
        XCTAssertEqual(statusLine(view(.connecting) { $0.online = false }), "Not connected")
        XCTAssertEqual([view().mood, view(.unreachable).mood, RobotView().mood], [.awake, .waking, .asleep])
    }

    func testProblemsNameWhatHelps() {
        XCTAssertEqual(problems(view()), [])
        XCTAssertEqual(problems(view(.codeRejected)).map(\.fix), [.newCode])
        XCTAssertEqual(problems(view(.codeRejected) { $0.client.message = "Taken offline" }).map(\.next), ["Taken offline"])
        XCTAssertEqual(problems(view(.unreachable) { $0.online = false }).map(\.title), ["No internet"])
        XCTAssertEqual(problems(view(.unreachable)).map(\.title), ["The server does not answer"])
        XCTAssertEqual(problems(view { $0.board = .silent("Rover") }).map(\.title), ["Rover does not respond"])
        XCTAssertEqual(problems(view { $0.board = .notAllowed("Rover") }).map(\.fix), [.phoneSettings])
        XCTAssertEqual(problems(view { $0.media.problem = "x"; $0.cameraProblem = "x" }), []) // in the picture already
        XCTAssertEqual(problems(view { $0.media.problem = "x"; $0.call = true; $0.heatSteps = 1 }).count, 3)
    }

    func testTheBoard() {
        XCTAssertEqual(boardLine(.none).name, "No board")
        XCTAssertEqual(boardLine(.chosen("Rover")).state, "Connects when you press Start")
        XCTAssertEqual(boardLine(.ready("Rover")).name, "Rover")
        XCTAssertNil(boardProblem(.connecting("Rover")))
        XCTAssertEqual(boardProblem(.silent("Rover")), "The board is not connected. Check its power.")
    }

    func testWhyACodeDidNotWork() {
        XCTAssertEqual(whyNotConnected(.rejected("Blocked"), online: true), "Blocked")
        XCTAssertEqual(whyNotConnected(.unreachable("x"), online: false), Texts.noInternet)
        XCTAssertEqual(whyNotConnected(.unreachable("x"), online: true), Texts.serverSilent)
    }

    func testNotes() {
        XCTAssertEqual(Note.wasOff(minutes: 0).title, "The robot was off for a moment")
        XCTAssertEqual(Note.wasOff(minutes: 2).title, "The robot was off for 2 minutes")
    }

    func testLicencesFillANarrowScreen() {
        XCTAssertEqual(unwrapped("""
        MIT License

        Copyright (c) 2026 BotParty contributors and everybody who helped
        Copyright (c) 2025 Somebody
        Permission is hereby granted, free of charge, to any person obtaining a copy
        of this software
        * to do this
        """), """
        MIT License

        Copyright (c) 2026 BotParty contributors and everybody who helped
        Copyright (c) 2025 Somebody
        Permission is hereby granted, free of charge, to any person obtaining a copy of this software
        * to do this
        """)
    }
}
