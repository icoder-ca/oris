import SwiftUI

/// Permission to send a conversation off the iPhone. Asked once, the first
/// time the mic would use Oris cloud, and never again after an answer.
enum CloudConsent {
    static let key = "oris.cloudConsent"

    static var isGiven: Bool { UserDefaults.standard.bool(forKey: key) }
    static func give() { UserDefaults.standard.set(true, forKey: key) }
    static func forget() { UserDefaults.standard.removeObject(forKey: key) }

    /// The mic may start: either the choice is to stay on the iPhone, or
    /// sending audio out has been agreed to.
    static var allowsStart: Bool { isGiven || OrisModel.current == .device }
}

/// Says plainly what leaves the iPhone and where it goes, and takes an
/// answer: allow it, or keep everything on the iPhone.
struct CloudConsentSheet: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(InterpretViewModel.self) private var interpreter
    @AppStorage(OrisModel.key) private var model = OrisModel.auto.rawValue

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Image(systemName: "waveform.badge.mic")
                .font(.system(size: 30, weight: .light))
                .foregroundStyle(OrisTheme.ink)
                .padding(.top, 34)

            Text("Before Oris listens")
                .font(.orisDisplay(.title, weight: .light))
                .foregroundStyle(OrisTheme.ink)
                .padding(.top, 14)

            Text("To translate live, the audio of your conversation is sent to the Oris server and to the speech AI service that transcribes and translates it for us. If you ask Oris to explain a line, its text goes to our language AI service.")
                .font(.orisLabel(.body, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)

            VStack(alignment: .leading, spacing: 10) {
                point("lock", "Used only to interpret for you. Never sold, never used for ads.")
                point("text.page", "Transcripts are saved only if you keep Sessions on.")
                point("iphone", "Prefer nothing leaves your iPhone? Apple’s built-in models work offline.")
            }
            .padding(.top, 18)

            Spacer(minLength: 18)

            InkButton(title: "Allow and start") {
                CloudConsent.give()
                finish()
            }

            Button {
                model = OrisModel.device.rawValue
                finish()
            } label: {
                Text("Keep it on this iPhone")
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                    .frame(maxWidth: .infinity)
                    .frame(height: 48)
            }
            .buttonStyle(PressScaleStyle())
            .padding(.top, 4)

            Text("More in the [Privacy Policy](\(OrisLinks.privacy.absoluteString)). Change this anytime in Profile › Model.")
                .font(.orisLabel(.caption, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .tint(OrisTheme.ink)
                .frame(maxWidth: .infinity)
                .multilineTextAlignment(.center)
                .padding(.top, 2)
        }
        .padding(.horizontal, 24)
        .padding(.bottom, 14)
        .presentationDetents([.height(560)])
        .presentationDragIndicator(.visible)
    }

    private func point(_ symbol: String, _ text: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: symbol)
                .font(.system(size: 15, weight: .regular))
                .foregroundStyle(OrisTheme.ink)
                .frame(width: 22)
                .padding(.top, 1)
            Text(text)
                .font(.orisLabel(.subheadline, weight: .regular))
                .foregroundStyle(OrisTheme.ink)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// Close, then carry on with what was asked for: start listening.
    private func finish() {
        dismiss()
        Task {
            try? await Task.sleep(for: .milliseconds(350))
            interpreter.start()
        }
    }
}
