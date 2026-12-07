import SwiftUI

/// An emoji cut out like a vinyl sticker: white die-cut edge, soft drop
/// shadow, a slight tilt. Stickers can float gently and pop when tapped.
struct Sticker: View {
    let emoji: String
    var size: CGFloat = 44
    var tilt: Double = -6
    var floats = false
    /// Change this value to make the sticker pop.
    var bounce: Int = 0

    @State private var bob = false
    @State private var popped = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(_ emoji: String, size: CGFloat = 44, tilt: Double = -6, floats: Bool = false, bounce: Int = 0) {
        self.emoji = emoji
        self.size = size
        self.tilt = tilt
        self.floats = floats
        self.bounce = bounce
    }

    var body: some View {
        // The die-cut art is drawn once per emoji and size, then reused.
        Image(uiImage: RenderCache.image("sticker-\(emoji)-\(size)", size: CGSize(width: size * 1.5, height: size * 1.5)) {
            StickerFace(emoji: emoji, size: size)
        })
        .resizable()
        .frame(width: size * 1.5, height: size * 1.5)
        .frame(width: size * 1.3, height: size * 1.3)
        .scaleEffect(popped ? 1.24 : 1)
        .rotationEffect(.degrees(tilt + (popped ? 9 : 0)))
        .offset(y: floats ? (bob ? -3 : 3) : 0)
        .onAppear {
            guard floats, !reduceMotion else { return }
            let delay = Double(abs(emoji.unicodeScalars.reduce(0) { $0 &+ Int($1.value) }) % 9) * 0.14
            withAnimation(.easeInOut(duration: 2.4).repeatForever(autoreverses: true).delay(delay)) {
                bob = true
            }
        }
        .onChange(of: bounce) {
            withAnimation(.spring(duration: 0.16, bounce: 0.4)) { popped = true }
            Task {
                try? await Task.sleep(for: .milliseconds(150))
                withAnimation(.spring(duration: 0.55, bounce: 0.68)) { popped = false }
            }
        }
        .accessibilityHidden(true)
    }
}

/// Three dots that ripple while a turn is still being heard.
struct ListeningDots: View {
    var color: Color

    var body: some View {
        TimelineView(.animation) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            HStack(spacing: 3) {
                ForEach(0..<3, id: \.self) { i in
                    Circle()
                        .fill(color)
                        .frame(width: 5, height: 5)
                        .opacity(0.35 + 0.65 * abs(sin(t * 3.2 - Double(i) * 0.6)))
                }
            }
        }
        .accessibilityLabel("Listening")
    }
}

/// Live level bars shown inside the mic orb.
struct WaveformBars: View {
    var level: Double
    var color: Color = .white

    var body: some View {
        TimelineView(.animation) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            HStack(spacing: 4) {
                ForEach(0..<5, id: \.self) { i in
                    let wobble = 0.5 + 0.5 * abs(sin(t * 6.5 + Double(i) * 1.25))
                    Capsule()
                        .fill(color)
                        .frame(width: 5, height: 8 + 28 * max(0.12, level) * wobble)
                }
            }
            .frame(height: 40)
        }
        .accessibilityHidden(true)
    }
}

/// The sticker art itself: the glyph's silhouette pushed out in white all
/// round, then the glyph, then a soft shadow. Only ever drawn into the cache.
private struct StickerFace: View {
    let emoji: String
    let size: CGFloat

    private var glyph: some View {
        Text(verbatim: emoji)
            .font(.system(size: size))
            .fixedSize()
    }

    var body: some View {
        let edge = max(1.5, size * 0.075)
        ZStack {
            ForEach(0..<14, id: \.self) { step in
                let angle = Double(step) / 14 * 2 * .pi
                Color.white
                    .frame(width: size * 1.5, height: size * 1.5)
                    .mask(glyph)
                    .offset(x: cos(angle) * edge, y: sin(angle) * edge)
            }
            glyph
        }
        .frame(width: size * 1.3, height: size * 1.3)
        .compositingGroup()
        .shadow(color: .black.opacity(0.20), radius: size * 0.07, y: size * 0.05)
        .frame(width: size * 1.5, height: size * 1.5)
    }
}
