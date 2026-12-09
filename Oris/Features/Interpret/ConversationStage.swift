import SwiftUI

/// Where the conversation appears: an invitation when empty, turns once there are any.
struct ConversationStage: View {
    @Environment(InterpretViewModel.self) private var model
    /// After a stop the transcript folds into one card; this opens it again.
    @State private var expanded = false

    var body: some View {
        VStack(spacing: 12) {
            if model.turns.isEmpty {
                EmptyStage()
                    .transition(.scale(scale: 0.94).combined(with: .opacity))
            } else if !model.transcriptOpen && !expanded {
                FoldedTranscript {
                    withAnimation(.spring(duration: 0.5, bounce: 0.2)) { expanded = true }
                }
                .transition(.scale(scale: 0.92, anchor: .top).combined(with: .opacity))
            } else {
                if !model.transcriptOpen {
                    HStack {
                        Button {
                            withAnimation(.spring(duration: 0.5, bounce: 0.2)) { expanded = false }
                        } label: {
                            Label("Fold up", systemImage: "chevron.up")
                                .font(.orisLabel(.footnote, weight: .bold))
                        }
                        Spacer()
                        Button("Clear") { model.clear() }
                            .font(.orisLabel(.footnote, weight: .bold))
                    }
                    .foregroundStyle(OrisTheme.ink)
                    .padding(.horizontal, 4)
                    .transition(.opacity)
                }
                ForEach(model.turns) { turn in
                    TurnBubble(turn: turn)
                        .transition(
                            .scale(scale: 0.86, anchor: turn.speaker == .you ? .bottomTrailing : .bottomLeading)
                                .combined(with: .opacity)
                        )
                }
            }
        }
        .frame(maxWidth: .infinity)
        .onChange(of: model.transcriptOpen) { _, listening in
            if !listening { withAnimation(.spring(duration: 0.5, bounce: 0.2)) { expanded = false } }
        }
    }
}

/// The finished conversation folded into one card: the last thing said,
/// how long it ran, where it was saved. Tap to read it all.
private struct FoldedTranscript: View {
    @Environment(InterpretViewModel.self) private var model
    var expand: () -> Void

    var body: some View {
        Button(action: expand) {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text("THIS CONVERSATION")
                        .font(.oris(11, weight: .bold, relativeTo: .caption2))
                        .tracking(1.6)
                        .foregroundStyle(OrisTheme.ink)
                    Spacer()
                    Text("\(model.turns.count) turns")
                        .font(.orisLabel(.caption, weight: .medium))
                        .foregroundStyle(.secondary)
                }

                if let last = model.turns.last {
                    HStack(spacing: 10) {
                        Capsule().fill(OrisTheme.violet).frame(width: 3)
                        VStack(alignment: last.from.isRTL ? .trailing : .leading, spacing: 3) {
                            Text(verbatim: last.source)
                                .font(.orisLabel(.footnote, weight: .regular))
                                .foregroundStyle(.secondary)
                            Text(verbatim: last.translation)
                                .font(.orisDisplay(.title3, weight: .light))
                                .foregroundStyle(OrisTheme.ink)
                        }
                        .lineLimit(1)
                        .frame(maxWidth: .infinity, alignment: last.from.isRTL ? .trailing : .leading)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                }

                HStack(spacing: 6) {
                    if let saved = model.lastSaved {
                        Image(systemName: "checkmark.circle.fill").foregroundStyle(OrisTheme.violet)
                        Text(verbatim: saved.title).lineLimit(1)
                    }
                    Spacer()
                    Text("Show all")
                    Image(systemName: "chevron.down")
                }
                .font(.orisLabel(.caption, weight: .bold))
                .foregroundStyle(.secondary)
            }
            .padding(16)
            .orisTile(radius: 24)
        }
        .buttonStyle(PressScaleStyle())
    }
}

/// The welcome on an empty Home: the mic sticker with sound rippling off
/// it, and Siri's question asked in each language of the pair in turn.
private struct EmptyStage: View {
    @Environment(InterpretViewModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        VStack(spacing: 8) {
            Button { model.toggle() } label: {
                ZStack {
                    Ripples()
                    Sticker("🎙️", size: 48, tilt: 0, floats: true)
                }
                .frame(width: 140, height: 88)
                .contentShape(.rect)
            }
            .buttonStyle(PressScaleStyle())
            .accessibilityLabel("Start listening")

            TimelineView(.periodic(from: .now, by: 3.2)) { context in
                let showTarget = !reduceMotion && Int(context.date.timeIntervalSinceReferenceDate / 3.2) % 2 == 1
                let language = showTarget ? model.pair.target : model.pair.source

                VStack(spacing: 8) {
                    Text(verbatim: Phrasebook.text("prompt", in: language))
                        .font(.orisDisplay(.title, weight: .light))
                        .foregroundStyle(OrisTheme.ink)
                        .multilineTextAlignment(.center)
                        .lineLimit(2)
                        .minimumScaleFactor(0.8)
                    HStack(spacing: 5) {
                        Text(verbatim: language.flag).font(.system(size: 11))
                        Text(language.name.uppercased())
                            .font(.oris(10, weight: .bold, relativeTo: .caption2))
                            .tracking(1.8)
                            .foregroundStyle(.secondary)
                    }
                }
                .id(language.id)
                .transition(.asymmetric(
                    insertion: .move(edge: .bottom).combined(with: .opacity),
                    removal: .move(edge: .top).combined(with: .opacity)
                ))
                .animation(.spring(duration: 0.6, bounce: 0.2), value: language.id)
                .frame(maxWidth: .infinity)
                .frame(height: 84)
                .clipped()
            }

            Text(model.mode == .conversation
                 ? "Tap the mic and talk. Oris hears you both."
                 : "Tap the mic. Oris subtitles what you hear.")
                .font(.orisLabel(.subheadline, weight: .regular))
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
        .padding(.vertical, 6)
        .padding(.horizontal, 12)
    }
}

/// Sound leaving the mic: soft rings that widen and fade. Plain repeating
/// animations, so the render server runs them and the app does no work.
private struct Ripples: View {
    var body: some View {
        ZStack {
            ForEach(0..<3, id: \.self) { i in
                Ripple(delay: Double(i))
            }
        }
        .accessibilityHidden(true)
    }
}

private struct Ripple: View {
    let delay: Double
    @State private var out = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Circle()
            .strokeBorder(OrisTheme.ink.opacity(0.18), lineWidth: 1)
            .frame(width: 64, height: 64)
            .scaleEffect(out ? 2.1 : 1)
            .opacity(out ? 0 : 1)
            .onAppear {
                guard !reduceMotion else { return }
                withAnimation(.easeOut(duration: 3).repeatForever(autoreverses: false).delay(delay)) { out = true }
            }
    }
}

// MARK: - Turn

struct TurnBubble: View {
    @Environment(InterpretViewModel.self) private var model
    let turn: Turn
    @State private var spoke = 0
    @State private var clarifying = false

    private var mine: Bool { turn.speaker == .you }

    private var shape: UnevenRoundedRectangle {
        UnevenRoundedRectangle(
            topLeadingRadius: 24,
            bottomLeadingRadius: mine ? 24 : 8,
            bottomTrailingRadius: mine ? 8 : 24,
            topTrailingRadius: 24,
            style: .continuous
        )
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack(spacing: 4) {
                Sticker(turn.from.flag, size: 15, tilt: 0)
                Text(turn.from.name)
                    .font(.orisLabel(.caption, weight: .bold))
                    .foregroundStyle(turn.speaker.color)
                if !turn.isFinal {
                    ListeningDots(color: turn.speaker.color)
                        .padding(.leading, 2)
                        .transition(.opacity)
                }
                if turn.refined {
                    // The second pass corrected a mis-hearing.
                    Label("Polished", systemImage: "sparkles")
                        .font(.orisLabel(.caption2, weight: .bold))
                        .foregroundStyle(OrisTheme.violet)
                        .labelStyle(.titleAndIcon)
                        .padding(.leading, 4)
                        .transition(.blurReplace)
                }
                Spacer(minLength: 0)
                Text(turn.speaker.label)
                    .font(.orisLabel(.caption2, weight: .bold))
                    .foregroundStyle(.tertiary)
            }

            SpokenLine(text: turn.source, language: turn.from)
                .font(.orisLabel(.subheadline, weight: .regular))
                .foregroundStyle(.secondary)

            Rectangle()
                .fill(OrisTheme.hairline)
                .frame(height: 1)

            HStack(alignment: .bottom, spacing: 10) {
                SpokenLine(text: turn.translation.isEmpty ? "…" : turn.translation, language: turn.to)
                    .font(.orisDisplay(.title3, weight: .medium))
                    .foregroundStyle(OrisTheme.ink)

                if turn.isFinal, model.canSpeak(turn) {
                    Button {
                        spoke += 1
                        model.speak(turn)
                    } label: {
                        Image(systemName: "speaker.wave.2.fill")
                            .font(.system(size: 13, weight: .bold))
                            .symbolEffect(.bounce, value: spoke)
                            .foregroundStyle(OrisTheme.onInk)
                            .frame(width: 34, height: 34)
                            .background(turn.speaker.gradient, in: .circle)
                    }
                    .buttonStyle(PressScaleStyle())
                    .transition(.scale.combined(with: .opacity))
                    .accessibilityLabel("Hear it in \(turn.to.name)")
                }
            }
        }
        .padding(16)
        .background {
            shape.fill(OrisTheme.tile)
                .shadow(color: .black.opacity(0.07), radius: 16, y: 8)
        }
        .overlay {
            shape.strokeBorder(OrisTheme.ink.opacity(turn.isFinal ? 0.10 : 0.45), lineWidth: turn.isFinal ? 1 : 1.5)
        }
        .frame(maxWidth: 318)
        .contentShape(shape)
        .onTapGesture {
            // A finished line opens for a closer look.
            if turn.isFinal, !turn.translation.isEmpty { clarifying = true }
        }
        .sheet(isPresented: $clarifying) { ClarifySheet(turn: turn) }
        .sensoryFeedback(.impact(weight: .light), trigger: clarifying)
        .accessibilityHint(turn.isFinal ? "Opens nuance and rephrasing" : "")
        .frame(maxWidth: .infinity, alignment: mine ? .trailing : .leading)
    }
}

/// A line of speech set for its own language: right-aligned for
/// right-to-left scripts, and in that language's preferred typeface.
private struct SpokenLine: View {
    let text: String
    let language: Language

    var body: some View {
        Text(verbatim: text)
            // Words land as they are heard; a cross-fade would ghost the line.
            .contentTransition(.identity)
            .multilineTextAlignment(language.isRTL ? .trailing : .leading)
            .frame(maxWidth: .infinity, alignment: language.isRTL ? .trailing : .leading)
            .fixedSize(horizontal: false, vertical: true)
            .environment(\.locale, Locale(identifier: language.id))
    }
}
