import StoreKit
import SwiftUI

/// Profile: a full screen. Your plan up top as a bar that opens every
/// plan, then the interpreter's settings, the app, and the account.
struct ProfileView: View {
    @Environment(InterpretViewModel.self) private var model
    @Environment(AppRouter.self) private var router
    @Environment(SubscriptionStore.self) private var store
    @Environment(Account.self) private var account
    @Environment(\.dismiss) private var dismiss
    @AppStorage(Appearance.key) private var appearance = Appearance.system
    @AppStorage("oris.tone") private var tone = "Natural"
    @AppStorage("oris.keepTranscripts") private var keepTranscripts = true
    @AppStorage(LiveInterpreterEngine.engineKey) private var engine = "auto"

    @State private var showUsage = false
    @State private var sheet: ProfileSheet?
    @State private var note: Note?
    @State private var showDelete = false
    @State private var confirmSignOut = false
    @State private var redeeming = false
    @Namespace private var zoom
    @Environment(\.openURL) private var openURL
    @Environment(\.colorScheme) private var scheme

    /// Opens the App Store straight on the "write a review" form.
    private static let reviewPage = URL(string: "https://apps.apple.com/app/id6844810831?action=write-review")!

    private struct Note { let title: String; let message: String }

    private let columns = [GridItem(.flexible(), spacing: 12), GridItem(.flexible(), spacing: 12)]

    var body: some View {
        @Bindable var model = model

        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 26) {
                    VStack(alignment: .leading, spacing: 16) {
                        Text("Hello, \(account.firstName ?? "there")")
                            .font(.oris(32, weight: .bold, relativeTo: .largeTitle))
                            .foregroundStyle(OrisTheme.ink)

                        Button { showUsage = true } label: {
                            PlanStatusCard(usage: model.usage, connected: account.isConnected)
                        }
                        .buttonStyle(PressScaleStyle())

                        NavigationLink {
                            PlansView(showsClose: false)
                                .navigationTransition(.zoom(sourceID: "plans", in: zoom))
                        } label: {
                            PremiumRow(isPremium: model.usage.isPremium, planName: model.usage.planName)
                        }
                        .buttonStyle(PressScaleStyle())
                        .matchedTransitionSource(id: "plans", in: zoom)
                    }

                    section("Your Oris") {
                        Button { go(.sessions) } label: {
                            ProfileTile(emoji: "📼", title: "Sessions", detail: "\(model.sessions.sessions.count) saved")
                        }
                        Button { go(.search) } label: {
                            ProfileTile(emoji: "📖", title: "Phrasebook", detail: "\(Phrasebook.quick.count) ready phrases")
                        }
                        Button { sheet = .invite } label: {
                            ProfileTile(emoji: "🎁", title: "Invite a friend", detail: "30 free min each")
                        }
                        Button { redeeming = true } label: {
                            ProfileTile(emoji: "🎟️", title: "Redeem code", detail: "Offers & gifts")
                        }
                    }

                    section("Interpreter") {
                        Menu {
                            Picker("Model", selection: $engine) {
                                ForEach(OrisModel.allCases.filter(\.isAvailable)) { model in
                                    Text(verbatim: "\(model.emoji) \(model.name)").tag(model.rawValue)
                                }
                            }
                        } label: {
                            ProfileTile(emoji: (OrisModel(rawValue: engine) ?? .auto).emoji, title: "Model", detail: (OrisModel(rawValue: engine) ?? .auto).name, indicator: .menu)
                        }
                        Menu {
                            Picker("Translation style", selection: $tone) {
                                Text("Natural").tag("Natural")
                                Text("Formal").tag("Formal")
                                Text("Casual").tag("Casual")
                            }
                        } label: {
                            ProfileTile(emoji: "💬", title: "Translation style", detail: tone, indicator: .menu)
                        }
                        Button { sheet = .words } label: {
                            ProfileTile(emoji: "🏷️", title: "My words", detail: Vocabulary.words.isEmpty ? "Names & terms" : "\(Vocabulary.words.count) saved")
                        }
                        Button { model.autoSpeak.toggle() } label: {
                            ProfileTile(emoji: model.autoSpeak ? "🔊" : "🔇", title: "Read aloud", detail: model.autoSpeak ? "Every translation" : "Off", indicator: .toggle(model.autoSpeak))
                        }
                        Button { keepTranscripts.toggle() } label: {
                            ProfileTile(emoji: "🔒", title: "Transcripts", detail: keepTranscripts ? "Kept in Sessions" : "Not kept", indicator: .toggle(keepTranscripts))
                        }
                    }

                    section("App") {
                        Menu {
                            Picker("Appearance", selection: $appearance) {
                                ForEach(Appearance.allCases) { option in
                                    Text(option.title).tag(option)
                                }
                            }
                        } label: {
                            ProfileTile(emoji: "🌗", title: "Appearance", detail: appearance.title, indicator: .menu)
                        }
                        Button { openURL(Self.reviewPage) } label: {
                            ProfileTile(emoji: "⭐️", title: "Rate us", detail: "On the App Store")
                        }
                        Button { sheet = .help } label: {
                            ProfileTile(emoji: "🛟", title: "Help", detail: "Questions & feedback")
                        }
                        Button { sheet = .business } label: {
                            ProfileTile(emoji: "🏢", title: "For business", detail: "Teams & front desks")
                        }
                    }

                    section("Account") {
                        if account.isSignedIn {
                            ProfileTile(emoji: "", title: account.user?.name ?? "Signed in", detail: account.user?.email ?? "With Apple", indicator: .none, monogram: account.user?.name ?? "")
                        } else {
                            Button { sheet = .signIn } label: {
                                ProfileTile(emoji: "👤", title: "Sign in", detail: "Keep sessions safe")
                            }
                        }
                        Button {
                            Task {
                                await store.restore()
                                note = store.isPremium
                                    ? Note(title: "Premium restored", message: "Your subscription is active on this iPhone.")
                                    : Note(title: "Nothing to restore", message: store.lastError ?? "No active Oris subscription was found for this Apple Account.")
                            }
                        } label: {
                            ProfileTile(emoji: "♻️", title: "Restore", detail: "Past purchases")
                        }
                    }

                    HStack(spacing: 16) {
                        legal("doc.text", "Terms", OrisLinks.terms)
                        legal("hand.raised", "Privacy", OrisLinks.privacy)
                    }
                    .frame(maxWidth: .infinity)

                    if !account.needsSignIn { accountActions }

                    footer
                }
                .padding(.horizontal, OrisTheme.gutter)
                .padding(.top, 4)
                .padding(.bottom, 30)
            }
            .scrollIndicators(.hidden)
            .background { OrisBackdrop() }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button { dismiss() } label: {
                        Image(systemName: "xmark")
                    }
                    .accessibilityLabel("Close profile")
                }
            }
            .sheet(isPresented: $showUsage) {
                UsageSheet()
            }
            .sheet(item: $sheet) { which in
                switch which {
                case .signIn: SignInSheet()
                case .help: FeedbackSheet(kind: .help)
                case .business: FeedbackSheet(kind: .business)
                case .invite: InviteSheet()
                case .words: VocabularySheet()
                }
            }
            .offerCodeRedemption(isPresented: $redeeming) { _ in
                Task {
                    await store.refreshEntitlements()
                    await account.refresh()
                }
            }
            .confirmationDialog("Sign out of Oris?", isPresented: $confirmSignOut, titleVisibility: .visible) {
                Button("Sign out") { Task { await account.signOut() } }
            } message: {
                Text("Your sessions and minutes stay with your account. Sign back in with Apple to pick up where you left off.")
            }
            .alert(note?.title ?? "", isPresented: Binding(get: { note != nil }, set: { if !$0 { note = nil } })) {
                Button("OK") { note = nil }
            } message: {
                Text(note?.message ?? "")
            }
            .fullScreenCover(isPresented: $showDelete) {
                // Gone: back out to the app, signed out. Stayed: nothing changes.
                if account.needsSignIn { dismiss() }
            } content: {
                DeleteAccountView()
            }
            .onChange(of: account.needsSignIn) { _, signedOut in
                if signedOut && !showDelete { dismiss() }
            }
            .sensoryFeedback(.selection, trigger: model.autoSpeak)
            .sensoryFeedback(.selection, trigger: keepTranscripts)
            .sensoryFeedback(.selection, trigger: engine)
            .task { await account.refresh() }
        }
        .preferredColorScheme(appearance.scheme)
    }

    private func go(_ tab: AppTab) {
        dismiss()
        router.tab = tab
    }

    // MARK: Pieces

    /// Sign out and Delete my account, side by side: AeroSIM's frosted
    /// capsules, down to the fill, the stroke and the red.
    private var accountActions: some View {
        HStack(spacing: 12) {
            Button { confirmSignOut = true } label: {
                Text("Sign out")
                    .modifier(FrostedCapsule(stroke: scheme == .dark ? .white.opacity(0.18) : .black.opacity(0.12)))
                    .foregroundStyle(OrisTheme.ink)
            }
            .buttonStyle(.plain)

            Button(role: .destructive) { showDelete = true } label: {
                Text("Delete my account")
                    .modifier(FrostedCapsule(stroke: .red.opacity(0.35)))
                    .foregroundStyle(.red)
            }
            .buttonStyle(.plain)
        }
        .disabled(account.isWorking)
    }

    private struct FrostedCapsule: ViewModifier {
        let stroke: Color

        func body(content: Content) -> some View {
            content
                .font(.orisLabel(.subheadline, weight: .semibold))
                .lineLimit(1)
                .minimumScaleFactor(0.85)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 12)
                .background(
                    Capsule()
                        .fill(.white.opacity(0.11))
                        .overlay(Capsule().strokeBorder(stroke, lineWidth: 0.75))
                )
                .contentShape(.capsule)
        }
    }

    /// Tracked uppercase label with a hairline beneath.
    private func section(_ title: String, @ViewBuilder tiles: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(spacing: 9) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(title.uppercased())
                        .font(.oris(12, weight: .bold, relativeTo: .caption))
                        .tracking(1.6)
                        .foregroundStyle(OrisTheme.ink)
                    Spacer(minLength: 8)
                }
                Rectangle()
                    .fill(OrisTheme.ink.opacity(0.16))
                    .frame(height: 0.5)
            }
            LazyVGrid(columns: columns, spacing: 12) {
                tiles()
            }
            .buttonStyle(PressScaleStyle())
        }
    }

    private func legal(_ symbol: String, _ title: String, _ address: URL) -> some View {
        Link(destination: address) {
            Label(title, systemImage: symbol)
                .font(.orisLabel(.footnote, weight: .medium))
                .foregroundStyle(.secondary)
        }
    }

    private var footer: some View {
        VStack(spacing: 6) {
            HStack(spacing: 7) {
                OrisMark(size: 20)
                Text("Oris")
                    .font(.oris(22, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
            }
            Text("Version \(Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "1.0")")
                .font(.orisLabel(.caption, weight: .regular))
                .foregroundStyle(.tertiary)
        }
        .frame(maxWidth: .infinity)
        .padding(.top, 4)
    }
}

enum ProfileSheet: String, Identifiable {
    case signIn, help, business, invite, words
    var id: String { rawValue }
}

// MARK: - Tile

/// A profile tile: an emoji sticker, title over detail, and what a tap does.
struct ProfileTile: View {
    enum Indicator: Equatable {
        case push, menu, toggle(Bool), none
    }

    let emoji: String
    let title: String
    let detail: String
    var indicator: Indicator = .push
    /// Set for the signed-in tile: the person's initial on an ink disc
    /// (the Apple mark when there's no name) in place of a sticker.
    var monogram: String?

    @Environment(\.colorScheme) private var scheme
    private var dark: Bool { scheme == .dark }

    var body: some View {
        HStack(spacing: 10) {
            if let monogram {
                Circle()
                    .fill(OrisTheme.ink)
                    .frame(width: 28, height: 28)
                    .overlay {
                        if let initial = monogram.trimmingCharacters(in: .whitespaces).first {
                            Text(verbatim: String(initial).uppercased())
                                .font(.oris(14, weight: .bold, relativeTo: .subheadline))
                                .foregroundStyle(OrisTheme.onInk)
                        } else {
                            Image(systemName: "apple.logo")
                                .font(.system(size: 13, weight: .semibold))
                                .foregroundStyle(OrisTheme.onInk)
                                .offset(y: -0.5)
                        }
                    }
                    .frame(width: 30)
                    .accessibilityHidden(true)
            } else {
                Sticker(emoji, size: 22, tilt: 0)
                    .id(emoji)
                    .transition(.scale.combined(with: .opacity))
                    .frame(width: 30)
                    .animation(.spring(duration: 0.3, bounce: 0.4), value: emoji)
            }

            VStack(alignment: .leading, spacing: 1) {
                Text(title)
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(dark ? .white : .black)
                    .lineLimit(1)
                    .minimumScaleFactor(0.75)
                Text(verbatim: detail)
                    .font(.orisLabel(.caption, weight: .regular))
                    .foregroundStyle(dark ? Color.white.opacity(0.62) : Color(white: 0.42))
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            indicatorView
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background {
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .fill(dark ? Color(red: 0.17, green: 0.17, blue: 0.18) : .white)
                .shadow(color: .black.opacity(dark ? 0.35 : 0.12), radius: 10, y: 4)
        }
        .overlay {
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .strokeBorder(dark ? Color.white.opacity(0.08) : Color.black.opacity(0.06), lineWidth: 0.75)
        }
        .contentShape(.rect(cornerRadius: 24))
    }

    @ViewBuilder private var indicatorView: some View {
        let faint = dark ? Color.white.opacity(0.4) : Color.black.opacity(0.4)
        switch indicator {
        case .push:
            Image(systemName: "chevron.forward")
                .font(.caption2.weight(.bold))
                .foregroundStyle(faint)
        case .menu:
            Image(systemName: "chevron.up.chevron.down")
                .font(.caption2.weight(.bold))
                .foregroundStyle(faint)
        case .none:
            EmptyView()
        case .toggle(let on):
            Capsule()
                .fill(on ? AnyShapeStyle(OrisTheme.violet) : AnyShapeStyle(faint.opacity(0.35)))
                .frame(width: 30, height: 18)
                .overlay(alignment: on ? .trailing : .leading) {
                    Circle().fill(.white).padding(2).shadow(color: .black.opacity(0.2), radius: 1, y: 0.5)
                }
                .animation(.spring(duration: 0.3, bounce: 0.3), value: on)
        }
    }
}

// MARK: - Plan

/// Where you stand, at the top of Profile: the plan, the minutes left on a
/// bar, and when more arrive. Tap for the full breakdown.
struct PlanStatusCard: View {
    let usage: UsageMeter
    /// False in a build with no server: on-device only, nothing to count.
    var connected = true
    @State private var grown = false

    private var refill: String {
        guard connected else { return "No signal needed" }
        return usage.refillLine
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Text("\(usage.planName.uppercased()) PLAN")
                    .font(.oris(11, weight: .bold, relativeTo: .caption2))
                    .tracking(1.6)
                    .foregroundStyle(.secondary)
                Spacer()
                Text(refill)
                    .font(.orisLabel(.caption, weight: .medium))
                    .foregroundStyle(.secondary)
            }

            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(connected ? "\(usage.standardMinutesLeft)" : "Unlimited")
                    .font(.oris(44, weight: .thin, relativeTo: .largeTitle))
                    .monospacedDigit()
                    .contentTransition(.numericText())
                Text(connected ? "min left" : "on device")
                    .font(.orisLabel(.body, weight: .bold))
                Spacer()
                Image(systemName: "chevron.forward")
                    .font(.caption.weight(.bold))
                    .foregroundStyle(.tertiary)
            }
            .foregroundStyle(OrisTheme.ink)

            // The allowance, emptying as you talk.
            GeometryReader { proxy in
                ZStack(alignment: .leading) {
                    Capsule().fill(OrisTheme.ink.opacity(0.10))
                    Capsule()
                        .fill(OrisTheme.ink)
                        .frame(width: max(4, proxy.size.width * (grown ? (connected ? usage.standardFraction : 1) : 0)))
                }
            }
            .frame(height: 4)
        }
        .padding(18)
        .orisTile(radius: 26)
        .onAppear {
            withAnimation(.smooth(duration: 0.9).delay(0.15)) { grown = true }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(connected ? "\(usage.planName) plan, \(usage.standardMinutesLeft) minutes left. \(refill)" : "Free, unlimited on-device interpreting")
        .accessibilityHint("Shows your usage")
    }
}

/// The way into Premium: AeroSIM's gold Saturn on ink, one line of what
/// you get, compact enough to sit under the plan card.
struct PremiumRow: View {
    let isPremium: Bool
    let planName: String
    @State private var drift = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(spacing: 12) {
            Image("Saturn")
                .resizable()
                .scaledToFit()
                .frame(width: 58, height: 58)
                .rotationEffect(.degrees(drift ? 4 : -4))
                .offset(y: drift ? -1.5 : 1.5)
                .padding(.vertical, -8)

            VStack(alignment: .leading, spacing: 2) {
                Text(isPremium ? "You’re on \(planName)" : "Oris Premium")
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.onInk)
                Text(isPremium ? "Manage or change your plan" : "Ten hours every month")
                    .font(.orisLabel(.footnote, weight: .regular))
                    .foregroundStyle(OrisTheme.onInk.opacity(0.65))
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
            }

            Spacer(minLength: 4)

            if !isPremium {
                Text("From $4.99")
                    .font(.orisLabel(.footnote, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 7)
                    .background(OrisTheme.onInk, in: .capsule)
            } else {
                Image(systemName: "chevron.forward")
                    .font(.caption.weight(.bold))
                    .foregroundStyle(OrisTheme.onInk.opacity(0.5))
            }
        }
        .padding(.leading, 10)
        .padding(.trailing, 14)
        .padding(.vertical, 12)
        .background(OrisTheme.ink, in: .rect(cornerRadius: 26, style: .continuous))
        .shadow(color: .black.opacity(0.18), radius: 12, y: 6)
        .onAppear {
            guard !reduceMotion else { return }
            withAnimation(.easeInOut(duration: 3.2).repeatForever(autoreverses: true)) { drift = true }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(isPremium ? "You’re on \(planName). Manage plan" : "Oris Premium, 10 hours a month, from $4.99")
    }
}
