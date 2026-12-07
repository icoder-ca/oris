import SwiftUI
@preconcurrency import Translation

/// Everything the interpreter may need to ask or tell you outside the
/// transcript: the allowance running out, the microphone being off, a
/// language that needs downloading, or a plain problem.
struct InterpretPrompts: ViewModifier {
    @Environment(InterpretViewModel.self) private var model
    @Environment(\.openURL) private var openURL
    @State private var showPlans = false
    @State private var download: TranslationSession.Configuration?

    func body(content: Content) -> some View {
        @Bindable var model = model

        content
            .sheet(item: sheet) { prompt in
                switch prompt {
                case .limit(let code, let resetsAt):
                    LimitSheet(code: code, resetsAt: resetsAt) { showPlans = true }
                case .download:
                    DownloadSheet(pair: model.pair) {
                        // Apple shows its own download sheet for the pair.
                        download = TranslationSession.Configuration(
                            source: Locale.Language(identifier: model.pair.source.id),
                            target: Locale.Language(identifier: model.pair.target.id)
                        )
                    }
                default:
                    EmptyView()
                }
            }
            .alert("Oris needs the microphone", isPresented: flag(.micDenied)) {
                Button("Open Settings") {
                    if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                }
                Button("Not now", role: .cancel) {}
            } message: {
                Text("Turn on Microphone for Oris in Settings so it can hear the conversation.")
            }
            .alert("Couldn’t interpret", isPresented: messageShown) {
                Button("OK") { model.prompt = nil }
            } message: {
                if case .message(let text) = model.prompt { Text(text) }
            }
            .fullScreenCover(isPresented: $showPlans) { PlansView() }
            .translationTask(download) { session in
                try? await session.prepareTranslation()
                download = nil
            }
    }

    /// Limit and download are sheets; the rest are alerts.
    private var sheet: Binding<InterpretViewModel.Prompt?> {
        Binding {
            switch model.prompt {
            case .limit, .download: model.prompt
            default: nil
            }
        } set: { model.prompt = $0 }
    }

    private func flag(_ prompt: InterpretViewModel.Prompt) -> Binding<Bool> {
        Binding { model.prompt == prompt } set: { if !$0 { model.prompt = nil } }
    }

    private var messageShown: Binding<Bool> {
        Binding {
            if case .message = model.prompt { true } else { false }
        } set: { if !$0 { model.prompt = nil } }
    }
}

extension View {
    func interpretPrompts() -> some View { modifier(InterpretPrompts()) }
}

// MARK: - Limit

/// The cloud allowance is spent. Says when it comes back, and offers the
/// two ways forward: Premium, or carrying on with the on-device engine.
private struct LimitSheet: View {
    @Environment(\.dismiss) private var dismiss
    let code: String
    let resetsAt: Date?
    var seePlans: () -> Void

    private var title: String {
        switch code {
        case "plan_limit": "You’ve used this period’s hours"
        case "welcome_used": "Your free minutes are used"
        default: "Today’s free minutes are used"
        }
    }

    private var detail: String {
        var lines: [String] = []
        if let resetsAt, resetsAt > .now {
            let sameDay = Calendar.current.isDate(resetsAt, inSameDayAs: .now)
            let when = sameDay
                ? "at \(resetsAt.formatted(date: .omitted, time: .shortened))"
                : "on \(resetsAt.formatted(.dateTime.weekday(.wide).hour().minute()))"
            lines.append(code == "plan_limit" ? "Your hours refill \(when)." : "Five more free minutes arrive \(when).")
        }
        lines.append("You can keep talking with on-device interpreting, which is free and unlimited. Premium brings back automatic speaker detection and every language.")
        return lines.joined(separator: " ")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Image(systemName: "hourglass.bottomhalf.filled")
                .font(.system(size: 30, weight: .light))
                .foregroundStyle(OrisTheme.ink)
            Text(title)
                .font(.orisDisplay(.title, weight: .light))
                .foregroundStyle(OrisTheme.ink)
            Text(detail)
                .font(.orisLabel(.body, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button {
                dismiss()
                seePlans()
            } label: {
                Text("See Premium")
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.onInk)
                    .frame(maxWidth: .infinity)
                    .frame(height: 52)
                    .background(OrisTheme.ink, in: .capsule)
            }
            .buttonStyle(PressScaleStyle())
            Button { dismiss() } label: {
                Text("Carry on, on device")
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                    .frame(maxWidth: .infinity)
                    .frame(height: 52)
                    .overlay(Capsule().strokeBorder(OrisTheme.ink.opacity(0.25), lineWidth: 1))
                    .contentShape(.capsule)
            }
            .buttonStyle(PressScaleStyle())
        }
        .padding(24)
        .padding(.top, 10)
        .presentationDetents([.height(420)])
        .presentationDragIndicator(.visible)
    }
}

// MARK: - Download

/// On-device interpreting needs each language once. Apple handles the
/// download; this explains why it's being asked.
private struct DownloadSheet: View {
    @Environment(\.dismiss) private var dismiss
    let pair: LanguagePair
    var start: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Image(systemName: "arrow.down.circle")
                .font(.system(size: 30, weight: .light))
                .foregroundStyle(OrisTheme.ink)
            Text("Get \(pair.source.name) and \(pair.target.name) for this iPhone")
                .font(.orisDisplay(.title, weight: .light))
                .foregroundStyle(OrisTheme.ink)
                .fixedSize(horizontal: false, vertical: true)
            Text("A one-time download from Apple. After that this pair works with no signal and uses none of your minutes.")
                .font(.orisLabel(.body, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button {
                dismiss()
                start()
            } label: {
                Text("Download")
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.onInk)
                    .frame(maxWidth: .infinity)
                    .frame(height: 52)
                    .background(OrisTheme.ink, in: .capsule)
            }
            .buttonStyle(PressScaleStyle())
        }
        .padding(24)
        .padding(.top, 10)
        .presentationDetents([.height(360)])
        .presentationDragIndicator(.visible)
    }
}
