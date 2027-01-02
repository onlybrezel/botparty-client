import AVFoundation
import SwiftUI

/// The live picture. Costs nothing while it is not on the screen.
struct CameraPreview: View {
    let camera: PhoneCamera
    /// The scanner fills the screen and switches the camera on by itself. Otherwise all of the picture is shown, as
    /// the viewers see it.
    var scanning = false

    var body: some View {
        PreviewLayer(camera: camera, fills: scanning)
            .accessibilityHidden(true)
            .onAppear { if !scanning { camera.use(.preview, true) } }
            .onDisappear { if !scanning { camera.use(.preview, false) } }
    }
}

private struct PreviewLayer: UIViewRepresentable {
    let camera: PhoneCamera
    let fills: Bool

    func makeUIView(context _: Context) -> UIView {
        #if SIMULATION
        TestPreview(camera.source as? TestPicture, fills: fills)
        #else
        LivePreview((camera.source as? CameraSource)?.session, fills: fills)
        #endif
    }

    func updateUIView(_: UIView, context _: Context) {}
}

private final class LivePreview: UIView {
    override static var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }

    init(_ session: AVCaptureSession?, fills: Bool) {
        super.init(frame: .zero)
        (layer as? AVCaptureVideoPreviewLayer)?.videoGravity = fills ? .resizeAspectFill : .resizeAspect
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
