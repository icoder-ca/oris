import SwiftUI

/// Tap a translated sentence to look closer: what it really carries in
/// that culture, a politer or plainer way to say it, or hear it again.
struct ClarifySheet: View {
    @Environment(InterpretViewModel.self) private var model
    @Environment(Account.self) private var account
    @Environment(\.dismiss) private var dismiss
    let turn: Turn

    @State private var action: Action?
    @State private var result: APIClarify?
    @State private var loading = false
    @State private var problem: String?
    @State private var needsPremium = false
    @State private var showPlans = false
    @State private var freeLeft: Int?

    enum Action: String, CaseIterable, Identifiable {
        case nuance, polite, casual, simpler

        var id: String { rawValue }
        var emoji: String {
            switch self {
            case .nuance: "🔍"
            case .polite: "🎩"
            case .casual: "😎"
            case .simpler: "✂️"
            }
        }
        var title: String {
            switch self {
            case .nuance: "Nuance"
            case .polite: "More polite"
            case .casual: "More casual"
            case .simpler: "Simpler"
            }
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                VStack(alignment: .leading, spacing: 8) {
                    HStack(spacing: 5) {
                        Sticker(turn.from.flag, size: 14, tilt: 0)
                        Text(verbatim: turn.source)
                            .font(.orisLabel(.subheadline, weight: .regular))
                            .foregroundStyle(.secondary)
                    }
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text(verbatim: turn.translation)
                            .font(.orisDisplay(.title2, weight: .light))
                            .foregroundStyle(OrisTheme.ink)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                        if model.canSpeak(turn) {
                            speakButton { model.speak(turn) }
                        }
                    }
                }

                GlassEffectContainer(spacing: 8) {
                    ScrollView(.horizontal) {
                        HStack(spacing: 8) {
                            ForEach(Action.allCases) { option in
                                Button { run(option) } label: {
                                    HStack(spacing: 6) {
                                        Text(verbatim: option.emoji)
                                        Text(option.title)
                                            .font(.orisLabel(.subheadline, weight: .bold))
                                            .foregroundStyle(OrisTheme.ink)
                                    }
                                    .padding(.horizontal, 14)
                                    .frame(height: 42)
                                    .glassEffect(action == option ? .regular.tint(OrisTheme.violet.opacity(0.25)).interactive() : .regular.interactive(), in: .capsule)
                                }
                                .buttonStyle(.plain)
                                .disabled(loading)
                            }
                        }
                    }
                    .scrollIndicators(.hidden)
                    .scrollClipDisabled()
                }

                answer

                if let freeLeft, !needsPremium {
                    Text(freeLeft > 0 ? "\(freeLeft) free \(freeLeft == 1 ? "look" : "looks") left. Unlimited with Premium." : "That was your last free look. Unlimited with Premium.")
                        .font(.orisLabel(.caption, weight: .regular))
                        .foregroundStyle(.tertiary)
                }
            }
            .padding(24)
            .padding(.top, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scrollIndicators(.hidden)
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .sensoryFeedback(.selection, trigger: action)
        .sensoryFeedback(.success, trigger: result?.text)
        .fullScreenCover(isPresented: $showPlans) { PlansView() }
    }

    @ViewBuilder private var answer: some View {
        if loading {
            HStack(spacing: 10) {
                ListeningDots(color: OrisTheme.violet).frame(width: 28)
                Text("Thinking it through")
                    .font(.orisLabel(.subheadline, weight: .regular))
                    .foregroundStyle(.secondary)
            }
            .padding(.vertical, 10)
            .transition(.opacity)
        } else if needsPremium {
            VStack(alignment: .leading, spacing: 12) {
                Text("You’ve used your free looks")
                    .font(.orisDisplay(.title3, weight: .light))
                    .foregroundStyle(OrisTheme.ink)
                Text("Premium explains tone and culture, and rewrites any line politely, casually or simply, as often as you like.")
                    .font(.orisLabel(.subheadline, weight: .regular))
                    .foregroundStyle(OrisTheme.graphite)
                    .fixedSize(horizontal: false, vertical: true)
                Button { showPlans = true } label: {
                    Text("See Premium")
                        .font(.orisLabel(.body, weight: .bold))
                        .foregroundStyle(OrisTheme.onInk)
                        .frame(maxWidth: .infinity)
                        .frame(height: 50)
                        .background(OrisTheme.ink, in: .capsule)
                }
                .buttonStyle(PressScaleStyle())
            }
            .padding(16)
            .orisTile(radius: 22)
        } else if let result, let action {
            VStack(alignment: .leading, spacing: 10) {
                Text(action == .nuance ? "WHAT IT CARRIES" : "TRY THIS")
                    .font(.oris(11, weight: .bold, relativeTo: .caption2))
                    .tracking(1.6)
                    .foregroundStyle(.secondary)
                Text(verbatim: result.text)
                    .font(action == .nuance ? .orisLabel(.body, weight: .regular) : .orisDisplay(.title3, weight: .medium))
                    .foregroundStyle(OrisTheme.ink)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                if let note = result.note, !note.isEmpty {
                    Text(verbatim: note)
                        .font(.orisLabel(.footnote, weight: .regular))
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if action != .nuance {
                    HStack(spacing: 10) {
                        Button {
                            model.replaceTranslation(of: turn.id, with: result.text)
                            dismiss()
                        } label: {
                            Text("Use this")
                                .font(.orisLabel(.subheadline, weight: .bold))
                                .foregroundStyle(OrisTheme.onInk)
                                .padding(.horizontal, 18)
                                .frame(height: 42)
                                .background(OrisTheme.ink, in: .capsule)
                        }
                        .buttonStyle(PressScaleStyle())
                        if model.canSpeak(turn) {
                            speakButton { model.speak(result.text, in: turn.to) }
                        }
                    }
                    .padding(.top, 2)
                }
            }
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .orisTile(radius: 22)
            .transition(.blurReplace)
        } else if let problem {
            Text(problem)
                .font(.orisLabel(.footnote, weight: .regular))
                .foregroundStyle(.red)
        } else {
            Text("Pick one to look closer at this line.")
                .font(.orisLabel(.footnote, weight: .regular))
                .foregroundStyle(.tertiary)
        }
    }

    private func speakButton(_ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: "speaker.wave.2.fill")
                .font(.system(size: 14, weight: .bold))
                .foregroundStyle(OrisTheme.ink)
                .frame(width: 42, height: 42)
                .glassEffect(.regular.interactive(), in: .circle)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Hear it in \(turn.to.name)")
    }

    private func run(_ option: Action) {
        guard account.isConnected else {
            problem = "This needs Oris cloud, which isn’t switched on in this build yet."
            return
        }
        withAnimation(.smooth(duration: 0.25)) {
            action = option
            loading = true
            result = nil
            problem = nil
        }
        Task {
            do {
                let answer = try await account.api.clarify(action: option.rawValue, turn: turn, context: model.context(before: turn.id))
                withAnimation(.smooth(duration: 0.35)) {
                    result = answer
                    freeLeft = answer.freeRemaining
                    loading = false
                }
            } catch let failure as APIFailure where failure.status == 402 {
                withAnimation(.smooth) {
                    needsPremium = true
                    loading = false
                }
            } catch {
                withAnimation(.smooth) {
                    problem = error.localizedDescription
                    loading = false
                }
            }
        }
    }
}

// MARK: - My words

/// Names and terms Oris should recognise: your name, your company, a
/// street, a dish. Sent with each conversation as hints to the recogniser.
enum Vocabulary {
    static let key = "oris.vocabulary"
    static let limit = 100

    static var words: [String] {
        UserDefaults.standard.stringArray(forKey: key) ?? []
    }
}

struct VocabularySheet: View {
    @AppStorage(Vocabulary.key) private var stored = Data()
    @State private var words: [String] = Vocabulary.words
    @State private var draft = ""
    @FocusState private var typing: Bool

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("🏷️").font(.system(size: 34))
                Text("My words")
                    .font(.orisDisplay(.title, weight: .light))
                    .foregroundStyle(OrisTheme.ink)
                Text("Add names, places and terms Oris should catch: your name, your company, a medicine, a street. They’re used as hints on Oris cloud.")
                    .font(.orisLabel(.body, weight: .regular))
                    .foregroundStyle(OrisTheme.graphite)
                    .fixedSize(horizontal: false, vertical: true)

                HStack(spacing: 10) {
                    TextField("Add a word or name", text: $draft)
                        .font(.orisLabel(.body, weight: .regular))
                        .autocorrectionDisabled()
                        .focused($typing)
                        .submitLabel(.done)
                        .onSubmit(add)
                        .padding(14)
                        .background(OrisTheme.tile, in: .rect(cornerRadius: 16, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(OrisTheme.hairline))
                    Button(action: add) {
                        Image(systemName: "plus")
                            .font(.system(size: 17, weight: .bold))
                            .foregroundStyle(OrisTheme.onInk)
                            .frame(width: 50, height: 50)
                            .background(OrisTheme.ink, in: .circle)
                    }
                    .buttonStyle(PressScaleStyle())
                    .disabled(cleaned.isEmpty || words.count >= Vocabulary.limit)
                    .opacity(cleaned.isEmpty ? 0.4 : 1)
                    .accessibilityLabel("Add word")
                }

                FlowLayout(spacing: 8) {
                    ForEach(words, id: \.self) { word in
                        Button {
                            withAnimation(.spring(duration: 0.35, bounce: 0.3)) { words.removeAll { $0 == word } }
                            save()
                        } label: {
                            HStack(spacing: 6) {
                                Text(verbatim: word)
                                    .font(.orisLabel(.subheadline, weight: .bold))
                                    .foregroundStyle(OrisTheme.ink)
                                Image(systemName: "xmark")
                                    .font(.system(size: 9, weight: .heavy))
                                    .foregroundStyle(.secondary)
                            }
                            .padding(.horizontal, 12)
                            .frame(height: 36)
                            .glassEffect(.regular.interactive(), in: .capsule)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Remove \(word)")
                        .transition(.scale.combined(with: .opacity))
                    }
                }
            }
            .padding(24)
            .padding(.top, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .presentationDetents([.large])
        .presentationDragIndicator(.visible)
    }

    private var cleaned: String {
        String(draft.trimmingCharacters(in: .whitespacesAndNewlines).prefix(60))
    }

    private func add() {
        let word = cleaned
        guard !word.isEmpty, words.count < Vocabulary.limit, !words.contains(where: { $0.caseInsensitiveCompare(word) == .orderedSame }) else { return }
        withAnimation(.spring(duration: 0.35, bounce: 0.3)) { words.insert(word, at: 0) }
        draft = ""
        save()
    }

    private func save() {
        UserDefaults.standard.set(words, forKey: Vocabulary.key)
    }
}

/// Chips that wrap onto as many lines as they need.
struct FlowLayout: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, line: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x + size.width > width, x > 0 {
                x = 0
                y += line + spacing
                line = 0
            }
            x += size.width + spacing
            line = max(line, size.height)
        }
        return CGSize(width: width == .infinity ? x : width, height: y + line)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, line: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x + size.width > bounds.maxX, x > bounds.minX {
                x = bounds.minX
                y += line + spacing
                line = 0
            }
            view.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
            x += size.width + spacing
            line = max(line, size.height)
        }
    }
}
