import SwiftUI

extension Language {
    /// "They speak: Auto". Oris works out the other person's language from
    /// their first words. Only ever the target side, and only on Oris cloud.
    nonisolated static let auto = Language(id: "auto", name: "Auto", nativeName: "Any language", flag: "🌐", canSpeak: false, canHear: false)

    nonisolated var isAuto: Bool { id == "auto" }
}

/// The face of Auto on the pair card: a glass orb with the world's flags in
/// orbit round it, some passing behind. It is what "any language" looks like.
struct AutoOrb: View {
    var size: CGFloat = 62
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let flags = ["🇯🇵", "🇫🇷", "🇧🇷", "🇰🇷", "🇮🇳", "🇸🇦"]

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30, paused: reduceMotion)) { timeline in
            let t = reduceMotion ? 0 : timeline.date.timeIntervalSinceReferenceDate
            ZStack {
                ForEach(Array(Self.flags.enumerated()), id: \.offset) { index, flag in
                    let angle = t * 0.7 + Double(index) / Double(Self.flags.count) * 2 * .pi
                    // A tilted ring: wide across, shallow up and down.
                    let depth = sin(angle)
                    Text(verbatim: flag)
                        .font(.system(size: size * 0.24))
                        .scaleEffect(0.75 + 0.35 * (depth + 1) / 2)
                        .opacity(0.45 + 0.55 * (depth + 1) / 2)
                        .offset(x: cos(angle) * size * 0.62, y: depth * size * 0.2 - cos(angle) * size * 0.08)
                        .zIndex(depth > 0 ? 2 : 0)
                }
                orb.zIndex(1)
            }
        }
        .frame(width: size * 1.55, height: size * 1.05)
        .accessibilityHidden(true)
    }

    private var orb: some View {
        Circle()
            .fill(
                RadialGradient(
                    colors: [.white.opacity(0.95), OrisTheme.violet.opacity(0.55), OrisTheme.violet.opacity(0.9)],
                    center: UnitPoint(x: 0.35, y: 0.28), startRadius: 0, endRadius: size * 0.62
                )
            )
            .overlay {
                Image(systemName: "waveform")
                    .font(.system(size: size * 0.3, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.95))
                    .symbolEffect(.variableColor.iterative, options: .repeating)
            }
            .overlay { Circle().strokeBorder(.white.opacity(0.6), lineWidth: 1) }
            .frame(width: size * 0.74, height: size * 0.74)
            .shadow(color: OrisTheme.violet.opacity(0.45), radius: 12, y: 4)
    }
}

/// The Auto choice at the top of "They speak".
struct AutoLanguageTile: View {
    var isSelected: Bool

    var body: some View {
        HStack(spacing: 6) {
            AutoOrb(size: 44)
            VStack(alignment: .leading, spacing: 2) {
                Text("Auto-detect")
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                Text("Just talk. Oris works out their language from the first words.")
                    .font(.orisLabel(.caption, weight: .regular))
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .multilineTextAlignment(.leading)
            }
            Spacer(minLength: 4)
            if isSelected {
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 20))
                    .foregroundStyle(OrisTheme.violet)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .glassEffect(isSelected ? .regular.tint(OrisTheme.violet.opacity(0.18)).interactive() : .regular.interactive(), in: .rect(cornerRadius: 22, style: .continuous))
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}
