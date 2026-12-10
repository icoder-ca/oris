import SwiftUI

// The three ways to pay, as three things you'd want to own: a silver
// ticket for one trip, a gold coin for the month, a diamond for the year.
// Each tile carries its own metal, so choosing one feels like picking it up.

enum PlanTier: String {
    case diamond, gold, silver

    init(plan: String) {
        switch plan {
        case "annual": self = .diamond
        case "monthly": self = .gold
        default: self = .silver
        }
    }

    var name: String {
        switch self {
        case .diamond: "Diamond"
        case .gold: "Gold"
        case .silver: "Silver"
        }
    }

    var symbol: String {
        switch self {
        case .diamond: "crown.fill"
        case .gold: "flame.fill"
        case .silver: "airplane"
        }
    }

    /// The suggestion on the plan: why someone would pick it.
    var hype: String {
        switch self {
        case .diamond: "BEST VALUE"
        case .gold: "MOST POPULAR"
        case .silver: "FOR ONE TRIP"
        }
    }

    /// The Saturn that stands for the plan.
    var planet: String {
        switch self {
        case .diamond: "SaturnDiamond"
        case .gold: "Saturn"
        case .silver: "SaturnSilver"
        }
    }

    /// Light, mid and deep tones of the metal.
    var light: Color {
        switch self {
        case .diamond: Color(red: 0.90, green: 0.97, blue: 1.00)
        case .gold: Color(red: 1.00, green: 0.93, blue: 0.66)
        case .silver: Color(red: 0.97, green: 0.97, blue: 0.98)
        }
    }

    var mid: Color {
        switch self {
        case .diamond: Color(red: 0.60, green: 0.83, blue: 1.00)
        case .gold: Color(red: 0.96, green: 0.76, blue: 0.30)
        case .silver: Color(red: 0.78, green: 0.79, blue: 0.83)
        }
    }

    var deep: Color {
        switch self {
        case .diamond: Color(red: 0.30, green: 0.50, blue: 0.95)
        case .gold: Color(red: 0.70, green: 0.48, blue: 0.08)
        case .silver: Color(red: 0.50, green: 0.52, blue: 0.57)
        }
    }

    /// Lettering on the metal: dark enough to read at a glance.
    var ink: Color {
        switch self {
        case .diamond: Color(red: 0.05, green: 0.17, blue: 0.38)
        case .gold: Color(red: 0.34, green: 0.22, blue: 0.02)
        case .silver: Color(red: 0.18, green: 0.19, blue: 0.22)
        }
    }

    /// Hours of interpreting a period buys, for the value line.
    var hours: Decimal {
        switch self {
        case .diamond: 120
        case .gold: 10
        case .silver: 3
        }
    }

    /// Why this amount is enough.
    var reassurance: String {
        switch self {
        case .diamond: "Our best deal"
        case .gold: "Plenty for a busy month"
        case .silver: "Enough for a trip abroad"
        }
    }

    /// Ten-minute conversations a month.
    var conversations: Int {
        switch self {
        case .diamond, .gold: 60
        case .silver: 18
        }
    }
}

// MARK: - Badge

/// The tier's name on a bar of its metal: dark lettering, a lip of light
/// along the top, a darker edge below. Flat, no spinning.
struct TierBadge: View {
    let tier: PlanTier

    var body: some View {
        HStack(spacing: 4) {
            if tier == .diamond {
                // The top plan wears a small crown sticker, not a glyph.
                Sticker("👑", size: 10, tilt: 0)
                    .frame(width: 12, height: 10)
            } else {
                Image(systemName: tier.symbol)
                    .font(.system(size: 7.5, weight: .heavy))
            }
            Text(tier.hype)
                .font(.oris(9, weight: .bold, relativeTo: .caption2))
                .tracking(0.5)
                .lineLimit(1)
                .fixedSize()
        }
        .foregroundStyle(tier.ink)
        .padding(.horizontal, 6)
        .padding(.vertical, 3.5)
        .background {
            Capsule().fill(LinearGradient(colors: [tier.light, tier.mid, tier.light], startPoint: .topLeading, endPoint: .bottomTrailing))
        }
        .overlay {
            Capsule().strokeBorder(
                LinearGradient(colors: [.white.opacity(0.9), tier.deep.opacity(0.45)], startPoint: .top, endPoint: .bottom),
                lineWidth: 0.75
            )
        }
        .accessibilityLabel(tier.hype.capitalized)
    }
}

// MARK: - Emblems

/// The tier as an object: diamond, coin or ticket. `lit` when its plan is
/// chosen: full colour and a glint. Otherwise it rests, quieter.
struct TierEmblem: View {
    let tier: PlanTier
    var lit: Bool
    var size: CGFloat = 46

    @State private var glint = false
    @State private var float = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Group {
            if tier == .silver {
                SilverTicket(tier: tier)
            } else {
                Image(tier.planet)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFit()
                    .scaleEffect(1.35)
            }
        }
        .rotationEffect(.degrees(lit ? -6 : 0))
        .offset(y: lit && float ? -2 : 0)
        .frame(width: size, height: size)
        .overlay(alignment: .topTrailing) {
            Sparkle()
                .fill(.white)
                .frame(width: size * 0.32, height: size * 0.32)
                .shadow(color: .white, radius: 3)
                .scaleEffect(glint ? 1 : 0.1)
                .opacity(glint ? 1 : 0)
                .offset(x: size * 0.06, y: -size * 0.06)
        }
        .saturation(lit ? 1 : 0.8)
        .opacity(lit ? 1 : 0.85)
        .scaleEffect(lit ? 1.06 : 1)
        .shadow(color: tier.deep.opacity(lit ? 0.45 : 0), radius: 10, y: 4)
        .onChange(of: lit) { _, now in
            if now { flash() }
        }
        .onAppear {
            if lit { flash() }
            guard !reduceMotion else { return }
            withAnimation(.easeInOut(duration: 2.4).repeatForever(autoreverses: true)) { float = true }
        }
        .accessibilityHidden(true)
    }

    private func flash() {
        guard !reduceMotion else { return }
        withAnimation(.spring(duration: 0.35, bounce: 0.5).delay(0.1)) { glint = true }
        Task {
            try? await Task.sleep(for: .milliseconds(750))
            withAnimation(.easeOut(duration: 0.4)) { glint = false }
        }
    }
}

/// A brilliant-cut diamond in profile: table, crown, girdle, pavilion.
private struct DiamondGem: View {
    let tier: PlanTier

    var body: some View {
        GeometryReader { proxy in
            let s = proxy.size
            ZStack {
                DiamondOutline()
                    .fill(LinearGradient(
                        colors: [tier.light, tier.mid, Color(red: 0.80, green: 0.76, blue: 1.0), tier.deep],
                        startPoint: .topLeading, endPoint: .bottomTrailing
                    ))
                // The lower half sits in shadow.
                DiamondPavilionLeft()
                    .fill(tier.deep.opacity(0.28))
                DiamondFacets()
                    .stroke(.white.opacity(0.75), style: StrokeStyle(lineWidth: max(0.6, s.width * 0.018), lineJoin: .round))
                DiamondOutline()
                    .stroke(.white.opacity(0.9), style: StrokeStyle(lineWidth: max(0.8, s.width * 0.022), lineJoin: .round))
            }
        }
        .padding(2)
    }
}

private struct DiamondOutline: Shape {
    nonisolated func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.minX + r.width * 0.28, y: r.minY + r.height * 0.12))
        p.addLine(to: CGPoint(x: r.minX + r.width * 0.72, y: r.minY + r.height * 0.12))
        p.addLine(to: CGPoint(x: r.minX + r.width * 0.98, y: r.minY + r.height * 0.38))
        p.addLine(to: CGPoint(x: r.midX, y: r.maxY - r.height * 0.04))
        p.addLine(to: CGPoint(x: r.minX + r.width * 0.02, y: r.minY + r.height * 0.38))
        p.closeSubpath()
        return p
    }
}

private struct DiamondPavilionLeft: Shape {
    nonisolated func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.minX + r.width * 0.02, y: r.minY + r.height * 0.38))
        p.addLine(to: CGPoint(x: r.midX, y: r.minY + r.height * 0.38))
        p.addLine(to: CGPoint(x: r.midX, y: r.maxY - r.height * 0.04))
        p.closeSubpath()
        return p
    }
}

private struct DiamondFacets: Shape {
    nonisolated func path(in r: CGRect) -> Path {
        func pt(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: r.minX + r.width * x, y: r.minY + r.height * y) }
        var p = Path()
        p.move(to: pt(0.02, 0.38)); p.addLine(to: pt(0.98, 0.38))
        p.move(to: pt(0.28, 0.12)); p.addLine(to: pt(0.20, 0.38)); p.addLine(to: pt(0.5, 0.96))
        p.move(to: pt(0.72, 0.12)); p.addLine(to: pt(0.80, 0.38)); p.addLine(to: pt(0.5, 0.96))
        p.move(to: pt(0.41, 0.12)); p.addLine(to: pt(0.5, 0.38)); p.addLine(to: pt(0.59, 0.12))
        p.move(to: pt(0.20, 0.38)); p.addLine(to: pt(0.41, 0.12))
        p.move(to: pt(0.80, 0.38)); p.addLine(to: pt(0.59, 0.12))
        p.move(to: pt(0.5, 0.38)); p.addLine(to: pt(0.5, 0.96))
        return p
    }
}

/// A gold coin struck with the Oris O.
private struct GoldCoin: View {
    let tier: PlanTier

    var body: some View {
        GeometryReader { proxy in
            let s = proxy.size.width
            ZStack {
                Circle()
                    .fill(LinearGradient(colors: [tier.light, tier.mid, tier.deep], startPoint: .topLeading, endPoint: .bottomTrailing))
                Circle()
                    .strokeBorder(LinearGradient(colors: [tier.deep, tier.light], startPoint: .topLeading, endPoint: .bottomTrailing), lineWidth: s * 0.07)
                    .padding(s * 0.1)
                Text("O")
                    .font(.custom("HelveticaNeue-Bold", size: s * 0.42))
                    .foregroundStyle(LinearGradient(colors: [tier.deep, tier.ink], startPoint: .top, endPoint: .bottom))
                    .shadow(color: .white.opacity(0.6), radius: 0, x: 0, y: s * 0.015)
                Circle()
                    .strokeBorder(.white.opacity(0.75), lineWidth: max(0.8, s * 0.025))
            }
        }
        .padding(3)
    }
}

/// A silver travel ticket, notched at the sides, a plane pressed into it.
private struct SilverTicket: View {
    let tier: PlanTier

    var body: some View {
        GeometryReader { proxy in
            let s = proxy.size
            ZStack {
                Ticket()
                    .fill(LinearGradient(colors: [tier.light, tier.mid, tier.light, tier.deep.opacity(0.8)], startPoint: .topLeading, endPoint: .bottomTrailing))
                Path { p in
                    p.move(to: CGPoint(x: s.width * 0.36, y: s.height * 0.30))
                    p.addLine(to: CGPoint(x: s.width * 0.36, y: s.height * 0.70))
                }
                .stroke(tier.deep.opacity(0.7), style: StrokeStyle(lineWidth: max(0.8, s.width * 0.02), dash: [s.width * 0.04, s.width * 0.035]))
                Image(systemName: "airplane")
                    .font(.system(size: s.width * 0.24, weight: .bold))
                    .foregroundStyle(tier.ink.opacity(0.75))
                    .offset(x: s.width * 0.14)
                Ticket()
                    .stroke(.white.opacity(0.85), lineWidth: max(0.8, s.width * 0.022))
            }
        }
        .padding(.vertical, 8)
    }
}

private struct Ticket: Shape {
    nonisolated func path(in r: CGRect) -> Path {
        let notch = r.height * 0.16
        var cuts = Path()
        cuts.addEllipse(in: CGRect(x: r.minX - notch, y: r.midY - notch, width: notch * 2, height: notch * 2))
        cuts.addEllipse(in: CGRect(x: r.maxX - notch, y: r.midY - notch, width: notch * 2, height: notch * 2))
        return Path(roundedRect: r, cornerRadius: r.height * 0.18, style: .continuous).subtracting(cuts)
    }
}

/// A four-pointed star of light.
struct Sparkle: Shape {
    nonisolated func path(in r: CGRect) -> Path {
        let c = CGPoint(x: r.midX, y: r.midY), a = r.width / 2, b = r.width * 0.09
        var p = Path()
        p.move(to: CGPoint(x: c.x, y: c.y - a))
        p.addQuadCurve(to: CGPoint(x: c.x + a, y: c.y), control: CGPoint(x: c.x + b, y: c.y - b))
        p.addQuadCurve(to: CGPoint(x: c.x, y: c.y + a), control: CGPoint(x: c.x + b, y: c.y + b))
        p.addQuadCurve(to: CGPoint(x: c.x - a, y: c.y), control: CGPoint(x: c.x - b, y: c.y + b))
        p.addQuadCurve(to: CGPoint(x: c.x, y: c.y - a), control: CGPoint(x: c.x - b, y: c.y - b))
        return p
    }
}

// MARK: - Welcome

/// Straight after a purchase: the tier's emblem, large, in a burst of its
/// own light, and one clear way to start.
struct PremiumWelcome: View {
    let tier: PlanTier
    var start: () -> Void

    @State private var shown = false
    @State private var turn = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ZStack {
            Color(red: 0.07, green: 0.07, blue: 0.09).ignoresSafeArea()
            RadialGradient(colors: [tier.mid.opacity(0.35), .clear], center: .center, startRadius: 0, endRadius: 320)
                .ignoresSafeArea()

            VStack(spacing: 26) {
                Spacer()
                ZStack {
                    // Rays of the tier's light, turning slowly.
                    ForEach(0..<12, id: \.self) { i in
                        Capsule()
                            .fill(LinearGradient(colors: [tier.light.opacity(0.55), .clear], startPoint: .bottom, endPoint: .top))
                            .frame(width: 4, height: 80)
                            .offset(y: -110)
                            .rotationEffect(.degrees(Double(i) * 30))
                    }
                    .rotationEffect(.degrees(turn ? 30 : 0))
                    .opacity(shown ? 1 : 0)
                    .scaleEffect(shown ? 1 : 0.6)

                    TierEmblem(tier: tier, lit: shown, size: 120)
                        .scaleEffect(shown ? 1 : 0.3)
                        .rotationEffect(.degrees(shown ? 0 : -25))
                }
                .frame(height: 280)

                VStack(spacing: 10) {
                    Text(tier == .silver ? "Your pass is ready." : "Welcome to Premium.")
                        .font(.orisDisplay(.largeTitle, weight: .light))
                        .foregroundStyle(.white)
                    Text(tier == .silver
                         ? "Three hours of live interpreting, every accent, 50+ languages. Have a wonderful trip."
                         : "Ten hours of live interpreting every month, every accent, 50+ languages. The world just got easier to talk to.")
                        .font(.orisLabel(.body, weight: .regular))
                        .foregroundStyle(.white.opacity(0.7))
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 30)
                }
                .opacity(shown ? 1 : 0)
                .offset(y: shown ? 0 : 16)

                Spacer()

                Button(action: start) {
                    Text("Start a conversation")
                        .font(.orisLabel(.body, weight: .bold))
                        .foregroundStyle(tier.ink)
                        .frame(maxWidth: .infinity)
                        .frame(height: 54)
                        .background(LinearGradient(colors: [tier.light, tier.mid], startPoint: .topLeading, endPoint: .bottomTrailing), in: .capsule)
                        .overlay(Capsule().strokeBorder(.white.opacity(0.6), lineWidth: 0.75))
                }
                .buttonStyle(PressScaleStyle())
                .padding(.horizontal, OrisTheme.gutter)
                .padding(.bottom, 12)
                .opacity(shown ? 1 : 0)
            }
        }
        .sensoryFeedback(.success, trigger: shown)
        .onAppear {
            withAnimation(.spring(duration: 0.9, bounce: 0.4).delay(0.15)) { shown = true }
            guard !reduceMotion else { return }
            withAnimation(.linear(duration: 14).repeatForever(autoreverses: false)) { turn = true }
        }
    }
}

// MARK: - Value

/// What the money buys, told in the thin face: the conversations count up
/// to their number, then the price per hour and a reassurance land.
struct PlanValue: View {
    let tier: PlanTier
    let perHour: String

    @State private var count = 0
    @State private var settled = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text("\(count)")
                    .font(.orisDisplay(.title, weight: .thin))
                    .monospacedDigit()
                    .contentTransition(.numericText(value: Double(count)))
                Text("conversations a month")
                    .font(.orisDisplay(.body, weight: .light))
            }
            .foregroundStyle(OrisTheme.ink)
            HStack(spacing: 6) {
                Image(systemName: "checkmark.circle")
                    .font(.system(size: 12, weight: .light))
                    .foregroundStyle(tier.deep)
                Text("\(perHour) an hour · \(tier.reassurance)")
                    .font(.orisDisplay(.subheadline, weight: .light))
                    .foregroundStyle(OrisTheme.graphite)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .opacity(settled ? 1 : 0)
            .blur(radius: settled ? 0 : 6)
            .offset(y: settled ? 0 : 6)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(tier.conversations) conversations a month, \(perHour) an hour. \(tier.reassurance)")
        .task(id: tier) { await play() }
    }

    private func play() async {
        guard !reduceMotion else {
            count = tier.conversations
            settled = true
            return
        }
        count = 0
        settled = false
        try? await Task.sleep(for: .milliseconds(120))
        let steps = 14
        for i in 1...steps {
            let eased = 1 - pow(1 - Double(i) / Double(steps), 2.4)
            withAnimation(.smooth(duration: 0.08)) { count = Int((Double(tier.conversations) * eased).rounded()) }
            try? await Task.sleep(for: .milliseconds(38))
        }
        withAnimation(.spring(duration: 0.5, bounce: 0.2)) { settled = true }
    }
}
