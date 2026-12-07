import SwiftUI

// The story half of the Plans page: the people, the conversation running
// behind the glass, the places Oris changes things, and the research.

// MARK: - Cast

/// The people in Oris's stories. Heads are Fluent Emoji 3D by Microsoft
/// (MIT, see THIRD_PARTY_NOTICES.md), masked into rounds like stickers.
struct OrisPerson: Hashable {
    let name: String
    let image: String
    let tint: Color

    static let lucia = OrisPerson(name: "Lucía", image: "head-lucia", tint: Color(red: 1.00, green: 0.80, blue: 0.64))
    static let sam = OrisPerson(name: "Sam", image: "head-sam", tint: Color(red: 0.70, green: 0.83, blue: 1.00))
    static let yuki = OrisPerson(name: "Yuki", image: "head-yuki", tint: Color(red: 1.00, green: 0.78, blue: 0.86))
    static let kai = OrisPerson(name: "Wei", image: "head-kai", tint: Color(red: 0.72, green: 0.92, blue: 0.80))
    static let elise = OrisPerson(name: "Elise", image: "head-elise", tint: Color(red: 0.99, green: 0.90, blue: 0.62))
    static let tunde = OrisPerson(name: "Tiago", image: "head-tunde", tint: Color(red: 0.80, green: 0.75, blue: 1.00))
    static let priya = OrisPerson(name: "Priya", image: "head-priya", tint: Color(red: 1.00, green: 0.72, blue: 0.62))
    static let omar = OrisPerson(name: "Omar", image: "head-omar", tint: Color(red: 0.70, green: 0.90, blue: 0.95))
}

/// A head in a soft coloured round, cropped at the chin like a sticker.
struct HeadAvatar: View {
    let person: OrisPerson
    var size: CGFloat = 44

    var body: some View {
        ZStack {
            Circle().fill(LinearGradient(
                colors: [person.tint, person.tint.opacity(0.6)],
                startPoint: .topLeading, endPoint: .bottomTrailing
            ))
            Image(person.image)
                .resizable()
                .interpolation(.high)
                .scaledToFit()
                .scaleEffect(1.08)
                .offset(y: size * 0.1)
        }
        .frame(width: size, height: size)
        .clipShape(.circle)
        .overlay(Circle().strokeBorder(.white.opacity(0.7), lineWidth: max(1, size * 0.035)))
        .shadow(color: .black.opacity(0.16), radius: size * 0.14, y: size * 0.07)
        .accessibilityHidden(true)
    }
}

// MARK: - The conversation behind the glass

private struct StoryLine {
    let person: OrisPerson
    let leading: Bool
    let said: String
    let heard: String
    var rtl = false
}

private struct StoryScene {
    let place: String
    let pair: String
    let glow: Color
    let lines: [StoryLine]
}

/// Strangers in four cities, each speaking their own language, each
/// understood. Lines arrive one at a time and the translation lands under
/// them a beat later. Older lines drift back and go out of focus.
struct StoryBackdrop: View {
    /// 0 at the top of the page, 1 once the plans scroll over it.
    var focus: CGFloat

    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var scene = 0
    @State private var shown: [Shown] = []

    private struct Shown: Identifiable {
        let id = UUID()
        let line: StoryLine
        var translated = false
    }

    private static let scenes: [StoryScene] = [
        StoryScene(place: "Madrid", pair: "Español ↔︎ English", glow: Color(red: 1.0, green: 0.55, blue: 0.35), lines: [
            StoryLine(person: .lucia, leading: true, said: "Espera… ¿me estás entendiendo de verdad?", heard: "Wait… are you actually understanding me?"),
            StoryLine(person: .sam, leading: false, said: "Every word. Oris translates you as you talk.", heard: "Cada palabra. Oris te traduce mientras hablas."),
            StoryLine(person: .lucia, leading: true, said: "¡Y ni hay que esperar! Pensaba que sería lento.", heard: "And there’s no waiting! I thought it’d be slow."),
            StoryLine(person: .sam, leading: false, said: "So where do the locals actually eat?", heard: "¿Y dónde comen de verdad los de aquí?"),
            StoryLine(person: .lucia, leading: true, said: "Ven conmigo. Las tapas corren de mi cuenta.", heard: "Come with me. The tapas are on me."),
        ]),
        StoryScene(place: "Tokyo", pair: "日本語 ↔︎ English", glow: Color(red: 1.0, green: 0.45, blue: 0.62), lines: [
            StoryLine(person: .elise, leading: false, said: "Is this place okay for a first-timer?", heard: "ここ、初めてでも大丈夫ですか？"),
            StoryLine(person: .yuki, leading: true, said: "もちろん！味噌ラーメンがおすすめです。", heard: "Of course! Get the miso ramen."),
            StoryLine(person: .elise, leading: false, said: "I can’t believe we’re just… talking.", heard: "こうして普通に話せるなんて！"),
            StoryLine(person: .yuki, leading: true, said: "翻訳がすごく自然ですね。", heard: "The translation sounds so natural."),
        ]),
        StoryScene(place: "São Paulo", pair: "Português ↔︎ हिन्दी", glow: Color(red: 0.35, green: 0.80, blue: 0.55), lines: [
            StoryLine(person: .tunde, leading: true, said: "Bem-vinda! Primeira vez no Brasil?", heard: "स्वागत है! ब्राज़ील में पहली बार?"),
            StoryLine(person: .priya, leading: false, said: "हाँ! और मुझे पुर्तगाली बिल्कुल नहीं आती।", heard: "Sim! E não falo nada de português."),
            StoryLine(person: .tunde, leading: true, said: "Nem precisa. A gente se entende assim.", heard: "ज़रूरत नहीं। हम ऐसे ही समझ रहे हैं।"),
            StoryLine(person: .priya, leading: false, said: "यह तो जादू जैसा है।", heard: "Isso parece mágica."),
        ]),
        StoryScene(place: "Dubai", pair: "العربية ↔︎ English", glow: Color(red: 0.95, green: 0.72, blue: 0.30), lines: [
            StoryLine(person: .omar, leading: true, said: "أهلاً وسهلاً! تفضل، القهوة على حسابي.", heard: "Welcome! Please, the coffee’s on me.", rtl: true),
            StoryLine(person: .sam, leading: false, said: "That’s kind. How long have you had the shop?", heard: "لطف منك. منذ متى عندك المحل؟"),
            StoryLine(person: .omar, leading: true, said: "ثلاثين سنة، وأول مرة أفهم زبون بهالسهولة!", heard: "Thirty years, and never understood a customer this easily!", rtl: true),
        ]),
    ]

    private var current: StoryScene { Self.scenes[scene % Self.scenes.count] }
    private var dark: Bool { scheme == .dark }

    var body: some View {
        ZStack(alignment: .top) {
            Linen(dark: dark)
                .ignoresSafeArea()

            // Light from the city the conversation is in.
            RadialGradient(
                colors: [current.glow.opacity(dark ? 0.30 : 0.22), .clear],
                center: UnitPoint(x: 0.15, y: 0.18), startRadius: 0, endRadius: 340
            )
            .animation(.smooth(duration: 1.2), value: scene)
            .ignoresSafeArea()
            RadialGradient(
                colors: [OrisTheme.violet.opacity(dark ? 0.38 : 0.20), .clear],
                center: UnitPoint(x: 0.9, y: 0.32), startRadius: 0, endRadius: 360
            )
            .ignoresSafeArea()

            VStack(spacing: 18) {
                placeChip
                transcript
            }
            .padding(.top, 60)
            .padding(.horizontal, 18)
            .blur(radius: 0.3 + focus * 12)
            .opacity(1 - focus * 0.45)
            .scaleEffect(1 - focus * 0.04, anchor: .top)

            // The page settles out of the story so the headline reads.
            LinearGradient(
                stops: [
                    .init(color: Self.ground(dark).opacity(0), location: 0.47),
                    .init(color: Self.ground(dark).opacity(0.92), location: 0.60),
                    .init(color: Self.ground(dark).opacity(0.55), location: 1),
                ],
                startPoint: .top, endPoint: .bottom
            )
            .ignoresSafeArea()
        }
        .task { await play() }
        .accessibilityHidden(true)
    }

    static func ground(_ dark: Bool) -> Color {
        dark ? Color(red: 0.17, green: 0.175, blue: 0.19) : Color(red: 0.90, green: 0.905, blue: 0.915)
    }

    private var placeChip: some View {
        HStack(spacing: 8) {
            Circle().fill(.red).frame(width: 6, height: 6)
                .shadow(color: .red, radius: 3)
            Text(current.place.uppercased())
                .font(.oris(11, weight: .bold, relativeTo: .caption2))
                .tracking(1.4)
            Text(current.pair)
                .font(.orisLabel(.caption, weight: .regular))
                .foregroundStyle(.secondary)
        }
        .foregroundStyle(OrisTheme.ink)
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .glassEffect(.regular, in: .capsule)
        .contentTransition(.opacity)
        .id(scene)
        .transition(.blurReplace)
    }

    private var transcript: some View {
        VStack(spacing: 12) {
            ForEach(Array(shown.enumerated()), id: \.element.id) { index, item in
                let age = CGFloat(shown.count - 1 - index)
                message(item)
                    .blur(radius: age * 1.3)
                    .opacity(1 - age * 0.2)
                    .scaleEffect(1 - age * 0.03, anchor: item.line.leading ? .leading : .trailing)
                    .transition(.asymmetric(
                        insertion: .scale(scale: 0.6, anchor: item.line.leading ? .bottomLeading : .bottomTrailing)
                            .combined(with: .opacity)
                            .combined(with: .offset(y: 20)),
                        removal: .opacity.combined(with: .offset(y: -30))
                    ))
            }
        }
        .frame(height: 290, alignment: .bottom)
        .mask(LinearGradient(stops: [.init(color: .clear, location: 0), .init(color: .black, location: 0.22)], startPoint: .top, endPoint: .bottom))
    }

    private func message(_ item: Shown) -> some View {
        let line = item.line
        return HStack(alignment: .bottom, spacing: 8) {
            if line.leading { HeadAvatar(person: line.person, size: 40) } else { Spacer(minLength: 34) }

            VStack(alignment: line.leading ? .leading : .trailing, spacing: 7) {
                Text(verbatim: line.said)
                    .font(.orisDisplay(.body, weight: .regular))
                    .foregroundStyle(OrisTheme.ink)
                    .multilineTextAlignment(line.rtl ? .trailing : .leading)
                    .fixedSize(horizontal: false, vertical: true)

                Group {
                    if item.translated {
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Image(systemName: "waveform")
                                .font(.system(size: 10, weight: .bold))
                                .foregroundStyle(OrisTheme.violet)
                            Text(verbatim: line.heard)
                                .font(.orisLabel(.footnote, weight: .regular))
                                .foregroundStyle(OrisTheme.graphite)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .transition(.blurReplace)
                    } else {
                        ListeningDots(color: OrisTheme.violet)
                            .frame(width: 26, height: 12)
                            .transition(.opacity)
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 11)
            .background {
                RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .fill(line.leading
                          ? AnyShapeStyle(OrisTheme.tile.opacity(dark ? 0.85 : 0.9))
                          : AnyShapeStyle(OrisTheme.violet.opacity(dark ? 0.30 : 0.16)))
                    .overlay {
                        RoundedRectangle(cornerRadius: 20, style: .continuous)
                            .strokeBorder(OrisTheme.hairline)
                    }
                    .shadow(color: .black.opacity(dark ? 0.25 : 0.06), radius: 10, y: 4)
            }

            if line.leading { Spacer(minLength: 34) } else { HeadAvatar(person: line.person, size: 40) }
        }
        .environment(\.layoutDirection, .leftToRight)
    }

    private func play() async {
        if reduceMotion {
            shown = current.lines.suffix(3).map { Shown(line: $0, translated: true) }
            return
        }
        try? await Task.sleep(for: .seconds(0.15))
        while !Task.isCancelled {
            for line in current.lines {
                let item = Shown(line: line)
                withAnimation(.spring(duration: 0.55, bounce: 0.3)) {
                    shown.append(item)
                    if shown.count > 3 { shown.removeFirst() }
                }
                try? await Task.sleep(for: .seconds(1.0))
                withAnimation(.smooth(duration: 0.45)) {
                    if let i = shown.firstIndex(where: { $0.id == item.id }) { shown[i].translated = true }
                }
                try? await Task.sleep(for: .seconds(2.4))
                if Task.isCancelled { return }
            }
            try? await Task.sleep(for: .seconds(1.4))
            withAnimation(.smooth(duration: 0.6)) { shown.removeAll() }
            try? await Task.sleep(for: .seconds(0.5))
            withAnimation(.smooth(duration: 0.6)) { scene += 1 }
        }
    }
}

// MARK: - Where it changes things

private struct UseCase: Identifiable {
    let id: String
    let title: String
    let story: String
    let people: [OrisPerson]
    let pair: String
    let said: String
    let heard: String
    var rtl = false
}

/// Five lives Oris fits into, as cards you swipe through. Each one ends on
/// a real line someone would say, and what the other person hears.
struct UseCaseCarousel: View {
    private static let cases: [UseCase] = [
        UseCase(
            id: "solo", title: "Travelling solo",
            story: "The night train, the pharmacy, the stranger with the good dinner tip. Go further on your own and still be part of every conversation.",
            people: [.sam, .yuki], pair: "English → 日本語",
            said: "When’s the last train back to Kyoto?", heard: "京都行きの終電は何時ですか？"
        ),
        UseCase(
            id: "friends", title: "Meeting people",
            story: "The friend from the hostel kitchen, the in-laws abroad, the table you got seated at. Share stories and jokes, not hand signals.",
            people: [.lucia, .tunde], pair: "Español → Português",
            said: "¡Tienes que venir a cenar con mi familia!", heard: "Você tem que vir jantar com a minha família!"
        ),
        UseCase(
            id: "work", title: "Doing business",
            story: "The supplier call, the site visit, the client dinner. Say exactly what you mean, and keep a transcript of what was agreed.",
            people: [.kai, .priya], pair: "中文 → English",
            said: "我们可以下个月交货。", heard: "We can deliver next month."
        ),
        UseCase(
            id: "hospitality", title: "Behind the counter",
            story: "For hotel desks, cafés, salons and clinics. Welcome every guest in their own language, from check-in to the bill.",
            people: [.omar, .elise], pair: "العربية → English",
            said: "هل يمكنني تسجيل الدخول مبكراً؟", heard: "Could I check in early?", rtl: true
        ),
        UseCase(
            id: "podcast", title: "On the mic",
            story: "Interview a guest in their language and read live subtitles as they speak. The saved transcript is ready for your show notes.",
            people: [.priya, .sam], pair: "हिन्दी → English",
            said: "मेरी कहानी एक छोटे से गाँव से शुरू होती है।", heard: "My story starts in a small village."
        ),
    ]

    var body: some View {
        ScrollView(.horizontal) {
            LazyHStack(spacing: 12) {
                ForEach(Self.cases) { card($0) }
            }
            .scrollTargetLayout()
        }
        .scrollIndicators(.hidden)
        .scrollTargetBehavior(.viewAligned)
        .contentMargins(.horizontal, OrisTheme.gutter, for: .scrollContent)
        .scrollClipDisabled()
    }

    private func card(_ use: UseCase) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: -12) {
                ForEach(Array(use.people.enumerated()), id: \.offset) { i, person in
                    HeadAvatar(person: person, size: 46).zIndex(Double(-i))
                }
                Spacer()
                Text(verbatim: use.pair)
                    .font(.orisLabel(.caption, weight: .semibold))
                    .foregroundStyle(.secondary)
            }

            Text(use.title)
                .font(.orisDisplay(.title2, weight: .light))
                .foregroundStyle(OrisTheme.ink)
                .padding(.top, 4)
            Text(use.story)
                .font(.orisLabel(.subheadline, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .fixedSize(horizontal: false, vertical: true)

            Spacer(minLength: 4)

            VStack(alignment: .leading, spacing: 6) {
                Text(verbatim: use.said)
                    .font(.orisDisplay(.body, weight: .regular))
                    .foregroundStyle(OrisTheme.ink)
                    .frame(maxWidth: .infinity, alignment: use.rtl ? .trailing : .leading)
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Image(systemName: "waveform")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(OrisTheme.violet)
                    Text(verbatim: use.heard)
                        .font(.orisLabel(.footnote, weight: .regular))
                        .foregroundStyle(OrisTheme.graphite)
                }
            }
            .padding(12)
            .background(OrisTheme.ink.opacity(0.05), in: .rect(cornerRadius: 16, style: .continuous))
        }
        .padding(18)
        .frame(width: 292, height: 330, alignment: .topLeading)
        .glassEffect(.regular, in: .rect(cornerRadius: 28, style: .continuous))
        .scrollTransition(axis: .horizontal) { content, phase in
            content
                .scaleEffect(phase.isIdentity ? 1 : 0.94)
                .opacity(phase.isIdentity ? 1 : 0.75)
        }
        .accessibilityElement(children: .combine)
    }
}

// MARK: - Research

private struct Finding: Identifiable {
    var id: String { figure + claim }
    let figure: String
    let claim: String
    let source: String
    let url: String
}

/// Why being understood matters, from the studies, with the sources a tap
/// away. Shows one finding until opened.
struct ResearchCard: View {
    @State private var open = false

    private static let findings: [Finding] = [
        Finding(
            figure: "4 in 5",
            claim: "people on Earth don’t speak English. About 1.5 billion do, out of more than 8 billion.",
            source: "Ethnologue, via Statista",
            url: "https://www.statista.com/statistics/266808/the-most-spoken-languages-worldwide/"
        ),
        Finding(
            figure: "44%",
            claim: "of travellers say language barriers put them off some trips altogether.",
            source: "Zurich Insurance, 2026",
            url: "https://www.zurich.com/insights/travel/lost-in-translation"
        ),
        Finding(
            figure: "49%",
            claim: "of executives say misunderstandings have stood in the way of major international deals.",
            source: "Economist Intelligence Unit, 2012",
            url: "https://cdn77.observatoireplurilinguisme.eu/images/Economique_et_social/Economie_des_langues/competing-across-borders_en_reduit.pdf"
        ),
        Finding(
            figure: "1 in 2",
            claim: "hotel guests linked great service with being greeted in their own language.",
            source: "Apex Hotels guest survey, via BTN Europe",
            url: "https://www.businesstravelnewseurope.com/Accommodation/Apex-Hotels-makes-native-tongue-promise"
        ),
        Finding(
            figure: "49% vs 30%",
            claim: "of hospital mistakes caused physical harm for patients with limited English, against English speakers.",
            source: "Divi et al., Int. J. for Quality in Health Care, 2007",
            url: "https://pubmed.ncbi.nlm.nih.gov/17277013/"
        ),
        Finding(
            figure: "2,200 h",
            claim: "of classroom study for an English speaker to work in Japanese or Mandarin. Spanish takes 600 to 750.",
            source: "US Foreign Service Institute",
            url: "https://webarchive.library.unt.edu/web/20210105072258/https://www.state.gov/foreign-language-training"
        ),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Button {
                withAnimation(.spring(duration: 0.5, bounce: 0.15)) { open.toggle() }
            } label: {
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("WHY IT MATTERS")
                            .font(.oris(11, weight: .bold, relativeTo: .caption2))
                            .tracking(1.6)
                            .foregroundStyle(.secondary)
                        Text("The research behind Oris")
                            .font(.orisDisplay(.title3, weight: .light))
                            .foregroundStyle(OrisTheme.ink)
                    }
                    Spacer()
                    Image(systemName: "chevron.down")
                        .font(.system(size: 13, weight: .bold))
                        .foregroundStyle(OrisTheme.ink)
                        .rotationEffect(.degrees(open ? 180 : 0))
                        .frame(width: 30, height: 30)
                        .glassEffect(.regular.interactive(), in: .circle)
                }
                .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(open ? "Hide the research" : "Show the research")

            ForEach(Array(Self.findings.enumerated()), id: \.element.id) { index, finding in
                if open || index == 0 {
                    row(finding)
                        .transition(.asymmetric(
                            insertion: .opacity.combined(with: .offset(y: -8)).animation(.smooth(duration: 0.4).delay(Double(index) * 0.05)),
                            removal: .opacity.animation(.smooth(duration: 0.2))
                        ))
                }
            }

            if open {
                Text("Figures are from the studies linked. Oris is a conversation aid and doesn’t replace a qualified interpreter for medical or legal decisions.")
                    .font(.orisLabel(.caption2, weight: .regular))
                    .foregroundStyle(.tertiary)
                    .fixedSize(horizontal: false, vertical: true)
                    .transition(.opacity)
            } else {
                Button("Show all six findings") {
                    withAnimation(.spring(duration: 0.5, bounce: 0.15)) { open = true }
                }
                .font(.orisLabel(.footnote, weight: .bold))
                .foregroundStyle(OrisTheme.violet)
                .transition(.opacity)
            }
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .glassEffect(.regular, in: .rect(cornerRadius: 28, style: .continuous))
    }

    private func row(_ finding: Finding) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Divider().opacity(0.6)
            Text(finding.figure)
                .font(.oris(34, weight: .thin, relativeTo: .largeTitle))
                .foregroundStyle(OrisTheme.ink)
                .padding(.top, 6)
            Text(finding.claim)
                .font(.orisLabel(.subheadline, weight: .regular))
                .foregroundStyle(OrisTheme.ink.opacity(0.85))
                .fixedSize(horizontal: false, vertical: true)
            if let url = URL(string: finding.url) {
                Link(destination: url) {
                    HStack(spacing: 4) {
                        Text(finding.source)
                        Image(systemName: "arrow.up.right")
                            .font(.system(size: 9, weight: .bold))
                    }
                    .font(.orisLabel(.caption, weight: .semibold))
                    .foregroundStyle(.secondary)
                }
            }
        }
    }
}
