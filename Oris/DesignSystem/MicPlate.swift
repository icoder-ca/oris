import SwiftUI

/// The Oris microphone, a measured copy of the iOS 6 Siri button.
///
/// Proportions are taken off a capture of the original at 735 px across:
/// a 20 px silver rim, a 22 px black ring, then a spun-metal disc that
/// fills the rest (88.6%). The microphone is drawn in code to the old
/// shape: a tall outlined capsule head, a U-shaped yoke standing clear of
/// it, a short stem and a flat base.
///
/// At rest the head sits deep indigo. While listening it lights from
/// within, pink-white honeycomb at the centre fading to violet, as bright
/// as the voice is loud, and the light washes onto the disc. When
/// listening ends, a violet flare runs once round the black ring.
struct MicPlate: View {
    /// 0...1, how loud the room is right now.
    var level: Double
    var isLive: Bool
    var size: CGFloat = 92

    @State private var flare: Double = 0
    @State private var flareOpacity: Double = 0
    /// A slow breath of the same light the mic shows when live, so resting
    /// and listening are one animation that brightens with the voice.
    @State private var breathe = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// Lit like Siri the moment it listens, brighter still as the voice gets louder.
    private var energy: Double {
        isLive ? 0.62 + 0.38 * min(1, max(0, level)) : (breathe ? 0.2 : 0.04)
    }

    // Measured proportions of the original.
    private var rim: CGFloat { size * 0.027 }
    private var ring: CGFloat { size * 0.030 }
    private var disc: CGFloat { size - 2 * (rim + ring) }

    var body: some View {
        ZStack {
            // Light thrown past the button while it listens.
            Circle()
                .fill(OrisTheme.violet)
                .blur(radius: size * 0.2)
                .scaleEffect(1.0 + energy * 0.15)
                .opacity(energy * 0.2)

            // Silver rim.
            Circle()
                .fill(Self.rimMetal)
                .overlay {
                    Circle().fill(LinearGradient(colors: [.white.opacity(0.35), .clear, .white.opacity(0.18)], startPoint: .top, endPoint: .bottom))
                }
                .overlay { Circle().strokeBorder(.black.opacity(0.55), lineWidth: 0.6) }
                .shadow(color: .black.opacity(0.55), radius: size * 0.045, y: size * 0.025)

            // Black ring, with the thinking flare running inside it.
            Circle()
                .fill(Color(white: 0.055))
                .overlay {
                    Circle()
                        .strokeBorder(
                            AngularGradient(
                                stops: [
                                    .init(color: .clear, location: 0),
                                    .init(color: .clear, location: 0.70),
                                    .init(color: OrisTheme.violet.opacity(0.6), location: 0.93),
                                    .init(color: Color(red: 0.93, green: 0.85, blue: 1), location: 1),
                                ],
                                center: .center
                            ),
                            lineWidth: ring
                        )
                        .rotationEffect(.degrees(flare * 360 - 90))
                        .blur(radius: 1.2)
                        .opacity(flareOpacity)
                }
                .padding(rim)

            // Spun-metal disc.
            Circle()
                .fill(Self.discMetal)
                .overlay { Engravings(diameter: disc) }
                .overlay {
                    // Domed lighting across the face.
                    Circle().fill(RadialGradient(
                        colors: [.white.opacity(0.10), .clear, .black.opacity(0.12)],
                        center: UnitPoint(x: 0.45, y: 0.35), startRadius: 0, endRadius: disc * 0.6
                    ))
                }
                .overlay {
                    // The mic's light falling on the metal.
                    Circle().fill(RadialGradient(
                        colors: [OrisTheme.violet.opacity(0.75), OrisTheme.violet.opacity(0)],
                        center: UnitPoint(x: 0.53, y: 0.47), startRadius: 0, endRadius: disc * 0.6
                    ))
                    .blendMode(.overlay)
                    .opacity(energy)
                }
                .overlay {
                    // Bevel where the disc meets the black ring.
                    Circle().strokeBorder(
                        LinearGradient(colors: [.white.opacity(0.55), .white.opacity(0.08), .white.opacity(0.35)], startPoint: .top, endPoint: .bottom),
                        lineWidth: 0.8
                    )
                }
                .frame(width: disc, height: disc)

            OldMicrophone(size: size, energy: energy, isLive: isLive)
        }
        .frame(width: size, height: size)
        .animation(.smooth(duration: 0.12), value: level)
        .animation(.easeInOut(duration: 0.6), value: isLive)
        .onAppear {
            guard !reduceMotion else { return }
            withAnimation(.easeInOut(duration: 2.8).repeatForever(autoreverses: true)) { breathe = true }
        }
        .onChange(of: isLive) { _, live in
            guard !live, !reduceMotion else { return }
            runFlare()
        }
    }

    /// One lap of violet light round the ring, the way Siri thought.
    private func runFlare() {
        flare = 0
        withAnimation(.easeIn(duration: 0.15)) { flareOpacity = 1 }
        withAnimation(.easeInOut(duration: 1.1)) { flare = 1 }
        Task {
            try? await Task.sleep(for: .milliseconds(950))
            withAnimation(.easeOut(duration: 0.35)) { flareOpacity = 0 }
        }
    }

    // MARK: Metal

    /// Mature silver: highlights falling top-left and bottom-right of
    /// centre, shade at lower-left, never brighter than polished steel.
    static let discMetal = AngularGradient(
        stops: [
            .init(color: Color(white: 0.60), location: 0.00), // right
            .init(color: Color(white: 0.68), location: 0.08),
            .init(color: Color(white: 0.90), location: 0.15), // lower right streak
            .init(color: Color(white: 0.66), location: 0.23),
            .init(color: Color(white: 0.47), location: 0.32),
            .init(color: Color(white: 0.36), location: 0.40), // lower left shade
            .init(color: Color(white: 0.52), location: 0.50), // left
            .init(color: Color(white: 0.66), location: 0.59),
            .init(color: Color(white: 0.91), location: 0.67), // top streak
            .init(color: Color(white: 0.70), location: 0.76),
            .init(color: Color(white: 0.52), location: 0.87),
            .init(color: Color(white: 0.60), location: 1.00),
        ],
        center: .center
    )

    static let rimMetal = AngularGradient(
        stops: [
            .init(color: Color(white: 0.62), location: 0.00),
            .init(color: Color(white: 0.86), location: 0.14),
            .init(color: Color(white: 0.58), location: 0.30),
            .init(color: Color(white: 0.40), location: 0.42),
            .init(color: Color(white: 0.58), location: 0.52),
            .init(color: Color(white: 0.90), location: 0.68),
            .init(color: Color(white: 0.66), location: 0.82),
            .init(color: Color(white: 0.62), location: 1.00),
        ],
        center: .center
    )
}

// MARK: - Microphone

/// The pre-iOS 7 microphone, drawn to the original's proportions.
private struct OldMicrophone: View {
    let size: CGFloat
    let energy: Double
    let isLive: Bool

    // Measured, as fractions of the button's diameter, from its centre.
    private var headW: CGFloat { size * 0.205 }
    private var headH: CGFloat { size * 0.43 }
    private var headY: CGFloat { -size * 0.105 }
    private var outline: CGFloat { size * 0.016 }

    var body: some View {
        ZStack {
            Group {
                yoke
                stem
                base
            }
            // Pressed into the metal: a lip of light below each piece.
            .shadow(color: .white.opacity(0.45), radius: 0, y: 0.8)

            head
                .shadow(color: .white.opacity(0.35), radius: 0, y: 0.8)
        }
        .frame(width: size, height: size)
    }

    // MARK: Head

    private var head: some View {
        let inner = CGSize(width: headW - outline * 2, height: headH - outline * 2)
        return ZStack {
            Capsule().fill(Color(red: 0.10, green: 0.08, blue: 0.15))

            ZStack {
                // At rest: midnight iris into plum, with a rose ember at the base.
                LinearGradient(
                    stops: [
                        .init(color: Color(red: 0.42, green: 0.40, blue: 0.95), location: 0),
                        .init(color: Color(red: 0.26, green: 0.17, blue: 0.62), location: 0.45),
                        .init(color: Color(red: 0.20, green: 0.08, blue: 0.38), location: 0.78),
                        .init(color: Color(red: 0.52, green: 0.16, blue: 0.46), location: 1),
                    ],
                    startPoint: .top, endPoint: .bottom
                )

                // Lit: violet glass with a hot pink-white core.
                ZStack {
                    RadialGradient(
                        colors: [
                            Color(red: 1.0, green: 0.84, blue: 1.0),
                            Color(red: 1.0, green: 0.66, blue: 1.0),
                            Color(red: 0.78, green: 0.36, blue: 1.0),
                            Color(red: 0.42, green: 0.16, blue: 0.86),
                            Color(red: 0.18, green: 0.08, blue: 0.45),
                        ],
                        // The glow sits low; the top of the head stays dark glass.
                        center: UnitPoint(x: 0.5, y: 0.64), startRadius: 0, endRadius: inner.height * 0.62
                    )
                    // The mesh: bright cells with a darker lattice between them.
                    Honeycomb(cell: size * 0.034, size: inner)
                        .foregroundStyle(Color(red: 0.62, green: 0.28, blue: 0.88))
                        .mask(RadialGradient(colors: [.white, .white.opacity(0.8), .clear], center: UnitPoint(x: 0.5, y: 0.64), startRadius: 0, endRadius: inner.height * 0.45))
                        .blendMode(.multiply)
                        .opacity(0.6)
                    // Hot pink core.
                    Ellipse()
                        .fill(Color(red: 1, green: 0.62, blue: 1))
                        .frame(width: inner.width * 0.9, height: inner.height * 0.55)
                        .offset(y: inner.height * 0.12)
                        .blur(radius: inner.width * 0.18)
                        .blendMode(.plusLighter)
                        .opacity(0.15 + 0.3 * energy)
                }
                .opacity(energy)

                // Glass gloss: a bright sliver down the upper right.
                Capsule()
                    .fill(LinearGradient(colors: [.white.opacity(0.55), .white.opacity(0)], startPoint: .topTrailing, endPoint: .center))
                    .frame(width: inner.width * 0.5, height: inner.height * 0.62)
                    .offset(x: inner.width * 0.2, y: -inner.height * 0.12)
                    .blendMode(.screen)
            }
            .clipShape(.capsule)
            .frame(width: inner.width, height: inner.height)
            .overlay {
                Capsule()
                    .strokeBorder(OrisTheme.violet.opacity(0.35 * energy), lineWidth: 1)
                    .frame(width: inner.width, height: inner.height)
            }
        }
        .frame(width: headW, height: headH)
        .shadow(color: Color(red: 0.75, green: 0.40, blue: 1.0).opacity(energy * 0.9), radius: size * 0.08 * energy)
        .offset(y: headY)
    }

    // MARK: Yoke, stem, base

    private var yoke: some View {
        let t = size * 0.034
        let outerW = size * 0.36
        let r = (outerW - t) / 2
        let top = -size * 0.11
        let bottomOuter = size * 0.19
        let arcY = bottomOuter - t / 2 - r

        return Path { p in
            p.move(to: CGPoint(x: -r, y: top))
            p.addLine(to: CGPoint(x: -r, y: arcY))
            p.addArc(center: CGPoint(x: 0, y: arcY), radius: r, startAngle: .degrees(180), endAngle: .degrees(0), clockwise: true)
            p.addLine(to: CGPoint(x: r, y: top))
        }
        .offsetBy(dx: size / 2, dy: size / 2)
        .stroke(yokeFill, style: StrokeStyle(lineWidth: t, lineCap: .butt))
        // The head's light catching the holder.
        .shadow(color: OrisTheme.violet.opacity(energy * 0.85), radius: size * 0.022)
    }

    private var yokeFill: LinearGradient {
        LinearGradient(
            colors: [
                Color(red: 0.12 + 0.18 * energy, green: 0.10, blue: 0.20 + 0.45 * energy),
                Color(red: 0.10, green: 0.08, blue: 0.16),
            ],
            startPoint: .top, endPoint: .bottom
        )
    }

    private var stem: some View {
        Rectangle()
            .fill(LinearGradient(colors: [Color(white: 0.14), Color(white: 0.08)], startPoint: .leading, endPoint: .trailing))
            .frame(width: size * 0.036, height: size * 0.09)
            .offset(y: size * 0.23)
    }

    private var base: some View {
        Rectangle()
            .fill(LinearGradient(colors: [Color(white: 0.18), Color(white: 0.07)], startPoint: .top, endPoint: .bottom))
            .overlay(alignment: .top) {
                Rectangle().fill(.white.opacity(0.22)).frame(height: 0.6)
            }
            .frame(width: size * 0.22, height: size * 0.036)
            .offset(y: size * 0.285)
    }
}

// MARK: - Textures

/// Fine circular engravings of turned metal, as on the Siri disc.
/// Drawn once per size; the live mic only moves the light over them.
private struct Engravings: View {
    let diameter: CGFloat

    var body: some View {
        Image(uiImage: RenderCache.image("engravings-\(diameter)", size: CGSize(width: diameter, height: diameter)) {
            Canvas { context, size in
                let c = CGPoint(x: size.width / 2, y: size.height / 2)
                let maxR = min(size.width, size.height) / 2
                var r: CGFloat = 0.8
                var i = 0
                while r < maxR {
                    let path = Path(ellipseIn: CGRect(x: c.x - r, y: c.y - r, width: r * 2, height: r * 2))
                    let n = CGFloat((i &* 2_654_435_761) % 97) / 97
                    let color: Color = i % 3 == 0 ? .black.opacity(0.012 + n * 0.022) : .white.opacity(0.01 + n * 0.03)
                    context.stroke(path, with: .color(color), lineWidth: 0.45)
                    r += 0.4 + n * 0.35
                    i += 1
                }
            }
        })
        .resizable()
        .clipShape(.circle)
        .allowsHitTesting(false)
    }
}

/// The hexagon mesh glowing inside a lit Siri mic, drawn once per size.
private struct Honeycomb: View {
    var cell: CGFloat
    var size: CGSize

    var body: some View {
        Image(uiImage: RenderCache.image("honeycomb-\(cell)-\(size.width)x\(size.height)", size: size) {
            Canvas { context, area in
                let r = cell / 2
                let w = sqrt(3) * r
                var y: CGFloat = 0
                var row = 0
                while y < area.height + r {
                    var x: CGFloat = row.isMultiple(of: 2) ? 0 : w / 2
                    while x < area.width + w {
                        var hex = Path()
                        for k in 0..<6 {
                            let a = CGFloat(k) * .pi / 3 + .pi / 6
                            let p = CGPoint(x: x + cos(a) * r * 0.86, y: y + sin(a) * r * 0.86)
                            k == 0 ? hex.move(to: p) : hex.addLine(to: p)
                        }
                        hex.closeSubpath()
                        context.stroke(hex, with: .color(.white), lineWidth: max(0.5, cell * 0.14))
                        x += w
                    }
                    y += r * 1.5
                    row += 1
                }
            }
        })
        .renderingMode(.template)
        .resizable()
    }
}

#Preview {
    HStack(spacing: 30) {
        MicPlate(level: 0, isLive: false, size: 140)
        MicPlate(level: 0.8, isLive: true, size: 140)
    }
    .padding(40)
    .background(Linen(dark: true))
}
