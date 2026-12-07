import SwiftUI
import UIKit

// Oris is black, white and dark grey. The page stays quiet so the words
// carry it; the only colour in the app lives inside the microphone, and
// only while someone is speaking.

extension Color {
    /// A colour that follows the system appearance without an asset catalog entry.
    /// SwiftUI resolves colours off the main thread, so the provider must not
    /// be tied to the main actor.
    nonisolated init(light: Color, dark: Color) {
        let l = UIColor(light)
        let d = UIColor(dark)
        self.init(uiColor: UIColor { @Sendable traits in
            traits.userInterfaceStyle == .dark ? d : l
        })
    }
}

enum OrisTheme {
    // Surfaces
    static let page = Color(
        light: Color(white: 0.955),
        dark: Color(white: 0.15)
    )
    static let tile = Color(
        light: .white,
        dark: Color(white: 0.170)
    )
    static let ink = Color(
        light: Color(white: 0.070),
        dark: Color(white: 0.960)
    )
    static let onInk = Color(
        light: .white,
        dark: Color(white: 0.070)
    )
    static let graphite = Color(light: Color(white: 0.44), dark: Color(white: 0.64))
    static let hairline = Color(light: .black.opacity(0.08), dark: .white.opacity(0.11))

    /// Siri violet: the mic's fill, and the one accent the app allows.
    static let violet = Color(red: 0.58, green: 0.40, blue: 1.0)

    /// The one place colour is allowed: the live microphone.
    static let spectrum: [Color] = [
        Color(red: 0.20, green: 0.86, blue: 1.00),
        Color(red: 0.30, green: 0.46, blue: 1.00),
        Color(red: 0.64, green: 0.36, blue: 1.00),
        Color(red: 1.00, green: 0.30, blue: 0.62),
        Color(red: 1.00, green: 0.60, blue: 0.24),
        Color(red: 0.20, green: 0.86, blue: 1.00),
    ]

    // Shape
    static let cardRadius: CGFloat = 30
    static let tileRadius: CGFloat = 22
    static let gutter: CGFloat = 20
}

extension Speaker {
    /// You are ink, they are graphite: told apart by weight, not hue.
    var color: Color {
        switch self {
        case .you: OrisTheme.ink
        case .them: OrisTheme.graphite
        }
    }

    var gradient: LinearGradient {
        switch self {
        case .you:
            LinearGradient(
                colors: [Color(light: Color(white: 0.34), dark: .white), Color(light: Color(white: 0.06), dark: Color(white: 0.74))],
                startPoint: .topLeading, endPoint: .bottomTrailing
            )
        case .them:
            LinearGradient(
                colors: [Color(light: Color(white: 0.66), dark: Color(white: 0.70)), Color(light: Color(white: 0.42), dark: Color(white: 0.44))],
                startPoint: .topLeading, endPoint: .bottomTrailing
            )
        }
    }

    var label: String {
        switch self {
        case .you: "You"
        case .them: "Them"
        }
    }
}

// MARK: - Type

/// Oris is set in Helvetica Neue, the face classic Siri spoke in on iOS 6.
/// Large lines go Light, like "What can I help you with?"; headers go Bold.
/// Scripts it doesn't cover (Arabic, Urdu, Hindi, Chinese) fall back to
/// the system's own face for that script.
extension Font {
    /// Display face: big lines and every translated line.
    static func orisDisplay(_ style: Font.TextStyle, weight: Font.Weight = .regular) -> Font {
        let name: String = switch weight {
        case .ultraLight, .thin: "HelveticaNeue-Thin"
        case .light, .regular, .medium: "HelveticaNeue-Light"
        case .semibold: "HelveticaNeue-Medium"
        default: "HelveticaNeue-Bold"
        }
        return .custom(name, size: baseSize(style), relativeTo: style)
    }

    /// Label face: chips, tiles, buttons, numerals.
    static func orisLabel(_ style: Font.TextStyle, weight: Font.Weight = .medium) -> Font {
        oris(baseSize(style), weight: weight, relativeTo: style)
    }

    static func oris(_ size: CGFloat, weight: Font.Weight = .regular, relativeTo style: Font.TextStyle = .body) -> Font {
        .custom(helveticaName(weight), size: size, relativeTo: style)
    }

    static func helveticaName(_ weight: Font.Weight) -> String {
        switch weight {
        case .ultraLight, .thin: "HelveticaNeue-Thin"
        case .light: "HelveticaNeue-Light"
        case .regular: "HelveticaNeue"
        case .medium, .semibold: "HelveticaNeue-Medium"
        default: "HelveticaNeue-Bold"
        }
    }

    private static func baseSize(_ style: Font.TextStyle) -> CGFloat {
        switch style {
        case .largeTitle: 34
        case .title: 28
        case .title2: 22
        case .title3: 20
        case .headline, .body: 17
        case .callout: 16
        case .subheadline: 15
        case .footnote: 13
        case .caption: 12
        case .caption2: 11
        default: 17
        }
    }
}

// MARK: - Backdrop

/// The iOS 6 Siri linen: fine threads woven both ways across a graphite
/// ground. Dark mode gets the real thing; light mode a pale, translucent
/// version of the same weave.
struct OrisBackdrop: View {
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Linen(dark: scheme == .dark)
            .ignoresSafeArea()
    }
}

struct Linen: View {
    var dark: Bool

    /// One seamless 300 pt tile of the weave, drawn once per appearance.
    private static let tile: CGFloat = 300

    var body: some View {
        ZStack {
            LinearGradient(
                colors: dark
                    ? [Color(red: 0.235, green: 0.243, blue: 0.265), Color(red: 0.160, green: 0.164, blue: 0.180)]
                    : [Color(white: 0.945), Color(red: 0.865, green: 0.872, blue: 0.885)],
                startPoint: .top, endPoint: .bottom
            )
            Image(uiImage: RenderCache.image("linen-cloth4-\(dark)", size: CGSize(width: Self.tile, height: Self.tile)) {
                Weave(dark: dark, tile: Self.tile)
            })
            .resizable(resizingMode: .tile)
            RadialGradient(
                colors: [.clear, .black.opacity(dark ? 0.26 : 0.06)],
                center: UnitPoint(x: 0.5, y: 0.4), startRadius: 120, endRadius: 650
            )
        }
        .accessibilityHidden(true)
    }
}

/// The iOS 6 linen, drawn the way the real cloth looks up close: short
/// threads of random length scattered across and down, some a little
/// lighter than the cloth, some a little darker, overlapping. Seeded, so
/// it is the same every launch, and wrapped at the edges so tiles meet
/// without a seam.
private struct Weave: View {
    let dark: Bool
    let tile: CGFloat

    var body: some View {
        Canvas { context, size in
            var rng = SeededRandom(seed: 0x05_11_C0DE)
            let threads = Int(tile * tile / 13)
            for i in 0..<threads {
                let across = i.isMultiple(of: 2)
                let along = rng.next() * tile
                let at = rng.next() * tile
                let length = 5 + pow(rng.next(), 2) * 34
                let width = 0.4 + rng.next() * 0.45
                let light = rng.next() < 0.45
                let strength = rng.next()
                let color: Color = light
                    ? .white.opacity(dark ? 0.008 + strength * 0.026 : 0.06 + strength * 0.16)
                    : .black.opacity(dark ? 0.035 + strength * 0.08 : 0.01 + strength * 0.026)

                // Draw the thread, and again shifted by a tile where it runs off an edge.
                for shift in [-tile, 0, tile] {
                    let start = along + shift
                    guard start + length > 0, start < tile else { continue }
                    let rect = across
                        ? CGRect(x: start, y: at, width: length, height: width)
                        : CGRect(x: at, y: start, width: width, height: length)
                    context.fill(Path(rect), with: .color(color))
                }
            }
        }
        // Real cloth has soft edges, not scratches.
        .blur(radius: 0.3)
    }
}

/// A small deterministic generator, so the cloth never changes between launches.
private struct SeededRandom {
    private var state: UInt64

    init(seed: UInt64) { state = seed }

    /// 0..<1
    mutating func next() -> CGFloat {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        z ^= z >> 31
        return CGFloat(z >> 11) / CGFloat(1 << 53)
    }
}

// MARK: - Mark

/// The Oris mark: two voices overlapping.
struct OrisMark: View {
    var size: CGFloat = 30
    @State private var breathe = false

    var body: some View {
        ZStack {
            Circle()
                .fill(Speaker.you.gradient)
                .frame(width: size * 0.68, height: size * 0.68)
                .offset(x: breathe ? -size * 0.15 : -size * 0.19)
            Circle()
                .fill(Speaker.them.gradient)
                .frame(width: size * 0.68, height: size * 0.68)
                .offset(x: breathe ? size * 0.15 : size * 0.19)
                .blendMode(.multiply)
        }
        .compositingGroup()
        .frame(width: size * 1.1, height: size)
        .onAppear {
            withAnimation(.easeInOut(duration: 2.6).repeatForever(autoreverses: true)) {
                breathe = true
            }
        }
        .accessibilityHidden(true)
    }
}

// MARK: - Tile

extension View {
    /// Solid content surface. Glass is kept for controls that float above content.
    func orisTile(radius: CGFloat = OrisTheme.tileRadius) -> some View {
        background {
            RoundedRectangle(cornerRadius: radius, style: .continuous)
                .fill(OrisTheme.tile)
                .shadow(color: .black.opacity(0.06), radius: 14, y: 6)
        }
        .overlay {
            RoundedRectangle(cornerRadius: radius, style: .continuous)
                .strokeBorder(OrisTheme.hairline)
        }
    }
}
