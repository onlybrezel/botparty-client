// swift-tools-version: 6.0
import PackageDescription

// Everything of the app that needs no iPhone: messages, commands, safety and the lines for the board.
let package = Package(
    name: "RobotKit",
    platforms: [.iOS(.v16), .macOS(.v13)],
    products: [.library(name: "RobotKit", targets: ["RobotKit"])],
    targets: [
        .target(name: "RobotKit"),
        .testTarget(name: "RobotKitTests", dependencies: ["RobotKit"], resources: [.copy("Resources/board-lines.json")]),
    ]
)
