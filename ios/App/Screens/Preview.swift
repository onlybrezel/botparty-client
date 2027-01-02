import AVFoundation
import SwiftUI

/// The live picture. Costs nothing while it is not on the screen.
struct CameraPreview: View {
    let camera: PhoneCamera
    /// The scanner switches the camera on by itself.
    var keepsCameraOn = true

    var body: some View {
        PreviewLayer(camera: camera)
            .accessibilityHidden(true)
            .onAppear { if keepsCameraOn { camera.use(.preview, true) } }
            .onDisappear { if keepsCameraOn { camera.use(.preview, false) } }
    }
}

private struct PreviewLayer: UIViewRepresentable {
    let camera: PhoneCamera

    func makeUIView(context _: Context) -> UIView {
        #if SIMULATION
        TestPreview(camera.source as? TestPicture)
        #else
        LivePreview((camera.source as? CameraSource)?.session)
        #endif
    }

    func updateUIView(_: UIView, context _: Context) {}
}

private final class LivePreview: UIView {
    override static var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }

    init(_ session: AVCaptureSession?) {
        super.init(frame: .zero)
        (layer as? AVCaptureVideoPreviewLayer)?.videoGravity = .resizeAspectFill
        (layer as? AVCaptureVideoPreviewLayer)?.session = session
    }

    @available(*, unavailable) required init?(coder _: NSCoder) { nil }

    override func layoutSubviews() {
        super.layoutSubviews()
        turn()
        // The connection is not there before the camera runs.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in self?.turn() }
    }

    private func turn() {
        guard let connection = (layer as? AVCaptureVideoPreviewLayer)?.connection, connection.isVideoOrientationSupported,
              let orientation = window?.windowScene?.interfaceOrientation else { return }
        switch orientation {
        case .portraitUpsideDown: connection.videoOrientation = .portraitUpsideDown
        case .landscapeLeft: connection.videoOrientation = .landscapeLeft
        case .landscapeRight: connection.videoOrientation = .landscapeRight
        default: connection.videoOrientation = .portrait
        }
    }
}
