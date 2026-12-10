import SwiftUI

/// The interpreting models you can choose between. Code names are ours;
/// what's underneath can change without the names changing.
enum OrisModel: String, CaseIterable, Identifiable {
    /// Oris picks: the best cloud model for the pair, or the iPhone when
    /// there's no signal or no minutes.
    case auto
    /// Soniox: the all-rounder, strongest across accents and 60+ languages.
    case atlas
    /// Alibaba Qwen live-translate: built for Mandarin, Cantonese, Japanese, Korean.
    case jade
    /// Apple's models on the iPhone.
    case device

    static let key = "oris.engine"

    var id: String { rawValue }

    static var current: OrisModel {
        OrisModel(rawValue: UserDefaults.standard.string(forKey: key) ?? "") ?? .auto
    }

    var emoji: String {
        switch self {
        case .auto: "✨"
        case .atlas: "🇺🇸"
        case .jade: "🇨🇳"
        case .device: "📱"
        }
    }

    var name: String {
        switch self {
        case .auto: "Auto"
        case .atlas: "Atlas"
        case .jade: "Jade"
        case .device: "On iPhone"
        }
    }

    var line: String {
        switch self {
        case .auto: "Oris picks the best model for each conversation"
        case .atlas: "Every accent, 60+ languages. The all-rounder"
        case .jade: "Fastest for Mandarin, Cantonese, Japanese, Korean"
        case .device: "Apple’s built-in models. Free, private, works offline"
        }
    }

    /// What the server is asked for. Nil means the cloud isn't used.
    var serverName: String? {
        switch self {
        case .auto: "auto"
        case .atlas: "soniox"
        case .jade: "qwen"
        case .device: nil
        }
    }

    /// Jade goes live when the server gains its connection to Alibaba.
    var isAvailable: Bool { self != .jade }
}

/// The model in use, as a small glass chip. Tap it and everything behind
/// blurs and falls back while the choices lift forward.
struct ModelChip: View {
    @Environment(AppRouter.self) private var router
    @AppStorage(OrisModel.key) private var stored = OrisModel.auto.rawValue

    private var model: OrisModel { OrisModel(rawValue: stored) ?? .auto }

    var body: some View {
        Button {
            withAnimation(.spring(duration: 0.45, bounce: 0.25)) { router.pickingModel = true }
        } label: {
            HStack(spacing: 6) {
                Text(verbatim: model.emoji).font(.system(size: 14))
                    .id(model)
                    .transition(.scale(scale: 0.4).combined(with: .opacity))
                Text(model.name)
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                    .contentTransition(.numericText())
                Image(systemName: "chevron.up.chevron.down")
                    .font(.system(size: 9, weight: .heavy))
                    .foregroundStyle(.secondary)
            }
            .padding(.horizontal, 13)
            .frame(height: 44)
            .glassEffect(.regular.interactive(), in: .capsule)
            .animation(.spring(duration: 0.45, bounce: 0.3), value: model)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Model: \(model.name)")
        .accessibilityHint("Chooses the interpreting model")
    }
}

/// Laid over the whole app. The app behind is blurred and pushed back by
/// the root view; this draws the choices on glass.
struct ModelPickerOverlay: View {
    @Environment(AppRouter.self) private var router
    @AppStorage(OrisModel.key) private var stored = OrisModel.auto.rawValue
    @State private var shown = false
    /// Set once a choice is made or the backdrop is tapped: the way out
    /// has started, so further taps do nothing.
    @State private var leaving = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ZStack {
            Rectangle()
                .fill(.ultraThinMaterial)
                .ignoresSafeArea()
                .onTapGesture { close() }

            VStack(alignment: .leading, spacing: 12) {
                Text("INTERPRETING MODEL")
                    .font(.oris(11, weight: .bold, relativeTo: .caption2))
                    .tracking(1.8)
                    .foregroundStyle(.secondary)
                    .padding(.leading, 6)
                    .opacity(shown ? 1 : 0)
                    .animation(.easeOut(duration: 0.2), value: shown)

                GlassEffectContainer(spacing: 10) {
                    VStack(spacing: 10) {
                        ForEach(Array(OrisModel.allCases.enumerated()), id: \.element) { index, model in
                            let chosen = model.rawValue == stored
                            row(model)
                                // In: each row drops into place, one after another.
                                // Out: the others fall away first and the chosen
                                // one holds a beat, then follows them.
                                .scaleEffect(shown ? 1 : (leaving ? 0.92 : 0.86))
                                .opacity(shown ? 1 : 0)
                                .offset(y: shown ? 0 : (leaving ? 10 : -18))
                                .animation(
                                    leaving
                                        ? .easeIn(duration: 0.18).delay(chosen ? 0.09 : 0)
                                        : .spring(duration: 0.5, bounce: 0.32).delay(Double(index) * 0.045),
                                    value: shown
                                )
                        }
                    }
                }
            }
            .padding(.horizontal, OrisTheme.gutter)
        }
        .onAppear { shown = true }
        .sensoryFeedback(.impact(weight: .medium), trigger: shown)
        .sensoryFeedback(.selection, trigger: stored)
        .accessibilityAddTraits(.isModal)
    }

    private func row(_ model: OrisModel) -> some View {
        let selected = model.rawValue == stored
        return Button {
            guard model.isAvailable, !leaving else { return }
            let changed = stored != model.rawValue
            stored = model.rawValue
            // Long enough to see the tick land on a new choice.
            close(after: changed ? 260 : 60)
        } label: {
            HStack(spacing: 14) {
                ModelEmblem(model: model, size: 40)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 8) {
                        Text(model.name)
                            .font(.orisDisplay(.title3, weight: .semibold))
                            .foregroundStyle(OrisTheme.ink)
                        if !model.isAvailable {
                            Text("SOON")
                                .font(.oris(9, weight: .bold, relativeTo: .caption2))
                                .tracking(0.8)
                                .foregroundStyle(OrisTheme.onInk)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 3)
                                .background(OrisTheme.ink.opacity(0.7), in: .capsule)
                        }
                    }
                    Text(model.line)
                        .font(.orisLabel(.footnote, weight: .regular))
                        .foregroundStyle(OrisTheme.graphite)
                        .fixedSize(horizontal: false, vertical: true)
                        .multilineTextAlignment(.leading)
                }
                Spacer(minLength: 4)
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 22))
                    .foregroundStyle(OrisTheme.violet)
                    .opacity(selected ? 1 : 0)
                    .scaleEffect(selected ? 1 : 0.4)
                    .animation(.spring(duration: 0.3, bounce: 0.5), value: selected)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .glassEffect(selected ? .regular.tint(OrisTheme.violet.opacity(0.18)).interactive() : .regular.interactive(), in: .rect(cornerRadius: 26, style: .continuous))
            .opacity(model.isAvailable ? 1 : 0.6)
        }
        .buttonStyle(PressScaleStyle())
        .accessibilityLabel("\(model.name). \(model.line)\(model.isAvailable ? "" : ". Coming soon")")
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    /// The way out, in order: the rows leave, then the glass clears and the
    /// app comes forward in one move.
    private func close(after pause: Int = 0) {
        guard !leaving else { return }
        leaving = true
        Task {
            if pause > 0 { try? await Task.sleep(for: .milliseconds(pause)) }
            shown = false
            if !reduceMotion { try? await Task.sleep(for: .milliseconds(150)) }
            withAnimation(.smooth(duration: 0.38)) { router.pickingModel = false }
        }
    }
}
