import StoreKit
import SwiftUI

// MARK: - Plans

/// A way to pay for Oris. Prices here are the fallback; the App Store's own
/// prices replace them once products load.
struct OrisPlan: Identifiable, Hashable {
    let id: String
    let badge: String
    let name: String
    let pitch: String
    let price: String
    let period: String
    let fineprint: String
    let saving: String?

    static let all: [OrisPlan] = [
        OrisPlan(
            id: "annual", badge: "DIAMOND", name: "Annual",
            pitch: "10 hours of interpreting every month, all year.",
            price: "$4.99", period: "/ month", fineprint: "$59.99 billed yearly", saving: "SAVE 44%"
        ),
        OrisPlan(
            id: "monthly", badge: "GOLD", name: "Monthly",
            pitch: "10 hours of interpreting, one month at a time.",
            price: "$8.99", period: "/ month", fineprint: "$8.99 a month", saving: nil
        ),
        OrisPlan(
            id: "trip", badge: "SILVER", name: "Trip Pass",
            pitch: "3 hours of interpreting for the month you travel.",
            price: "$3.99", period: "/ month", fineprint: "$3.99 a month", saving: nil
        ),
    ]
}

// MARK: - Plans page

/// Oris Premium, sold on what it does for people. Behind the glass,
/// strangers in four cities talk in their own languages and understand each
/// other; in front, the places Oris fits into a life, the plans, and the
/// research. One call to action, pinned, always in reach.
struct PlansView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme
    @Environment(SubscriptionStore.self) private var store
    /// Nothing is chosen for you: the page waits for a tap on a plan.
    @State private var selected: String?
    /// The plans have scrolled into view once.
    @State private var plansSeen = false
    /// Ticks to pass light across the three plans, one after another.
    @State private var nudge = 0
    @State private var notice: Notice?
    @State private var welcome: Welcome?
    @Environment(AppRouter.self) private var router

    private struct Welcome: Identifiable { let id: String }
    @State private var scrolled: CGFloat = 0
    /// The promo field has the keyboard: the slider steps aside for it.
    @State private var typingCode = false

    private struct Notice { let title: String; let message: String }
    /// Shown on its own (from the minutes sheet) or pushed (from Profile).
    var showsClose = true

    /// Why the page is up by itself: free minutes just ran out.
    struct Occasion: Identifiable, Equatable {
        /// The 30 one-time minutes are gone, rather than today's 5.
        let welcomeEnded: Bool
        /// When the next free minutes arrive.
        let back: Date?
        var id: Bool { welcomeEnded }

        var eyebrow: String {
            welcomeEnded ? "THAT’S YOUR \(UsageMeter.welcomeMinutes) FREE MINUTES" : "THAT’S TODAY’S \(UsageMeter.dailyMinutes) FREE MINUTES"
        }

        var next: String {
            let minutes = "\(UsageMeter.dailyMinutes) free minutes"
            guard let back, back > .now else { return "You get \(minutes) every day. Keep talking now with Premium." }
            let time = back.formatted(date: .omitted, time: .shortened)
            let day = Calendar.current.isDateInToday(back) ? "today" : "tomorrow"
            return welcomeEnded
                ? "You get \(minutes) every day, starting \(day) at \(time). Keep talking now with Premium."
                : "\(UsageMeter.dailyMinutes) more arrive \(day) at \(time). Keep talking now with Premium."
        }
    }

    private let occasion: Occasion?

    init(initial: String? = nil, showsClose: Bool = true, occasion: Occasion? = nil) {
        self.occasion = occasion
        _selected = State(initialValue: initial)
        self.showsClose = showsClose
    }

    private var plan: OrisPlan? { OrisPlan.all.first { $0.id == selected } }

    var body: some View {
      ScrollViewReader { scroller in
        ScrollView {
            VStack(spacing: 0) {
                // A window onto the conversation behind.
                Color.clear.frame(height: 372)

                hero
                    .padding(.horizontal, OrisTheme.gutter)
                    .padding(.bottom, 24)

                sectionTitle("WHERE IT CHANGES THINGS")
                UseCaseCarousel()
                    .padding(.bottom, 26)

                VStack(spacing: 26) {
                    VStack(alignment: .leading, spacing: 12) {
                        sectionTitle("CHOOSE YOUR PLAN", padded: false)
                        plates
                            .id("plans")
                            .onScrollVisibilityChange(threshold: 0.35) { visible in
                                if visible { plansSeen = true }
                            }
                        PromoCodeField(typing: $typingCode) { gift in
                            if let plan = gift.plan {
                                // A code that gives a plan gets the same welcome as buying it.
                                welcome = Welcome(id: plan)
                            } else {
                                let minutes = gift.bonusSeconds / 60
                                notice = Notice(title: "\(minutes) \(minutes == 1 ? "minute" : "minutes") added", message: "They’re yours to keep. Oris spends them after your other minutes.")
                            }
                        }
                            .frame(maxWidth: .infinity)
                            .padding(.top, 2)
                    }
                    included
                    ResearchCard()
                    legal
                }
                .padding(.horizontal, OrisTheme.gutter)
                .padding(.bottom, 24)
            }
        }
        .scrollIndicators(.hidden)
        .scrollDismissesKeyboard(.interactively)
        .onScrollGeometryChange(for: CGFloat.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top
        } action: { _, offset in
            scrolled = offset
        }
        .safeAreaInset(edge: .top, spacing: 0) { topBar }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if !typingCode {
                checkout {
                    withAnimation(.smooth(duration: 0.5)) { scroller.scrollTo("plans", anchor: .center) }
                    plansSeen = true
                    nudge += 1
                }
                .transition(.opacity)
            }
        }
        .animation(.smooth(duration: 0.25), value: typingCode)
        .background { StoryBackdrop(focus: min(1, max(0, scrolled / 300))) }
        .toolbarVisibility(.hidden, for: .navigationBar)
        .sensoryFeedback(.selection, trigger: selected)
        .alert(notice?.title ?? "", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK") { notice = nil }
        } message: {
            Text(notice?.message ?? "")
        }
        .task { if store.products.isEmpty { await store.load() } }
        // Until a plan is chosen, light crosses the three of them every few
        // seconds: once they've been seen, and again whenever asked.
        .task(id: plansSeen) {
            guard plansSeen else { return }
            try? await Task.sleep(for: .milliseconds(900))
            while !Task.isCancelled, selected == nil {
                nudge += 1
                try? await Task.sleep(for: .seconds(4.5))
            }
        }
        .fullScreenCover(item: $welcome) { item in
            PremiumWelcome(tier: PlanTier(plan: item.id)) {
                welcome = nil
                router.tab = .interpret
                dismiss()
            }
        }
      }
    }

    // MARK: Top

    private var topBar: some View {
        HStack {
            // On its own page the X sits top right; pushed from Profile, back is on the left.
            if showsClose {
                restoreButton
                Spacer()
                leaveButton("xmark", "Close")
            } else {
                leaveButton("chevron.backward", "Back")
                Spacer()
                restoreButton
            }
        }
        .padding(.horizontal, OrisTheme.gutter)
        .padding(.top, 6)
        .padding(.bottom, 10)
        .background {
            // Content scrolling up softens away under the buttons.
            let ground = StoryBackdrop.ground(scheme == .dark)
            LinearGradient(stops: [.init(color: ground.opacity(0.95), location: 0.55), .init(color: ground.opacity(0), location: 1)], startPoint: .top, endPoint: .bottom)
                .ignoresSafeArea()
                .opacity(min(1, max(0, (scrolled - 260) / 120)))
                .allowsHitTesting(false)
        }
    }

    private func leaveButton(_ symbol: String, _ label: String) -> some View {
        Button { dismiss() } label: {
            Image(systemName: symbol)
                .font(.system(size: 15, weight: .bold))
                .foregroundStyle(OrisTheme.ink)
                .frame(width: 42, height: 42)
                .glassEffect(.regular.interactive(), in: .circle)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }

    private var restoreButton: some View {
        Button {
            Task {
                await store.restore()
                notice = store.isPremium
                    ? Notice(title: "You’re Premium", message: "Your subscription is active on this iPhone.")
                    : Notice(title: "Nothing to restore", message: store.lastError ?? "No active Oris subscription was found for this Apple Account.")
            }
        } label: {
            Text("Restore")
                .font(.orisLabel(.subheadline, weight: .semibold))
                .foregroundStyle(OrisTheme.ink)
                .padding(.horizontal, 16)
                .frame(height: 42)
                .glassEffect(.regular.interactive(), in: .capsule)
        }
        .buttonStyle(.plain)
    }

    // MARK: Hero

    private var hero: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(occasion?.eyebrow ?? "ORIS PREMIUM")
                .font(.oris(11, weight: .bold, relativeTo: .caption2))
                .tracking(2)
                .foregroundStyle(OrisTheme.violet)
            Text("Say yes to every\nconversation.")
                .font(.orisDisplay(.largeTitle, weight: .light))
                .foregroundStyle(OrisTheme.ink)
                .fixedSize(horizontal: false, vertical: true)
            Text(occasion?.next ?? "Ten hours of live interpreting every month, for the trips, friendships and work that used to stop at hello.")
                .font(.orisLabel(.body, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .fixedSize(horizontal: false, vertical: true)
            Label("Runs on the most advanced speech and translation technology in the world.", systemImage: "sparkles")
                .font(.orisLabel(.footnote, weight: .medium))
                .foregroundStyle(OrisTheme.ink.opacity(0.75))
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func sectionTitle(_ text: String, padded: Bool = true) -> some View {
        Text(text)
            .font(.oris(11, weight: .bold, relativeTo: .caption2))
            .tracking(1.6)
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, padded ? OrisTheme.gutter : 0)
            .padding(.bottom, padded ? 12 : 0)
    }

    // MARK: Plates

    private var plates: some View {
        VStack(spacing: 10) {
            ForEach(Array(OrisPlan.all.enumerated()), id: \.element) { index, option in
                PlanPlate(
                    plan: option, price: storePrice(option) ?? option.price, value: valueLine(option),
                    isSelected: option.id == selected, order: index, nudge: selected == nil ? nudge : 0
                ) {
                    withAnimation(.spring(duration: 0.45, bounce: 0.32)) { selected = option.id }
                }
                // Each plan rises into place as the list scrolls into view.
                .opacity(plansSeen ? 1 : 0)
                .offset(y: plansSeen ? 0 : 26)
                .blur(radius: plansSeen ? 0 : 6)
                .animation(.spring(duration: 0.6, bounce: 0.22).delay(Double(index) * 0.09), value: plansSeen)
            }
        }
    }

    // MARK: Included

    private var included: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("EVERY PLAN INCLUDES")
                .font(.oris(11, weight: .bold, relativeTo: .caption2))
                .tracking(1.6)
                .foregroundStyle(.secondary)
            feature("clock", "Ten hours of interpreting", "Refilled every month. Trip Pass gives three hours.")
            feature("captions.bubble", "Live subtitles", "Read every word as they say it, in your language.")
            feature("globe", "50+ languages, both ways", "Switch pairs mid-trip. No downloads to manage.")
            feature("text.page", "Saved sessions", "Every conversation kept as a transcript you can search.")
            feature("speaker.wave.2", "Read aloud", "Your words spoken in their language, in a natural voice.")
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .glassEffect(.regular, in: .rect(cornerRadius: 28, style: .continuous))
    }

    private func feature(_ symbol: String, _ title: String, _ detail: String) -> some View {
        HStack(alignment: .top, spacing: 14) {
            Image(systemName: symbol)
                .font(.system(size: 17, weight: .regular))
                .foregroundStyle(OrisTheme.ink)
                .frame(width: 24)
                .padding(.top, 1)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                Text(detail)
                    .font(.orisLabel(.footnote, weight: .regular))
                    .foregroundStyle(OrisTheme.graphite)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
    }

    /// What App Review asks for on a subscription page: what renews, when,
    /// how to cancel, and links to the terms and privacy policy.
    private var legal: some View {
        VStack(spacing: 10) {
            Text("Payment is charged to your Apple Account at confirmation. The subscription renews automatically unless cancelled at least 24 hours before the end of the period. Manage or cancel anytime in Settings › Apple Account › Subscriptions.")
                .font(.orisLabel(.caption2, weight: .regular))
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            HStack(spacing: 18) {
                Link("Terms", destination: OrisLinks.terms)
                Link("Privacy", destination: OrisLinks.privacy)
                if store.isPremium {
                    Button("Manage") {
                        Task {
                            guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene else { return }
                            try? await AppStore.showManageSubscriptions(in: scene)
                        }
                    }
                }
            }
            .font(.orisLabel(.footnote, weight: .semibold))
            .foregroundStyle(OrisTheme.graphite)
        }
    }

    /// What the money buys, in conversations and price per hour.
    private func valueLine(_ option: OrisPlan) -> String {
        let tier = PlanTier(plan: option.id)
        let fallback: Decimal = switch option.id {
        case "annual": 59.99
        case "monthly": 8.99
        default: 3.99
        }
        let product = store.product(forPlan: option.id)
        var perHour = (product?.price ?? fallback) / tier.hours, floored = Decimal()
        NSDecimalRound(&floored, &perHour, 2, .down)
        let hour = product.map { floored.formatted($0.priceFormatStyle) } ?? floored.formatted(.currency(code: "USD"))
        return hour
    }

    /// The App Store's own price for the plan, in the user's currency.
    private func storePrice(_ option: OrisPlan) -> String? {
        guard let product = store.product(forPlan: option.id) else { return nil }
        if option.id == "annual", let yearly = product.subscription, yearly.subscriptionPeriod.unit == .year {
            // Round down to the cent, so $59.99 a year reads $4.99, never $5.00.
            var monthly = product.price / 12, floored = Decimal()
            NSDecimalRound(&floored, &monthly, 2, .down)
            return floored.formatted(product.priceFormatStyle)
        }
        return product.displayPrice
    }

    private func buy() async {
        guard let plan else { return }
        switch await store.purchase(plan: plan.id) {
        case .purchased:
            welcome = Welcome(id: plan.id)
        case .pending:
            notice = Notice(title: "Waiting for approval", message: "We’ll unlock Premium as soon as the App Store confirms it.")
        case .cancelled:
            if let error = store.lastError {
                notice = Notice(title: "Couldn’t open the App Store", message: error)
            }
        }
    }

    // MARK: Checkout

    private var finePrint: String {
        guard let plan else { return "Three plans · Cancel anytime in Settings" }
        let price = store.product(forPlan: plan.id).map { "\($0.displayPrice) \(plan.id == "annual" ? "billed yearly" : "a month")" } ?? plan.fineprint
        return "\(price) · Cancel anytime in Settings"
    }


    /// The slider waits, dimmed, until a plan is chosen; touching it before
    /// then brings the plans to the middle of the screen.
    private func checkout(showPlans: @escaping () -> Void) -> some View {
        VStack(spacing: 8) {
            SlideToUpgrade(label: plan == nil ? "choose a plan" : plan?.id == "trip" ? "slide to get the pass" : "slide to go Premium", busy: store.isPurchasing) {
                Task { await buy() }
            }
            .allowsHitTesting(plan != nil)
            .overlay {
                if plan == nil {
                    Color.clear.contentShape(.rect).onTapGesture(perform: showPlans)
                        .accessibilityLabel("Choose a plan")
                        .accessibilityAddTraits(.isButton)
                }
            }

            Text(finePrint)
                .font(.orisLabel(.caption, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .contentTransition(.opacity)
        }
        .animation(.smooth(duration: 0.3), value: selected)
        .padding(.horizontal, OrisTheme.gutter)
        .padding(.top, 14)
        .padding(.bottom, 6)
        .background {
            let ground = StoryBackdrop.ground(scheme == .dark)
            LinearGradient(stops: [.init(color: ground.opacity(0), location: 0), .init(color: ground.opacity(0.97), location: 0.32)], startPoint: .top, endPoint: .bottom)
                .ignoresSafeArea()
                .allowsHitTesting(false)
        }
    }
}

// MARK: - Promo code

/// A promo code, checked by our own server. A code gives what its row in
/// the database says: bonus minutes, a plan for some days, or both.
private struct PromoCodeField: View {
    @Environment(Account.self) private var account
    @Binding var typing: Bool
    var redeemed: (APIPromo) -> Void
    @State private var code = ""
    @State private var busy = false
    /// Why the last code didn't work, in the server's words.
    @State private var problem: String?
    @State private var shakes = 0
    @FocusState private var focused: Bool

    /// Codes are capital letters and digits; anything else typed is dropped.
    private var entry: Binding<String> {
        Binding(get: { code }, set: { typed in
            code = String(typed.uppercased().filter { $0.isASCII && ($0.isLetter || $0.isNumber) }.prefix(32))
        })
    }

    private var cleaned: String { code }
    @State private var open = false

    var body: some View {
        VStack(spacing: 6) {
            field
            if let problem {
                Text(problem)
                    .font(.orisLabel(.caption, weight: .medium))
                    .foregroundStyle(Color(red: 0.86, green: 0.24, blue: 0.27))
                    .transition(.opacity.combined(with: .move(edge: .top)))
            }
        }
        .animation(.smooth(duration: 0.25), value: problem)
    }

    private var field: some View {
        HStack(spacing: 8) {
            Image(systemName: "ticket")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(OrisTheme.graphite)

            if open {
                TextField("Promo code", text: entry)
                    .font(.orisLabel(.footnote, weight: .bold))
                    .tracking(cleaned.isEmpty ? 0 : 1)
                    .foregroundStyle(OrisTheme.ink)
                    .textInputAutocapitalization(.characters)
                    .autocorrectionDisabled()
                    .submitLabel(.go)
                    .focused($focused)
                    .frame(maxHeight: .infinity)
                    .onSubmit(apply)
                    .transition(.opacity)

                if !cleaned.isEmpty {
                    Button(action: apply) {
                        ZStack {
                            Text("Apply").opacity(busy ? 0 : 1)
                            if busy { ProgressView().controlSize(.mini).tint(OrisTheme.onInk) }
                        }
                        .font(.orisLabel(.caption, weight: .bold))
                        .foregroundStyle(OrisTheme.onInk)
                        .padding(.horizontal, 12)
                        .frame(height: 26)
                        .background(OrisTheme.ink, in: .capsule)
                    }
                    .buttonStyle(PressScaleStyle())
                    .disabled(busy)
                    .transition(.scale(scale: 0.7).combined(with: .opacity))
                }
            } else {
                Text("Have a promo code?")
                    .font(.orisLabel(.footnote, weight: .medium))
                    .foregroundStyle(OrisTheme.graphite)
                    .fixedSize()
                    .transition(.opacity)
            }
        }
        .padding(.leading, open ? 14 : 12)
        .padding(.trailing, open ? 7 : 12)
        .frame(maxWidth: open ? .infinity : nil)
        .frame(height: open ? 40 : 30)
        // Closed it is a quiet line of text; opened, the glass grows out to a field.
        .glassEffect(open ? .regular : .identity, in: .capsule)
        .contentShape(.capsule)
        .overlay {
            // Closed, the whole line is the button that opens it.
            if !open {
                Button {
                    withAnimation(.spring(duration: 0.45, bounce: 0.28)) { open = true }
                    Task {
                        try? await Task.sleep(for: .milliseconds(120))
                        focused = true
                    }
                } label: {
                    Color.clear.contentShape(.capsule)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Have a promo code?")
            }
        }
        .onChange(of: focused) { _, now in
            typing = now
            // Left empty, it folds away again.
            if !now, cleaned.isEmpty {
                withAnimation(.spring(duration: 0.4, bounce: 0.15)) { open = false }
            }
        }
        .animation(.spring(duration: 0.35, bounce: 0.3), value: cleaned.isEmpty)
        .sensoryFeedback(.selection, trigger: open)
        .sensoryFeedback(.error, trigger: shakes)
        .modifier(Shake(shakes: CGFloat(shakes)))
        .animation(.linear(duration: 0.35), value: shakes)
        .onChange(of: code) { problem = nil }
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(open ? [] : .isButton)
    }

    private func apply() {
        guard !cleaned.isEmpty, !busy else { return }
        busy = true
        Task {
            defer { busy = false }
            do {
                let gift = try await account.redeem(promo: cleaned)
                focused = false
                code = ""
                redeemed(gift)
            } catch {
                problem = (error as? APIFailure)?.message ?? "Couldn’t check that code. Try again."
                shakes += 1
            }
        }
    }
}

/// A quick side-to-side shake for a refused entry.
private struct Shake: GeometryEffect {
    var shakes: CGFloat
    var animatableData: CGFloat {
        get { shakes }
        set { shakes = newValue }
    }

    func effectValue(size: CGSize) -> ProjectionTransform {
        ProjectionTransform(CGAffineTransform(translationX: 6 * sin(shakes * .pi * 4), y: 0))
    }
}

// MARK: - Plate

/// One plan as a tile of its own metal. Its emblem doubles as the
/// selector; choosing it lifts the tile, glints the emblem, sweeps light
/// across the glass and opens a line on what the money buys.
private struct PlanPlate: View {
    let plan: OrisPlan
    let price: String
    /// "About 60 conversations a month · $0.49 an hour".
    let value: String
    let isSelected: Bool
    /// Place in the list, so the light reaches each plan in turn.
    var order = 0
    /// Changes to send a soft pass of light across the glass.
    var nudge = 0
    var choose: () -> Void

    @State private var sweep: CGFloat = -1.2
    @State private var lift = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var tier: PlanTier { PlanTier(plan: plan.id) }
    private let shape = RoundedRectangle(cornerRadius: 24, style: .continuous)

    var body: some View {
        Button(action: choose) {
          VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .center, spacing: 14) {
                TierEmblem(tier: tier, lit: isSelected)

                VStack(alignment: .leading, spacing: 5) {
                    HStack(spacing: 6) {
                        Text(plan.name)
                            .font(.orisLabel(.body, weight: .bold))
                            .foregroundStyle(OrisTheme.ink)
                            .lineLimit(1)
                            .fixedSize()
                        TierBadge(tier: tier)
                    }
                    Text(plan.pitch)
                        .font(.orisLabel(.caption, weight: .regular))
                        .foregroundStyle(OrisTheme.graphite)
                        .fixedSize(horizontal: false, vertical: true)
                }

                Spacer(minLength: 4)

                VStack(alignment: .trailing, spacing: 1) {
                    Text(price)
                        .font(.oris(22, weight: .bold, relativeTo: .title3))
                        .foregroundStyle(OrisTheme.ink)
                        .contentTransition(.numericText())
                    Text(plan.period)
                        .font(.orisLabel(.caption, weight: .medium))
                        .foregroundStyle(OrisTheme.graphite)
                    if let saving = plan.saving {
                        Text(saving)
                            .font(.oris(11, weight: .heavy, relativeTo: .caption2))
                            .tracking(0.4)
                            .foregroundStyle(Color(red: 1.0, green: 0.30, blue: 0.32))
                            .padding(.top, 3)
                    }
                }
            }
            if isSelected {
                Rectangle()
                    .fill(OrisTheme.hairline)
                    .frame(height: 0.75)
                    .transition(.opacity)
                PlanValue(tier: tier, perHour: value)
                    .transition(.blurReplace.combined(with: .move(edge: .top)))
            }
          }
            .padding(.vertical, isSelected ? 18 : 15)
            .padding(.horizontal, 16)
            .glassEffect(
                isSelected ? .regular.tint(tier.mid.opacity(0.22)).interactive() : .regular.interactive(),
                in: shape
            )
            .overlay {
                // A pass of light across the glass when it's chosen.
                GeometryReader { proxy in
                    LinearGradient(colors: [.clear, .white.opacity(0.45), .clear], startPoint: .leading, endPoint: .trailing)
                        .frame(width: proxy.size.width * 0.35)
                        .rotationEffect(.degrees(18))
                        .offset(x: proxy.size.width * sweep)
                }
                .clipShape(shape)
                .allowsHitTesting(false)
            }
            .overlay {
                shape.strokeBorder(
                    LinearGradient(colors: [tier.light, tier.deep.opacity(0.7)], startPoint: .topLeading, endPoint: .bottomTrailing),
                    lineWidth: isSelected ? 1.5 : 0
                )
            }
            .shadow(color: tier.deep.opacity(isSelected ? 0.25 : 0), radius: 14, y: 6)
            .scaleEffect(isSelected ? 1 : (lift ? 0.99 : 0.975))
            .contentShape(shape)
        }
        .buttonStyle(.plain)
        .onChange(of: isSelected) { _, now in
            guard now, !reduceMotion else { return }
            sweep = -1.2
            withAnimation(.easeInOut(duration: 0.8).delay(0.05)) { sweep = 1.4 }
        }
        .onChange(of: nudge) { _, tick in
            guard tick > 0, !isSelected, !reduceMotion else { return }
            Task {
                try? await Task.sleep(for: .milliseconds(order * 220))
                sweep = -1.2
                withAnimation(.easeInOut(duration: 0.9)) { sweep = 1.4 }
                withAnimation(.spring(duration: 0.35, bounce: 0.3)) { lift = true }
                try? await Task.sleep(for: .milliseconds(380))
                withAnimation(.spring(duration: 0.5, bounce: 0.2)) { lift = false }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(plan.name), \(tier.hype.capitalized). \(price) \(plan.period). \(plan.pitch)")
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}

// MARK: - Slide to upgrade

/// iOS 6's slide to unlock, made into the checkout: a recessed track, a
/// chrome knob with an arrow, and light sweeping across the words. Drag
/// the knob to the end to buy; let go early and it springs home.
private struct SlideToUpgrade: View {
    let label: String
    var busy = false
    var onComplete: () -> Void

    @State private var offset: CGFloat = 0
    @State private var sweep = false
    @State private var done = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private let knob = CGSize(width: 68, height: 52)
    private let inset: CGFloat = 5

    var body: some View {
        GeometryReader { proxy in
            let travel = proxy.size.width - knob.width - inset * 2
            let progress = travel > 0 ? offset / travel : 0

            ZStack(alignment: .leading) {
                track

                // The words, with light passing across them.
                Text(label)
                    .font(.orisDisplay(.title3, weight: .light))
                    .foregroundStyle(.white.opacity(0.35))
                    .overlay {
                        LinearGradient(colors: [.clear, .white, .clear], startPoint: .leading, endPoint: .trailing)
                            .frame(width: 90)
                            .offset(x: sweep ? 170 : -170)
                            .frame(maxWidth: .infinity)
                            .mask(Text(label).font(.orisDisplay(.title3, weight: .light)).fixedSize())
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.leading, knob.width)
                    .opacity(1 - progress * 1.6)

                chromeKnob
                    .offset(x: inset + offset)
                    .gesture(
                        DragGesture()
                            .onChanged { value in
                                offset = min(max(0, value.translation.width), travel)
                            }
                            .onEnded { _ in
                                if offset > travel * 0.9 {
                                    withAnimation(.spring(duration: 0.12, bounce: 0)) { offset = travel }
                                    // The click lands as the knob seats at the end.
                                    SlideSound.unlock()
                                    done += 1
                                    onComplete()
                                } else {
                                    withAnimation(.spring(duration: 0.45, bounce: 0)) { offset = 0 }
                                }
                            }
                    )
            }
        }
        .frame(height: knob.height + inset * 2)
        .sensoryFeedback(.impact(weight: .medium), trigger: done)
        .onChange(of: busy) { _, isBusy in
            // Hold the knob home while Apple's sheet is up, then slide back.
            if !isBusy { withAnimation(.spring(duration: 0.5, bounce: 0)) { offset = 0 } }
        }
        .task(id: done) {
            // If the sheet never came up (no products), still return home.
            try? await Task.sleep(for: .seconds(1.2))
            if !busy { withAnimation(.spring(duration: 0.5, bounce: 0)) { offset = 0 } }
        }
        .onAppear {
            guard !reduceMotion else { return }
            withAnimation(.linear(duration: 2.4).repeatForever(autoreverses: false)) { sweep = true }
        }
        .accessibilityElement()
        .accessibilityLabel(label)
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { onComplete() }
    }

    /// Pressed into the surface: dark, with shade along the top edge and
    /// a lip of light along the bottom.
    private var track: some View {
        RoundedRectangle(cornerRadius: 16, style: .continuous)
            .fill(LinearGradient(colors: [Color(white: 0.03), Color(white: 0.10)], startPoint: .top, endPoint: .bottom))
            .overlay {
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .strokeBorder(
                        LinearGradient(colors: [.black.opacity(0.9), .white.opacity(0.22)], startPoint: .top, endPoint: .bottom),
                        lineWidth: 1
                    )
            }
            .shadow(color: .white.opacity(0.08), radius: 0, y: 1)
    }

    /// The iOS 6 knob: a white chrome key with a grey arrow pressed into it.
    private var chromeKnob: some View {
        RoundedRectangle(cornerRadius: 12, style: .continuous)
            .fill(LinearGradient(
                stops: [
                    .init(color: .white, location: 0),
                    .init(color: Color(white: 0.93), location: 0.48),
                    .init(color: Color(white: 0.82), location: 0.52),
                    .init(color: Color(white: 0.90), location: 1),
                ],
                startPoint: .top, endPoint: .bottom
            ))
            .overlay {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .strokeBorder(LinearGradient(colors: [.white, Color(white: 0.55)], startPoint: .top, endPoint: .bottom), lineWidth: 0.75)
            }
            .overlay {
                ZStack {
                    Image(systemName: "arrow.right")
                        .font(.system(size: 22, weight: .heavy))
                        .foregroundStyle(.white)
                        .offset(y: 1)
                    Image(systemName: "arrow.right")
                        .font(.system(size: 22, weight: .heavy))
                        .foregroundStyle(LinearGradient(colors: [Color(white: 0.62), Color(white: 0.42)], startPoint: .top, endPoint: .bottom))
                }
            }
            .frame(width: knob.width, height: knob.height)
            .shadow(color: .black.opacity(0.5), radius: 3, y: 2)
    }
}

// MARK: - Hero art

enum PlansPalette {
    static let brand = LinearGradient(
        colors: [Color(red: 0.58, green: 0.34, blue: 1.0), Color(red: 0.95, green: 0.36, blue: 0.75)],
        startPoint: .leading, endPoint: .trailing
    )
    static let button = LinearGradient(
        colors: [Color(red: 0.36, green: 0.30, blue: 0.95), Color(red: 0.55, green: 0.28, blue: 0.95)],
        startPoint: .leading, endPoint: .trailing
    )
    /// The colours that run round the call to action.
    static let ring: [Color] = [
        Color(red: 0.55, green: 0.40, blue: 1.0),
        Color(red: 1.0, green: 0.42, blue: 0.78),
        Color(red: 1.0, green: 0.70, blue: 0.35),
        Color(red: 0.35, green: 0.85, blue: 1.0),
        Color(red: 0.55, green: 0.40, blue: 1.0),
    ]
}

/// Night sky into violet into the page, as one sweep.
// MARK: - Bounce ring

extension View {
    /// AeroSIM's nudge: a colourful ring that springs in round the next
    /// thing to tap, breathes out, and comes back, until it isn't needed.
    func bounceRing(active: Bool, outset: CGFloat = 5) -> some View {
        modifier(BounceRing(active: active, outset: outset))
    }
}

private struct BounceRing: ViewModifier {
    let active: Bool
    let outset: CGFloat
    @State private var level: Double = 0
    @State private var loop: Task<Void, Never>?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        content
            .overlay {
                Capsule()
                    .strokeBorder(AngularGradient(colors: PlansPalette.ring, center: .center), lineWidth: 2.5)
                    .padding(-outset)
                    .opacity(level)
                    .scaleEffect(1 + 0.05 * (1 - level))
                    .allowsHitTesting(false)
            }
            .shadow(color: Color(red: 0.75, green: 0.40, blue: 1.0).opacity(0.45 * level), radius: 16, y: 4)
            .onAppear { if active { start() } }
            .onChange(of: active) { _, on in on ? start() : stop() }
            .onDisappear { loop?.cancel() }
    }

    private func start() {
        loop?.cancel()
        guard !reduceMotion else {
            withAnimation(.easeOut(duration: 0.2)) { level = 0.85 }
            return
        }
        loop = Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(450))
            while !Task.isCancelled {
                withAnimation(.spring(duration: 0.45, bounce: 0.55)) { level = 1 }
                try? await Task.sleep(for: .milliseconds(900))
                guard !Task.isCancelled else { return }
                withAnimation(.easeIn(duration: 0.6)) { level = 0.15 }
                try? await Task.sleep(for: .milliseconds(900))
            }
        }
    }

    private func stop() {
        loop?.cancel()
        withAnimation(.easeOut(duration: 0.3)) { level = 0 }
    }
}

// MARK: - Status bar (Profile)

/// The plan you're on, as a bar: minutes left on a ring, the plan's name
/// set large, a line on what Premium adds. Tap to see every plan.
struct PremiumStatusBar: View {
    let usage: UsageMeter
    /// False in a build with no server: there are no cloud minutes to show.
    var connected = true
    @Environment(\.colorScheme) private var scheme
    @State private var grown = false

    var body: some View {
        HStack(spacing: 14) {
            ZStack {
                Circle().stroke(OrisTheme.ink.opacity(0.10), lineWidth: 5)
                Circle()
                    .trim(from: 0, to: grown ? usage.standardFraction : 0)
                    .stroke(AngularGradient(colors: PlansPalette.ring, center: .center), style: StrokeStyle(lineWidth: 5, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                VStack(spacing: -3) {
                    Text(connected ? "\(usage.standardMinutesLeft)" : "∞")
                        .font(.oris(19, weight: .bold, relativeTo: .title3))
                        .monospacedDigit()
                    Text(connected ? "min" : "device")
                        .font(.orisLabel(.caption2, weight: .bold))
                        .foregroundStyle(.secondary)
                }
                .foregroundStyle(OrisTheme.ink)
            }
            .frame(width: 62, height: 62)

            VStack(alignment: .leading, spacing: 2) {
                Text(usage.planName.uppercased())
                    .font(.system(size: 40, weight: .heavy))
                    .fontWidth(.compressed)
                    .foregroundStyle(OrisTheme.ink)
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
                Text(usage.isPremium ? "Every accent, every language" : "Premium: 10 hours a month")
                    .font(.orisLabel(.footnote, weight: .semibold))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
            }

            Spacer(minLength: 4)

            HStack(spacing: 4) {
                Text("Plans")
                Image(systemName: "chevron.forward")
            }
            .font(.orisLabel(.footnote, weight: .bold))
            .foregroundStyle(.white)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(PlansPalette.brand, in: .capsule)
        }
        .padding(16)
        .background {
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .fill(scheme == .dark ? Color(red: 0.17, green: 0.17, blue: 0.18) : .white)
                .shadow(color: .black.opacity(scheme == .dark ? 0.35 : 0.12), radius: 12, y: 5)
        }
        .overlay {
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .strokeBorder(scheme == .dark ? Color.white.opacity(0.08) : Color.black.opacity(0.06), lineWidth: 0.75)
        }
        .onAppear {
            withAnimation(.spring(duration: 1.1, bounce: 0.15).delay(0.2)) { grown = true }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(usage.planName) plan, \(usage.standardMinutesLeft) minutes left. See plans")
    }
}
