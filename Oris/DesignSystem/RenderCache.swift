import SwiftUI
import UIKit

/// Draws an expensive, unchanging view once and hands back the bitmap.
///
/// Stickers (fifteen layered glyphs each), the linen weave (a thousand
/// strokes) and the mic's engravings never change once drawn, so they are
/// rendered here a single time per size and then shown as plain images.
/// Scrolling, sheets and the live mic then cost almost nothing to redraw.
@MainActor
enum RenderCache {
    private static var images: [String: UIImage] = [:]

    static func image(_ key: String, size: CGSize, @ViewBuilder content: () -> some View) -> UIImage {
        if let cached = images[key] { return cached }
        let renderer = ImageRenderer(content: content().frame(width: size.width, height: size.height))
        renderer.scale = 3
        let image = renderer.uiImage ?? UIImage()
        images[key] = image
        return image
    }
}
