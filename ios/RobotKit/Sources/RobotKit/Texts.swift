/// Every text that people see. The Android app uses the same words.
public enum Texts {
    public static let back = "Back"
    public static let cancel = "Cancel"
    public static let openPhoneSettings = "Open phone settings"

    // First start and new connection code
    public static let setupTitle = "Make this phone your robot"
    public static let setupText =
        "Open your robot's page on botparty.live on another screen. Scan the QR code there or type in the connection code."
    public static let newCodeTitle = "New connection code"
    public static let scan = "Scan QR code"
    public static let code = "Connection code"
    public static let connect = "Connect"
    public static let connecting = "Connecting"
    public static let otherServer = "Use another server"
    public static let server = "Server"
    public static let serverHint = "https://"
    public static let notConnected = "Not connected"
    public static let codeMissing = "Enter the connection code from the robot's page."
    public static let serverMissing = "Enter the address of the server, for example https://robots.example.com"
    public static let codeRejected = "This code does not work. Create a new one on the robot's page and try again."
    public static let serverSilent = "The server does not answer. Try again in a moment."
    public static let noInternet = "No internet. Check the Wi-Fi or mobile data."
    public static let notStored = "The phone could not keep the connection. Unlock it and try again."

    // Scanner
    public static let scanText = "Point the camera at the QR code on your robot's page."
    public static let scanOther = "This is not a code for a robot. Scan the one on your robot's page."

    // A link or a QR code wants to connect the phone
    public static let linkTitle = "Connect this phone to a robot?"
    public static let linkText =
        "The robot belongs to the account that created this code. Its owner can see and hear what this phone records."
    public static let linkReplaces = "The phone leaves the robot it is connected to now."
    public static func linkServer(_ server: String) -> String {
        "This code is for another server: \(server). Connect only if you know who runs it."
    }

    // Main screen
    public static let yourRobot = "Your robot"
    public static let start = "Start"
    public static let switchOff = "Switch off"
    public static let emergencyStop = "Emergency stop"
    public static let stopped = "Stopped"
    public static let settings = "Settings"
    public static let frontCamera = "Front camera"
    public static let rearCamera = "Rear camera"
    public static let useFrontCamera = "Use front camera"
    public static let useRearCamera = "Use rear camera"
    public static let microphoneOn = "Microphone on"
    public static let microphoneOff = "Microphone off"
    public static let cameraNeeded = "The robot sees through the camera"
    public static let cameraNeededText = "Viewers see its picture after you press Start."
    public static let allowCamera = "Allow camera"
    public static let resting = "The camera rests"
    public static let restingText = "Nobody is watching. It starts again when someone opens the robot's page."
    public static let noPicture = "No picture"

    // Dark screen
    public static let darkScreen = "Dark screen"
    public static let darkScreenText = "Tap the screen to go back"

    // State in a few words
    public static let off = "Off"
    public static let onlineAlone = "Online, no viewers"
    public static func online(_ viewers: Int) -> String {
        viewers == 1 ? "Online, 1 viewer" : "Online, \(viewers) viewers"
    }

    // Problems: what is wrong and what helps
    public static let stoppedTitle = "The robot does not move"
    public static let stoppedText = "Only you can allow driving again, on the robot's page."
    public static let openRobotPage = "Open robot page"
    public static let blocked = "The robot is blocked"
    public static let codeInvalid = "The connection code is no longer valid"
    public static let codeInvalidText = "Create a new one on the robot's page."
    public static let enterNewCode = "Enter new code"
    public static let takenOver = "Another device is this robot now"
    public static let takenOverText = "Stop it there, or create a new code for this phone."
    public static let offline = "No internet"
    public static let offlineText = "Check the Wi-Fi or mobile data. The robot reconnects by itself."
    public static let serverDown = "The server does not answer"
    public static let serverDownText = "The robot keeps trying."
    public static let noVideo = "No video"
    public static let noSound = "No sound"
    public static let hot = "The phone is hot"
    public static let hotText = "The picture is smaller until it cools down. Shade and air help."
    public static let microphoneDenied = "The phone does not allow the microphone"
    public static let cameraDenied = "The phone does not allow the camera"
    public static let deniedText = "Allow it in the phone's settings."
    public static let call = "The robot waits during the call"
    public static let callText = "It can drive again when you hang up."

    // After the app was in the background
    public static func wasOff(minutes: Int) -> String {
        switch minutes {
        case ..<1: "The robot was off for a moment"
        case 1: "The robot was off for 1 minute"
        default: "The robot was off for \(minutes) minutes"
        }
    }
    public static let wasOffText =
        "An iPhone stops the camera when you lock it or open another app. Use the dark screen instead."
    public static let ended = "The robot is off"
    public static let endedText = "The app was closed. Press Start to go on."
    public static let hide = "OK"

    // Board
    public static let board = "Board"
    public static let noBoard = "No board"
    public static let noBoardText = "Connect one to drive"
    public static let boardChosen = "Connects when you press Start"
    public static let boardStarting = "Connecting"
    public static let boardReady = "Ready to drive"
    public static let boardSilent = "Does not respond"
    public static let boardUnsuitable = "Does not fit"
    public static let boardNotAllowed = "Bluetooth is not allowed"
    public static let boardBluetoothOff = "Bluetooth is off"
    public static func boardSilent(_ name: String) -> String { "\(name) does not respond" }
    public static func boardUnsuitable(_ name: String) -> String { "\(name) does not fit" }
    public static let bluetooth = "Bluetooth"
    public static let bluetoothText =
        "For an ESP32, or an Arduino with an HM-10 module. iPhones cannot use boards on a USB cable."
    public static let findBoard = "Find board"
    public static let findOtherBoard = "Find another board"
    public static let forgetBoard = "Forget"
    public static let searching = "Looking for boards nearby"
    public static let nothingFound = "No board found"
    public static let nothingFoundText = "Switch the board on and hold it close to the phone."
    public static let searchAgain = "Search again"
    public static let namelessBoard = "Board without a name"
    public static let use = "Use"
    public static let bluetoothDenied = "The phone does not allow Bluetooth"
    public static let bluetoothOff = "Bluetooth is off. Turn it on in the phone's settings."
    public static let noBluetooth = "This phone has no Bluetooth for boards."
    public static let bluetoothSilent = "Check its power and bring it closer. The phone keeps trying."
    public static let bluetoothForeign = "It does not offer a serial connection (Nordic UART or HM-10)."

    // Settings
    public static let picture = "Turn the picture"
    public static let pictureText = "If viewers see it sideways or upside down"
    public static func degrees(_ angle: Int) -> String { "\(angle)°" }
    public static let robot = "Robot"
    public static let forgetRobot = "Disconnect this phone"
    public static let forgetRobotTitle = "Disconnect this phone?"
    public static let forgetRobotText =
        "The robot goes offline. To connect again you need a new connection code from its page."
    public static let disconnect = "Disconnect"
    public static let licences = "Open source licences"
    public static func version(_ name: String) -> String { "Version \(name)" }

    // Also shown on the robot's page
    public static let cameraLabelFront = "Phone, front camera"
    public static let cameraLabelRear = "Phone, rear camera"
    public static let noCamera = "This phone has no camera that apps can use."
    public static let cameraFailed = "The camera could not be started."
    public static let cameraBusy = "Another app is using the camera."
    public static let cameraHot = "The phone is too hot for the camera. It starts again when the phone has cooled down."
    public static let cameraFrozen = "The camera sends no pictures."
    public static let videoUnreachable = "The video server cannot be reached. Trying again."
    public static let videoRefused = "The video server did not take the video. Trying again."
    public static let videoBlocked = "The video does not get through to the server. A firewall may be blocking it."
    public static let videoStuck = "No pictures were sent for a while. Connecting again."
    public static let videoLost = "The video connection was lost. Connecting again."
    public static let videoTwice = "This robot is running twice. The other one took over the video."
    public static let microphoneFailed = "The microphone could not be started."
    public static let stopUnconfirmed = "The motors did not confirm the stop."
    public static let boardMissing = "The board is not connected. Check its power."
}

/// Joins the lines of a licence that was broken for a wide page, so that it fills a narrow screen.
public func unwrapped(_ text: String) -> String {
    var lines: [String] = [], last = ""
    for raw in text.components(separatedBy: "\n") {
        let line = raw.trimmingCharacters(in: .whitespaces)
        let goesOn = last.count > 45 && last.contains(" ") && line.first.map { $0.isLetter || "\"'(".contains($0) } == true
            && !line.hasPrefix("Copyright (") && !line.hasPrefix("(a)")
        if goesOn { lines[lines.count - 1] += " " + line } else { lines.append(line) }
        last = line
    }
    return lines.joined(separator: "\n")
}
