import StoreKit
import SwiftUI

/// Leaving Oris. First what would go, from this person's own history; then a
/// question they can skip; then it's done. Staying is always the big button,
/// and leaving is never more than one tap away.
struct DeleteAccountView: View {
    @Environment(Account.self) private var account
    @Environment(InterpretViewModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme

    private enum Step { case stay, reason, gone }

    @State private var step = Step.stay
    @State private var shown = false
    @State private var reason: LeavingReason?
    @State private var comment = ""
    @State private var confirming = false
    @State private var problem: String?
    @FocusState private var writing: Bool

    private var sessions: [Session] { model.sessions.sessions }

    var body: some View {
        ZStack {
            switch step {
            case .stay: stay.transition(.blurReplace)
            case .reason: why.transition(.blurReplace)
            case .gone: gone.transition(.blurReplace)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background { OrisBackdrop() }
        .sensoryFeedback(.selection, trigger: reason)
        .alert("Delete your account?", isPresented: $confirming) {
            Button("Delete", role: .destructive) { delete() }
            Button("Keep it", role: .cancel) {}
        } message: {
            Text("Your conversations and minutes are erased for good. This can’t be undone.")
        }
        .interactiveDismissDisabled(account.isWorking)
        .onAppear {
            withAnimation(.spring(duration: 0.7, bounce: 0.25).delay(0.1)) { shown = true }
        }
    }

    // MARK: 1. What would go

    private var stay: some View {
        page(back: nil) {
            VStack(spacing: 10) {
                TigerMascot(height: 124)
                Text("Stay a little longer?")
                    .font(.oris(30, weight: .bold, relativeTo: .largeTitle))
                    .foregroundStyle(OrisTheme.ink)
                    .multilineTextAlignment(.center)
                Text("Deleting your account erases all of this, on every iPhone you use.")
                    .font(.orisLabel(.subheadline, weight: .regular))
                    .foregroundStyle(OrisTheme.graphite)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 20)
            }
            .frame(maxWidth: .infinity)

            conversations
            minutes
            if model.usage.isPremium { subscription }
        } footer: {
            InkButton(title: "Stay with Oris") { dismiss() }
            quietRed("Continue to delete") { go(.reason) }
        }
    }

    /// Their last conversations, in their own words.
    private var conversations: some View {
        VStack(alignment: .leading, spacing: 14) {
            loss(
                value: "\(sessions.count)",
                title: sessions.count == 1 ? "conversation" : "conversations",
                detail: sessions.isEmpty ? "Every one you have from here on is saved" : talkedLine
            )
            if !sessions.isEmpty {
                VStack(spacing: 0) {
                    ForEach(Array(sessions.prefix(3).enumerated()), id: \.element.id) { index, session in
                        if index > 0 {
                            Rectangle().fill(OrisTheme.hairline).frame(height: 0.75)
                        }
                        row(session)
                    }
                }
                if sessions.count > 3 {
                    Text("and \(sessions.count - 3) more")
                        .font(.orisLabel(.caption, weight: .medium))
                        .foregroundStyle(.secondary)
                }
            }
        }
        .modifier(Arriving(shown: shown, order: 0))
    }

    /// "14 minutes of talk, in 3 languages".
    private var talkedLine: String {
        let minutes = max(1, sessions.reduce(0) { $0 + $1.seconds } / 60)
        let languages = Set(sessions.flatMap { [$0.pair.source.id, $0.pair.target.id] }).count
        return "\(minutes) \(minutes == 1 ? "minute" : "minutes") of talk, in \(languages) languages"
    }

    private func row(_ session: Session) -> some View {
        HStack(spacing: 12) {
            ZStack {
                Sticker(session.pair.source.flag, size: 16, tilt: 0).offset(x: -6, y: -4)
                Sticker(session.pair.target.flag, size: 16, tilt: 0).offset(x: 6, y: 4)
            }
            .frame(width: 36, height: 32)
            VStack(alignment: .leading, spacing: 1) {
                Text(verbatim: session.title.components(separatedBy: " · ").first ?? session.title)
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                if let line = session.turns.first?.translation {
                    Text(verbatim: line)
                        .font(.orisLabel(.caption, weight: .regular))
                        .foregroundStyle(.secondary)
                }
            }
            .lineLimit(1)
            Spacer(minLength: 8)
            Text(session.startedAt, format: .dateTime.month(.abbreviated).day())
                .font(.orisLabel(.caption, weight: .medium))
                .foregroundStyle(.tertiary)
        }
        .padding(.vertical, 8)
        .accessibilityElement(children: .combine)
    }

    private var minutes: some View {
        Group {
            if model.usage.isPremium {
                loss(value: "\(model.usage.standardMinutesLeft)", title: "minutes left this month", detail: "Already paid for")
            } else if model.usage.isWelcome {
                loss(
                    value: "\(model.usage.standardMinutesLeft)", title: model.usage.standardMinutesLeft == 1 ? "free minute still to use" : "free minutes still to use",
                    detail: "And \(UsageMeter.dailyMinutes) more every day after that. A new account doesn’t start them over."
                )
            } else {
                loss(
                    value: "\(UsageMeter.dailyMinutes)", title: "free minutes, every day",
                    detail: "About \(UsageMeter.dailyMinutes * 30) a month, for as long as you stay"
                )
            }
        }
        .modifier(Arriving(shown: shown, order: 1))
    }

    /// Deleting the account can't stop Apple's billing, so say it and link it.
    private var subscription: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Your subscription keeps renewing")
                .font(.orisLabel(.body, weight: .bold))
                .foregroundStyle(OrisTheme.ink)
            Text("Apple bills you, so deleting your Oris account doesn’t cancel it. Cancel it first.")
                .font(.orisLabel(.footnote, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .fixedSize(horizontal: false, vertical: true)
            Button("Manage subscription") {
                Task {
                    guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene else { return }
                    try? await AppStore.showManageSubscriptions(in: scene)
                }
            }
            .font(.orisLabel(.subheadline, weight: .bold))
            .foregroundStyle(OrisTheme.violet)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .modifier(Arriving(shown: shown, order: 2))
    }

    private func loss(value: String, title: String, detail: String) -> some View {
        HStack(alignment: .center, spacing: 14) {
            Text(verbatim: value)
                .font(.oris(46, weight: .thin, relativeTo: .largeTitle))
                .monospacedDigit()
                .foregroundStyle(OrisTheme.ink)
                .fixedSize()
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                Text(detail)
                    .font(.orisLabel(.footnote, weight: .regular))
                    .foregroundStyle(OrisTheme.graphite)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
    }

    // MARK: 2. Why (they can skip it)

    private var why: some View {
        page(back: { go(.stay) }) {
            VStack(alignment: .leading, spacing: 6) {
                Text("What didn’t work?")
                    .font(.oris(30, weight: .bold, relativeTo: .largeTitle))
                    .foregroundStyle(OrisTheme.ink)
                Text("Optional. One tap helps us fix it for the next person.")
                    .font(.orisLabel(.subheadline, weight: .regular))
                    .foregroundStyle(OrisTheme.graphite)
            }

            LazyVGrid(columns: [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)], spacing: 10) {
                ForEach(LeavingReason.allCases) { option in
                    tile(option)
                }
            }

            TextField("Anything else? (optional)", text: $comment, axis: .vertical)
                .lineLimit(2...5)
                .focused($writing)
                .modifier(FieldStyle())

            if let problem {
                Text(problem)
                    .font(.orisLabel(.footnote, weight: .medium))
                    .foregroundStyle(.red)
            }
        } footer: {
            Button {
                writing = false
                confirming = true
            } label: {
                ZStack {
                    if account.isWorking {
                        ProgressView().tint(.white)
                    } else {
                        Text("Delete my account").font(.orisLabel(.body, weight: .bold))
                    }
                }
                .foregroundStyle(.white)
                .frame(maxWidth: .infinity)
                .frame(height: 52)
                .background(.red, in: .capsule)
            }
            .buttonStyle(PressScaleStyle())
            .disabled(account.isWorking)

            Button { dismiss() } label: {
                Text("Keep my account")
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                    .frame(maxWidth: .infinity)
                    .frame(height: 44)
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .disabled(account.isWorking)
        }
    }

    private func tile(_ option: LeavingReason) -> some View {
        let chosen = reason == option
        return Button {
            withAnimation(.spring(duration: 0.3, bounce: 0.3)) { reason = chosen ? nil : option }
        } label: {
            HStack(spacing: 10) {
                Sticker(option.emoji, size: 20, tilt: 0)
                    .frame(width: 26)
                Text(option.title)
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(chosen ? OrisTheme.onInk : OrisTheme.ink)
                    .multilineTextAlignment(.leading)
                    .lineLimit(2)
                    .minimumScaleFactor(0.8)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 12)
            .frame(height: 60)
            .background {
                RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .fill(chosen ? OrisTheme.ink : OrisTheme.tile)
                    .shadow(color: .black.opacity(scheme == .dark ? 0.3 : 0.08), radius: 8, y: 3)
            }
            .overlay {
                RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(OrisTheme.hairline)
            }
            .contentShape(.rect(cornerRadius: 20))
        }
        .buttonStyle(PressScaleStyle())
        .accessibilityAddTraits(chosen ? .isSelected : [])
    }

    // MARK: 3. Gone

    private var gone: some View {
        VStack(spacing: 12) {
            Spacer()
            TigerMascot(height: 170)
            Text("Until next time")
                .font(.oris(30, weight: .bold, relativeTo: .largeTitle))
                .foregroundStyle(OrisTheme.ink)
            Text("Your account and everything in it is deleted. If you ever need an interpreter again, we’re here.")
                .font(.orisLabel(.body, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 16)
            Spacer()
            InkButton(title: "Done") { dismiss() }
        }
        .padding(.horizontal, 24)
        .padding(.bottom, 12)
    }

    // MARK: Pieces

    private func page(back: (() -> Void)?, @ViewBuilder content: () -> some View, @ViewBuilder footer: () -> some View) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                content()
            }
            .padding(.horizontal, OrisTheme.gutter)
            .padding(.bottom, 16)
        }
        .scrollIndicators(.hidden)
        .scrollDismissesKeyboard(.interactively)
        .safeAreaInset(edge: .top, spacing: 0) {
            HStack {
                if let back { round("chevron.backward", "Back", back) }
                Spacer()
                round("xmark", "Close") { dismiss() }
            }
            .disabled(account.isWorking)
            .padding(.horizontal, OrisTheme.gutter)
            .padding(.top, 6)
            .padding(.bottom, 8)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 8) { footer() }
                .padding(.horizontal, OrisTheme.gutter)
                .padding(.top, 10)
                .padding(.bottom, 8)
        }
    }

    private func round(_ symbol: String, _ label: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 15, weight: .bold))
                .foregroundStyle(OrisTheme.ink)
                .frame(width: 42, height: 42)
                .glassEffect(.regular.interactive(), in: .circle)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }

    private func quietRed(_ title: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.orisLabel(.subheadline, weight: .semibold))
                .foregroundStyle(.red)
                .frame(maxWidth: .infinity)
                .frame(height: 44)
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
    }

    /// Cards land one after another.
    private struct Arriving: ViewModifier {
        let shown: Bool
        let order: Int

        func body(content: Content) -> some View {
            content
                .padding(18)
                .frame(maxWidth: .infinity, alignment: .leading)
                .orisTile(radius: 26)
                .opacity(shown ? 1 : 0)
                .offset(y: shown ? 0 : 26)
                .animation(.spring(duration: 0.6, bounce: 0.25).delay(Double(order) * 0.1 + 0.1), value: shown)
        }
    }

    // MARK: Actions

    private func go(_ next: Step) {
        withAnimation(.smooth(duration: 0.4)) { step = next }
    }

    private func delete() {
        problem = nil
        Task {
            do {
                try await account.deleteAccount(reason: reason?.rawValue, comment: comment.trimmingCharacters(in: .whitespacesAndNewlines))
                model.clear()
                go(.gone)
            } catch {
                withAnimation { problem = "Your account wasn’t deleted. \(error.localizedDescription)" }
            }
        }
    }
}

/// Raw values are the server's (`DeleteBody.reason`).
enum LeavingReason: String, CaseIterable, Identifiable {
    case notNeeded = "not_needed"
    case accuracy, price, minutes, languages
    case otherApp = "other_app"
    case privacy, other

    var id: Self { self }

    var emoji: String {
        switch self {
        case .notNeeded: "🧳"
        case .accuracy: "🎯"
        case .price: "💸"
        case .minutes: "⏳"
        case .languages: "🌍"
        case .otherApp: "📱"
        case .privacy: "🔒"
        case .other: "💭"
        }
    }

    var title: String {
        switch self {
        case .notNeeded: "Don’t need it now"
        case .accuracy: "Got things wrong"
        case .price: "Too expensive"
        case .minutes: "Not enough minutes"
        case .languages: "Missing my language"
        case .otherApp: "Using another app"
        case .privacy: "Privacy"
        case .other: "Something else"
        }
    }
}
