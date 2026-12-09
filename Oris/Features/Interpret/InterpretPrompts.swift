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
                case .limit(_, let resetsAt):
                    LimitSheet(resetsAt: resetsAt) { showPlans = true }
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
            .fullScreenCover(item: paywall) { wall in PlansView(occasion: wall) }
            .translationTask(download) { session in
                try? await session.prepareTranslation()
                download = nil
            }
    }

    /// Free minutes are gone: the subscription page, every time.
    private var paywall: Binding<PlansView.Occasion?> {
        Binding {
            guard case .limit(let code, let resetsAt) = model.prompt, code != "plan_limit" else { return nil }
            return PlansView.Occasion(welcomeEnded: code == "welcome_used", back: resetsAt)
        } set: { if $0 == nil { model.prompt = nil } }
    }

    /// Limit (for subscribers) and download are sheets; the rest are alerts.
    private var sheet: Binding<InterpretViewModel.Prompt?> {
        Binding {
            switch model.prompt {
            case .limit("plan_limit", _), .download: model.prompt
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

/// A subscriber's hours are spent. Free minutes running out shows the plans
/// themselves (see PlansView); this is for people who already pay.
private struct LimitSheet: View {
    @Environment(\.dismiss) private var dismiss
    let resetsAt: Date?
    var seePlans: () -> Void

    private var refill: String {
        guard let resetsAt, resetsAt > .now else { return "They refill with your next billing period." }
        return "They refill \(resetsAt.formatted(.dateTime.weekday(.wide).month(.wide).day()))."
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 6) {
                Text("You’ve used this month’s hours")
                    .font(.orisDisplay(.title, weight: .light))
                    .foregroundStyle(OrisTheme.ink)
                Text("\(refill) Until then, pick On iPhone as your model to keep interpreting without minutes.")
                    .font(.orisLabel(.subheadline, weight: .regular))
                    .foregroundStyle(OrisTheme.graphite)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
            Button {
                dismiss()
                seePlans()
            } label: {
                Text("See plans")
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.onInk)
                    .frame(maxWidth: .infinity)
                    .frame(height: 52)
                    .background(OrisTheme.ink, in: .capsule)
            }
            .buttonStyle(PressScaleStyle())
        }
        .padding(24)
        .padding(.top, 14)
        .presentationDetents([.height(270)])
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
