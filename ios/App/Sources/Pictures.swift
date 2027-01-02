import CoreImage
import CoreVideo
import RobotKit
import VideoToolbox
import Vision

/// Changes the size of pictures with the hardware of the phone.
final class Scaler {
    private var session: VTPixelTransferSession?
    private var pool: CVPixelBufferPool?
    private var size = (width: 0, height: 0)

    /// Cuts off what does not fit, so that nothing is distorted.
    func scale(_ pixels: CVPixelBuffer, to wanted: (width: Int, height: Int)) -> CVPixelBuffer? {
        let format = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        if CVPixelBufferGetWidth(pixels) == wanted.width, CVPixelBufferGetHeight(pixels) == wanted.height,
           CVPixelBufferGetPixelFormatType(pixels) == format { return pixels }
        if session == nil {
            VTPixelTransferSessionCreate(allocator: nil, pixelTransferSessionOut: &session)
            if let session {
                VTSessionSetProperty(session, key: kVTPixelTransferPropertyKey_ScalingMode, value: kVTScalingMode_Trim)
            }
        }
        if pool == nil || size != wanted {
            size = wanted
            pool = nil
            CVPixelBufferPoolCreate(nil, nil, [
                kCVPixelBufferPixelFormatTypeKey: format,
                kCVPixelBufferWidthKey: wanted.width,
                kCVPixelBufferHeightKey: wanted.height,
                kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any],
            ] as [CFString: Any] as CFDictionary, &pool)
        }
        guard let session, let pool else { return nil }
        var result: CVPixelBuffer?
        CVPixelBufferPoolCreatePixelBuffer(nil, pool, &result)
        guard let result, VTPixelTransferSessionTransferImage(session, from: pixels, to: result) == noErr else { return nil }
        return result
    }
}

/// Looks for QR codes, in as many pictures as it can manage.
final class CodeReader: @unchecked Sendable {
    private let queue = DispatchQueue(label: "live.botparty.robot.codes", qos: .userInitiated)
    private let lock = NSLock()
    private var busy = false
    private var handler: ((String) -> Void)?
    private var hasFailed = false // only used on the queue

    var onText: ((String) -> Void)? {
        get { lock.withLock { handler } }
        set { lock.withLock { handler = newValue } }
    }

    func read(_ pixels: CVPixelBuffer) {
        let free = lock.withLock {
            defer { busy = true }
            return !busy
        }
        guard free else { return }
        queue.async {
            for text in self.codes(in: pixels) { self.onText?(text) }
            self.queue.asyncAfter(deadline: .now() + 0.08) { self.lock.withLock { self.busy = false } }
        }
    }

    private func codes(in pixels: CVPixelBuffer) -> [String] {
        let request = VNDetectBarcodesRequest()
        request.symbologies = [.qr]
        do {
            try VNImageRequestHandler(cvPixelBuffer: pixels).perform([request])
        } catch {
            if !hasFailed { RobotLog.warn("The code reader failed (\((error as NSError).code))") }
            hasFailed = true
        }
        let found = request.results?.compactMap(\.payloadStringValue) ?? []
        #if targetEnvironment(simulator)
        // Vision needs a chip that the simulator does not have.
        if found.isEmpty {
            let detector = CIDetector(ofType: CIDetectorTypeQRCode, context: nil, options: nil)
            let features = detector?.features(in: CIImage(cvPixelBuffer: pixels)) ?? []
            return features.compactMap { ($0 as? CIQRCodeFeature)?.messageString }
        }
        #endif
        return found
    }
}
