import SwiftUI

/// The floating controls: the mic orb, with new-conversation and
/// read-aloud either side. While listening, a status pill grows out of it.
struct MicDock: View {
    @Environment(InterpretViewModel.self) private var model
    @Namespace private var glass

    private var voice: Speaker { model.activeSpeaker ?? .you }

    var body: some View {
        GlassEffectContainer(spacing: 18) {
            VStack(spacing: 12) {
                if model.isListening {
                    Button { model.switchHeard() } label: {
                        status
                            .glassEffect(model.needsSpeakerSwitch ? .regular.interactive() : .regular, in: .capsule)
                    }
                    .buttonStyle(.plain)
                    .disabled(!model.needsSpeakerSwitch)
                    .glassEffectID("status", in: glass)
                    .transition(.scale(scale: 0.6, anchor: .bottom).combined(with: .opacity))
                    .accessibilityHint(model.needsSpeakerSwitch ? "Switches which language Oris is listening for" : "")
                    .sensoryFeedback(.selection, trigger: model.heard)
                } else if model.showSavedNote, let saved = model.lastSaved {
                    SavedNote(session: saved)
                        .glassEffectID("status", in: glass)
                        .transition(.scale(scale: 0.6, anchor: .bottom).combined(with: .opacity))
                }

                HStack(alignment: .top, spacing: 24) {
                    sideButton(
                        symbol: "plus.bubble.fill",
                        caption: "New chat",
                        label: "New conversation",
                        isDimmed: model.turns.isEmpty || model.isListening
                    ) {
                        model.clear()
                    }
                    .disabled(model.turns.isEmpty || model.isListening)

                    orb

                    sideButton(
                        symbol: model.autoSpeak ? "speaker.wave.2.fill" : "speaker.slash.fill",
                        caption: model.autoSpeak ? "Voice on" : "Voice off",
                        label: model.autoSpeak ? "Reading translations aloud" : "Read translations aloud",
                        isDimmed: !model.autoSpeak
                    ) {
                        model.autoSpeak.toggle()
                    }
                }
            }
        }
        .frame(maxWidth: .infinity)
        .sensoryFeedback(.selection, trigger: model.autoSpeak)
    }

    private var orb: some View {
        Button {
            model.toggle()
        } label: {
            MicPlate(level: model.level, isLive: model.isListening)
        }
        .buttonStyle(PressScaleStyle())
        .accessibilityLabel(model.isListening ? "Stop listening" : "Start listening")
    }

    private var status: some View {
        HStack(spacing: 8) {
            Circle()
                .fill(OrisTheme.violet)
                .shadow(color: OrisTheme.violet, radius: 2 + model.level * 4)
                .frame(width: 8, height: 8)
                .scaleEffect(1 + model.level * 0.6)
                .animation(.smooth(duration: 0.16), value: model.level)

            Text(statusText)
                .font(.orisLabel(.footnote, weight: .bold))
                .foregroundStyle(OrisTheme.ink)
                .contentTransition(.opacity)

            Text(timerText)
                .font(.orisLabel(.footnote, weight: .bold))
                .monospacedDigit()
                .foregroundStyle(.secondary)
                .contentTransition(.numericText())
                .animation(.smooth, value: model.elapsed)

            if model.needsSpeakerSwitch {
                // On-device hears one language at a time: tap to hand over.
                Image(systemName: "arrow.left.arrow.right")
                    .font(.system(size: 11, weight: .heavy))
                    .foregroundStyle(OrisTheme.violet)
            }

            if let badge {
                Text(badge)
                    .font(.orisLabel(.caption2, weight: .heavy))
                    .foregroundStyle(OrisTheme.onInk)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(OrisTheme.ink.opacity(0.75), in: .capsule)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 9)
    }

    private var badge: String? {
        if model.isDemo { return "DEMO" }
        if model.lowBalance != nil { let seconds = model.usage.remainingSeconds; return seconds >= 60 ? "1 MIN LEFT" : "\(seconds)S LEFT" }
        return model.engineKind == .onDevice ? "ON DEVICE" : nil
    }

    private var statusText: String {
        if model.isFinishing { return "Finishing" }
        if let preparing = model.preparing { return preparing }
        if model.engineKind == nil, !model.isDemo { return "Connecting" }
        guard let speaker = model.activeSpeaker else { return "Listening" }
        let language = speaker == .you ? model.pair.source : model.pair.target
        return "Hearing \(language.name)"
    }

    private var timerText: String {
        String(format: "%d:%02d", model.elapsed / 60, model.elapsed % 60)
    }

    private func sideButton(symbol: String, caption: String, label: String, isDimmed: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
          VStack(spacing: 5) {
            Image(systemName: symbol)
                .font(.system(size: 19, weight: .semibold))
                .foregroundStyle(OrisTheme.ink.opacity(isDimmed ? 0.4 : 1))
                .contentTransition(.symbolEffect(.replace))
                .frame(width: 54, height: 54)
                .glassEffect(.regular.interactive(), in: .circle)
            Text(caption)
                .font(.oris(10, weight: .bold, relativeTo: .caption2))
                .foregroundStyle(OrisTheme.ink.opacity(isDimmed ? 0.4 : 0.7))
                .contentTransition(.opacity)
          }
          .padding(.top, 16)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// "Saved" with the session's new name, where the status pill was. Tap to
/// open Sessions; it slips away on its own.
private struct SavedNote: View {
    @Environment(InterpretViewModel.self) private var model
    @Environment(AppRouter.self) private var router
    let session: Session

    var body: some View {
        Button {
            model.dismissSaved()
            router.tab = .sessions
        } label: {
            HStack(spacing: 9) {
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(OrisTheme.violet)
                VStack(alignment: .leading, spacing: 0) {
                    Text("Saved to Sessions")
                        .font(.orisLabel(.caption, weight: .bold))
                        .foregroundStyle(.secondary)
                    Text(verbatim: session.title)
                        .font(.orisLabel(.footnote, weight: .bold))
                        .foregroundStyle(OrisTheme.ink)
                        .lineLimit(1)
                }
                Image(systemName: "chevron.forward")
                    .font(.system(size: 10, weight: .bold))
                    .foregroundStyle(.tertiary)
            }
            .padding(.leading, 12)
            .padding(.trailing, 14)
            .padding(.vertical, 8)
            .glassEffect(.regular.interactive(), in: .capsule)
        }
        .buttonStyle(.plain)
        .task(id: session.id) {
            try? await Task.sleep(for: .seconds(6))
            if model.showSavedNote, model.lastSaved?.id == session.id { model.dismissSaved() }
        }
    }
}
