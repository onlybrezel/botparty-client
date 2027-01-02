import CoreImage.CIFilterBuiltins
import CoreMedia
import RobotKit
import UIKit

/// Takes the place of the camera: a moving picture with a clock, delivered as the sensor of a phone would.
final class TestPicture: PictureSource, @unchecked Sendable {
    var onShot: ((Shot) -> Void)?
    var onProblem: ((String?) -> Void)?

    private let queue = DispatchQueue(label: "live.botparty.robot.testpicture", qos: .userInitiated)
    private let lock = NSLock()
    private var timer: DispatchSourceTimer?
    private var pool: CVPixelBufferPool?
    private var size = (width: 0, height: 0)
    private var front = false
    private var count = 0
    private var code: CGImage?
    private var turn = 90
    private var last: CVPixelBuffer?
    private var problem: String?
    private var frozen = false

    /// The newest picture, for the preview.
    var latest: (pixels: CVPixelBuffer, turn: Int)? { lock.withLock { last.map { ($0, turn) } } }

    func start(front: Bool, picture: Picture) {
        queue.async { [self] in
            self.front = front
            let wanted = picture.width > 1280 ? (width: 1920, height: 1080) : (width: 1280, height: 720)
            if size != wanted {
                size = wanted
                pool = nil
                CVPixelBufferPoolCreate(nil, nil, [
                    kCVPixelBufferPixelFormatTypeKey: kCVPixelFormatType_32BGRA,
                    kCVPixelBufferWidthKey: size.width, kCVPixelBufferHeightKey: size.height,
                    kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any],
                ] as [CFString: Any] as CFDictionary, &pool)
            }
            timer?.cancel()
            let timer = DispatchSource.makeTimerSource(queue: queue)
            timer.schedule(deadline: .now(), repeating: 1 / Double(picture.fps))
            timer.setEventHandler { [weak self] in self?.shoot() }
            timer.resume()
            self.timer = timer
            onProblem?(problem)
        }
    }

    func stop() {
        queue.async { [self] in
            timer?.cancel()
            timer = nil
        }
    }

    /// What another app or the heat does to a real camera.
    func simulate(problem: String?, frozen: Bool, code text: String?) {
        queue.async { [self] in
            self.frozen = frozen
            code = text.flatMap(Self.qrCode)
            if problem != self.problem {
                self.problem = problem
                if timer != nil { onProblem?(problem) }
            }
        }
    }

    func hold(_ orientation: UIInterfaceOrientation) {
        let degrees = switch orientation {
        case .landscapeRight: 0
        case .landscapeLeft: 180
        case .portraitUpsideDown: 270
        default: 90
        }
        lock.withLock { turn = degrees }
    }

    private static func qrCode(_ text: String) -> CGImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(text.utf8)
        guard let image = filter.outputImage?.transformed(by: CGAffineTransform(scaleX: 9, y: 9)) else { return nil }
        return CIContext().createCGImage(image, from: image.extent)
    }

    private func shoot() {
        guard problem == nil, !frozen, let pool else { return }
        var pixels: CVPixelBuffer?
        CVPixelBufferPoolCreatePixelBuffer(nil, pool, &pixels)
        guard let pixels else { return }
        let turn = lock.withLock { self.turn }
        draw(into: pixels, turn: turn)
        count += 1
        lock.withLock { last = pixels }
        let time = CMTimeConvertScale(
            CMClockGetTime(CMClockGetHostTimeClock()), timescale: 1_000_000_000, method: .default
        )
        onShot?(Shot(pixels: pixels, time: time.value, turn: turn))
    }

    private func draw(into pixels: CVPixelBuffer, turn: Int) {
        CVPixelBufferLockBaseAddress(pixels, [])
        defer { CVPixelBufferUnlockBaseAddress(pixels, []) }
        let width = CGFloat(size.width), height = CGFloat(size.height)
        guard let context = CGContext(
            data: CVPixelBufferGetBaseAddress(pixels), width: size.width, height: size.height, bitsPerComponent: 8,
            bytesPerRow: CVPixelBufferGetBytesPerRow(pixels), space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
        ) else { return }
        context.translateBy(x: 0, y: height)
        context.scaleBy(x: 1, y: -1)
        // Everything below is drawn upright. The sensor sees it turned.
        switch turn {
        case 90: context.concatenate(CGAffineTransform(a: 0, b: -1, c: 1, d: 0, tx: 0, ty: height))
        case 180: context.concatenate(CGAffineTransform(a: -1, b: 0, c: 0, d: -1, tx: width, ty: height))
        case 270: context.concatenate(CGAffineTransform(a: 0, b: 1, c: -1, d: 0, tx: width, ty: 0))
        default: break
        }
        let area = turn % 180 == 0 ? CGSize(width: width, height: height) : CGSize(width: height, height: width)
        UIGraphicsPushContext(context)
        paint(area)
        UIGraphicsPopContext()
    }

    private func paint(_ area: CGSize) {
        UIColor(hex: front ? 0x2C5A78 : 0x3E3560).setFill()
        UIRectFill(CGRect(origin: .zero, size: area))
        UIColor(hex: front ? 0x3C7596 : 0x55488A).setFill()
        let floor = area.height * 0.62
        UIRectFill(CGRect(x: 0, y: floor, width: area.width, height: area.height - floor))
        let way = CGFloat(count % 150) / 150
        let ball = CGRect(x: way * area.width, y: floor - 60 - abs(sin(way * .pi * 4)) * area.height * 0.2, width: 90, height: 90)
        UIColor(hex: 0xF59E0B).setFill()
        UIBezierPath(ovalIn: ball).fill()

        let now = Date()
        let time = now.timeIntervalSince(Calendar.current.startOfDay(for: now))
        let clock = String(format: "%02d:%02d:%04.1f", Int(time) / 3600, Int(time) / 60 % 60, time.truncatingRemainder(dividingBy: 60))
        write(clock, 76, at: area.height * 0.18, in: area)
        write(front ? "Front test picture" : "Rear test picture", 34, at: area.height * 0.18 + 96, in: area)
        if let code {
            let side = min(area.width, area.height) * 0.5
            let box = CGRect(x: (area.width - side) / 2, y: (area.height - side) / 2, width: side, height: side)
            UIColor.white.setFill()
            UIRectFill(box.insetBy(dx: -24, dy: -24))
            UIGraphicsGetCurrentContext()?.interpolationQuality = .none
            UIImage(cgImage: code).draw(in: box)
        }
        stamp(Int(time * 1000), area)
    }

    private func write(_ text: String, _ size: CGFloat, at y: CGFloat, in area: CGSize) {
        let words = NSAttributedString(string: text, attributes: [
            .font: UIFont.monospacedDigitSystemFont(ofSize: size, weight: .bold), .foregroundColor: UIColor.white,
        ])
        words.draw(at: CGPoint(x: (area.width - words.size().width) / 2, y: y))
    }

    /// The time in milliseconds as 28 black and white fields, so that a viewer can measure the delay.
    private func stamp(_ milliseconds: Int, _ area: CGSize) {
        let field = area.width / 28
        for bit in 0 ..< 28 {
            (milliseconds >> (27 - bit) & 1 == 1 ? UIColor.white : .black).setFill()
            UIRectFill(CGRect(x: CGFloat(bit) * field, y: 0, width: field + 1, height: area.height * 0.04))
        }
    }
}

private let previewContext = CIContext()
private let previewQueue = DispatchQueue(label: "live.botparty.robot.testpreview", qos: .utility)

/// Shows the test picture where the camera would be.
final class TestPreview: UIView {
    private let source: TestPicture?
    private var timer: Timer?
    private var drawing = false

    init(_ source: TestPicture?, fills: Bool) {
        self.source = source
        super.init(frame: .zero)
        layer.contentsGravity = fills ? .resizeAspectFill : .resizeAspect
        layer.masksToBounds = true
    }

    @available(*, unavailable) required init?(coder _: NSCoder) { nil }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        timer?.invalidate()
        timer = nil
        guard window != nil else { return }
        timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.show() }
        }
    }

    /// Small and not on the main thread, because the Mac of the tests draws without a graphics chip.
    private func show() {
        guard !drawing, let (pixels, turn) = source?.latest else { return }
        drawing = true
        let shot = Shot(pixels: pixels, time: 0, turn: turn)
        previewQueue.async { [weak self] in
            let side: CGImagePropertyOrientation = switch shot.turn {
            case 90: .right
            case 180: .down
            case 270: .left
            default: .up
            }
            let image = CIImage(cvPixelBuffer: shot.pixels).oriented(side)
                .transformed(by: CGAffineTransform(scaleX: 0.5, y: 0.5))
            let picture = previewContext.createCGImage(image, from: image.extent)
            DispatchQueue.main.async {
                self?.layer.contents = picture
                self?.drawing = false
            }
        }
    }
}
