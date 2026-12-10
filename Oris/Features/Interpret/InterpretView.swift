import SwiftUI

/// Home. Pick two languages, tap the mic, talk.
struct InterpretView: View {
    @Environment(InterpretViewModel.self) private var model
    @Environment(AppRouter.self) private var router
    @State private var picking: PairSide?
    /// The pair card has scrolled away, so a compact pair rides at the top.
    @State private var collapsed = false

    private let bottomAnchor = "conversation-end"
    private let topAnchor = "home-top"

    /// Mid-conversation the card and header fold into the pill at the top,
    /// leaving the transcript and the mic.
    private var focused: Bool { model.transcriptOpen && !model.turns.isEmpty }

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(spacing: 14) {
                    if !focused {
                        header
                            .transition(.move(edge: .top).combined(with: .opacity))
                        LanguagePairCard(picking: $picking)
                            .transition(.scale(scale: 0.4, anchor: .top).combined(with: .opacity))
                    }

                    if !model.transcriptOpen {
                        ModePicker()
                            .transition(.scale(scale: 0.9).combined(with: .opacity))
                    }

                    ConversationStage()

                    if !model.transcriptOpen {
                        PhraseStickerRow()
                            .transition(.move(edge: .bottom).combined(with: .opacity))
                    }

                    Color.clear
                        .frame(height: 1)
                        .id(bottomAnchor)
                }
                .padding(.horizontal, OrisTheme.gutter)
                .padding(.top, focused ? 56 : 8)
                .id(topAnchor)
                .animation(.spring(duration: 0.55, bounce: 0.22), value: focused)
            }
            .scrollIndicators(.hidden)
            .scrollEdgeEffectStyle(.soft, for: .top)
            .onScrollGeometryChange(for: Bool.self) { geometry in
                geometry.contentOffset.y + geometry.contentInsets.top > 250
            } action: { _, isPast in
                withAnimation(.spring(duration: 0.45, bounce: 0.28)) { collapsed = isPast }
            }
            .overlay(alignment: .top) {
                if collapsed || focused {
                    CompactPair {
                        withAnimation(.smooth(duration: 0.45)) { proxy.scrollTo(topAnchor, anchor: .top) }
                    }
                    .padding(.top, 2)
                    .transition(.scale(scale: 0.6, anchor: .top).combined(with: .opacity).combined(with: .offset(y: -8)))
                }
            }
            .overlay(alignment: .topLeading) {
                // Where the minutes chip sits, a live dial while the cloud is metering.
                if focused, model.engineKind == .cloud {
                    LiveMeter()
                        .padding(.leading, 12)
                        .transition(.scale(scale: 0.5).combined(with: .opacity))
                }
            }
            .onChange(of: model.transcriptOpen) { _, listening in
                guard !listening else { return }
                // Stopped: the transcript folds up, so bring the controls back.
                withAnimation(.smooth(duration: 0.5)) { proxy.scrollTo(topAnchor, anchor: .top) }
            }
            .onChange(of: model.turns.last) {
                guard model.isListening || model.turns.count > 1 else { return }
                withAnimation(.smooth(duration: 0.3)) {
                    proxy.scrollTo(bottomAnchor, anchor: .bottom)
                }
            }
        }
        .background { OrisBackdrop() }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            MicDock()
                .padding(.top, 26)
                .padding(.bottom, 10)
                .background {
                    // Content scrolling under the dock fades into the page.
                    LinearGradient(
                        stops: [
                            .init(color: OrisTheme.page.opacity(0), location: 0),
                            .init(color: OrisTheme.page.opacity(0.92), location: 0.45),
                            .init(color: OrisTheme.page, location: 1),
                        ],
                        startPoint: .top, endPoint: .bottom
                    )
                    .ignoresSafeArea()
                    .allowsHitTesting(false)
                }
        }
        .sheet(item: $picking) { side in
            LanguagePickerSheet(side: side)
        }
        .interpretPrompts()
        .sensoryFeedback(.impact(weight: .medium), trigger: model.isListening)
        .sensoryFeedback(.selection, trigger: model.swapCount)
    }

    /// No wordmark here: the minutes on one side, you on the other.
    private var header: some View {
        TopBar()
    }
}

/// The two controls every main screen shares: free minutes on the left
/// (opens Premium), you on the right (opens Profile).
struct TopBar: View {
    @State private var showProfile = false
    @State private var showUsage = false

    var body: some View {
        HStack {
            MeterChip {
                showUsage = true
            }
            Spacer(minLength: 8)
            ModelChip()
            Spacer(minLength: 8)
            Button {
                showProfile = true
            } label: {
                Image(systemName: "person.fill")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(OrisTheme.ink)
                    .frame(width: 44, height: 44)
                    .glassEffect(.regular.interactive(), in: .circle)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Profile")
        }
        .padding(.top, 4)
        .fullScreenCover(isPresented: $showProfile) {
            ProfileView()
        }
        .sheet(isPresented: $showUsage) {
            UsageSheet()
        }
    }
}

// MARK: - Compact pair

/// The language pair folded into a pill at the top once the card scrolls
/// away, as iOS 27 apps fold their headers. The voice speaking now gets a
/// violet dot. Tap to go back up.
struct CompactPair: View {
    @Environment(InterpretViewModel.self) private var model
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 9) {
                side(model.pair.source, speaking: model.activeSpeaker == .you)
                Image(systemName: "arrow.left.arrow.right")
                    .font(.system(size: 10, weight: .bold))
                    .foregroundStyle(.secondary)
                side(model.pair.target, speaking: model.activeSpeaker == .them)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .glassEffect(.regular.interactive(), in: .capsule)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(model.pair.source.name) to \(model.pair.target.name). Back to top")
    }

    private func side(_ language: Language, speaking: Bool) -> some View {
        HStack(spacing: 5) {
            if speaking {
                Circle()
                    .fill(OrisTheme.violet)
                    .frame(width: 6, height: 6)
                    .shadow(color: OrisTheme.violet, radius: 3)
                    .transition(.scale.combined(with: .opacity))
            }
            Sticker(language.flag, size: 14, tilt: 0)
            Text(language.name)
                .font(.orisLabel(.subheadline, weight: .bold))
                .foregroundStyle(OrisTheme.ink)
        }
        .animation(.spring(duration: 0.35), value: speaking)
    }
}

// MARK: - Meter

/// The cloud minutes left, always in view. In a build with no server it
/// says what you have instead: free, on-device interpreting.
struct MeterChip: View {
    @Environment(InterpretViewModel.self) private var model
    @Environment(Account.self) private var account
    var action: () -> Void

    private var headline: String {
        account.isConnected ? "\(model.usage.standardMinutesLeft) min" : "Free"
    }

    private var caption: String {
        guard account.isConnected else { return "on device" }
        return model.usage.planName.lowercased()
    }

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                ZStack {
                    Circle()
                        .stroke(OrisTheme.ink.opacity(0.12), lineWidth: 3.5)
                    Circle()
                        .trim(from: 0, to: model.usage.standardFraction)
                        .stroke(Speaker.you.gradient, style: StrokeStyle(lineWidth: 3.5, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                        .animation(.smooth, value: model.usage.standardFraction)
                }
                .frame(width: 22, height: 22)

                VStack(alignment: .leading, spacing: -1) {
                    Text(headline)
                        .font(.orisLabel(.subheadline, weight: .bold))
                        .monospacedDigit()
                        .contentTransition(.numericText())
                    Text(caption)
                        .font(.orisLabel(.caption2, weight: .medium))
                        .foregroundStyle(.secondary)
                }
                .foregroundStyle(OrisTheme.ink)
            }
            .padding(.leading, 10)
            .padding(.trailing, 14)
            .padding(.vertical, 8)
            .glassEffect(.regular.interactive(), in: .capsule)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(account.isConnected ? "\(model.usage.standardMinutesLeft) minutes left" : "Free on-device interpreting")
    }
}

// MARK: - Language pair

struct LanguagePairCard: View {
    @Environment(InterpretViewModel.self) private var model
    @Binding var picking: PairSide?

    var body: some View {
        // Keyed by language, so a swap slides each one across to the other side.
        HStack(spacing: 0) {
            ForEach([model.pair.source, model.pair.target]) { language in
                let side: PairSide = language == model.pair.source ? .source : .target
                Button {
                    picking = side
                } label: {
                    LanguageFace(language: language, side: side)
                }
                .buttonStyle(PressScaleStyle())
                .disabled(model.isListening)
            }
        }
        .padding(.vertical, 20)
        .padding(.horizontal, 8)
        .background {
            RoundedRectangle(cornerRadius: OrisTheme.cardRadius, style: .continuous)
                .fill(OrisTheme.tile)
                .shadow(color: .black.opacity(0.10), radius: 18, y: 8)
        }
        .overlay {
            RoundedRectangle(cornerRadius: OrisTheme.cardRadius, style: .continuous)
                .strokeBorder(OrisTheme.hairline, lineWidth: 0.75)
        }
        .overlay {
            // The seam between the two languages, broken by the dial.
            VStack(spacing: 0) {
                Rectangle().fill(OrisTheme.hairline).frame(width: 0.75)
                SwapDial()
                    .padding(.vertical, 8)
                Rectangle().fill(OrisTheme.hairline).frame(width: 0.75)
            }
            .padding(.vertical, 18)
        }
    }
}

/// One side of the pair: who speaks it, the flag struck as a coin, and
/// the language in English and in its own script.
private struct LanguageFace: View {
    let language: Language
    let side: PairSide

    var body: some View {
        VStack(spacing: 10) {
            Text(side == .source ? "YOU SPEAK" : "THEY SPEAK")
                .font(.oris(10, weight: .bold, relativeTo: .caption2))
                .tracking(1.8)
                .foregroundStyle(.secondary)

            if language.isAuto {
                AutoOrb(size: 62)
                    .frame(height: 65)
            } else {
                Sticker(language.flag, size: 50, tilt: 0, floats: true)
            }

            VStack(spacing: 2) {
                HStack(spacing: 4) {
                    Text(language.name)
                        .font(.oris(21, weight: .bold, relativeTo: .title3))
                        .foregroundStyle(OrisTheme.ink)
                        .lineLimit(1)
                        .minimumScaleFactor(0.75)
                    Image(systemName: "chevron.down")
                        .font(.system(size: 10, weight: .heavy))
                        .foregroundStyle(.tertiary)
                }
                Text(verbatim: language.nativeName)
                    .font(.orisDisplay(.subheadline, weight: .light))
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity)
        .contentShape(.rect)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(side == .source ? "You speak" : "They speak") \(language.name)")
        .accessibilityHint("Changes the language")
    }
}

/// A flag struck into a coin: cropped to a circle, set in a steel rim.
struct FlagCoin: View {
    let flag: String
    var size: CGFloat = 60

    var body: some View {
        Image(uiImage: RenderCache.image("coin-\(flag)-\(size)", size: CGSize(width: size, height: size)) {
            Text(verbatim: flag)
                .font(.system(size: size * 1.55))
                .fixedSize()
                .frame(width: size, height: size)
                .clipShape(.circle)
        })
        .resizable()
        .frame(width: size, height: size)
        .overlay {
            Circle().fill(
                LinearGradient(colors: [.white.opacity(0.35), .clear, .black.opacity(0.12)], startPoint: .top, endPoint: .bottom)
            )
        }
        .overlay {
            Circle().strokeBorder(MicPlate.rimMetal, lineWidth: size * 0.055)
        }
        .overlay {
            Circle().strokeBorder(.black.opacity(0.25), lineWidth: 0.5)
        }
        .shadow(color: .black.opacity(0.22), radius: 6, y: 3)
    }
}

/// The swap control: two chrome arrows, no button around them. Polished
/// steel catching light from above, pressed slightly into the card, with
/// a violet sheen on the edge. They turn half a revolution with each swap.
private struct SwapDial: View {
    @Environment(InterpretViewModel.self) private var model

    var body: some View {
        Button {
            model.swap()
        } label: {
            VStack(spacing: 2) {
                ChromeArrow(symbol: "arrow.left")
                ChromeArrow(symbol: "arrow.right")
            }
            .frame(width: 48, height: 52)
            .rotationEffect(.degrees(Double(model.swapCount) * 180))
            .contentShape(.rect)
        }
        .buttonStyle(PressScaleStyle())
        .opacity(model.isListening ? 0.4 : 1)
        .disabled(model.isListening)
        .accessibilityLabel("Swap languages")
    }
}

/// One arrow in polished chrome: a bright cap, a dark horizon line across
/// the middle, bright again below, set into the card with a lip of light.
private struct ChromeArrow: View {
    let symbol: String

    private var glyph: some View {
        Image(systemName: symbol).font(.system(size: 22, weight: .black))
    }

    var body: some View {
        ZStack {
            glyph.foregroundStyle(.black.opacity(0.30)).blur(radius: 2).offset(y: 2)
            glyph.foregroundStyle(.white).offset(y: 0.9)
            LinearGradient(
                stops: [
                    .init(color: Color(white: 0.92), location: 0.0),
                    .init(color: Color(white: 0.62), location: 0.44),
                    .init(color: Color(white: 0.16), location: 0.50),
                    .init(color: Color(white: 0.34), location: 0.66),
                    .init(color: Color(white: 0.66), location: 1.0),
                ],
                startPoint: .top, endPoint: .bottom
            )
            .mask(glyph)
            // Violet sky reflected in the lower half of the chrome.
            LinearGradient(colors: [.clear, OrisTheme.violet.opacity(0.45)], startPoint: .center, endPoint: .bottom)
                .mask(glyph)
                .blendMode(.plusLighter)
            // A hard specular glint along the top edge.
            LinearGradient(colors: [.white, .white.opacity(0)], startPoint: .top, endPoint: UnitPoint(x: 0.5, y: 0.3))
                .mask(glyph)
                .opacity(0.8)
        }
    }
}

/// Buttons in Oris give a little under the finger.
struct PressScaleStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.94 : 1)
            .animation(.spring(duration: 0.25, bounce: 0.5), value: configuration.isPressed)
    }
}

// MARK: - Mode

/// Conversation or Just listen. Same build as AeroSIM's Popular / A–Z:
/// the chosen side sits in a glass capsule, the other is plain text.
struct ModePicker: View {
    @Environment(InterpretViewModel.self) private var model
    @Namespace private var glass
    @State private var showSongs = false

    var body: some View {
        VStack(spacing: 10) {
            GlassEffectContainer(spacing: 4) {
                HStack(spacing: 2) {
                    segment(.conversation, emoji: "🗣️", title: "Conversation")
                    segment(.listen, emoji: "👂", title: "Just listen")
                    songs
                }
            }
            .frame(maxWidth: .infinity)
            Rectangle()
                .fill(OrisTheme.hairline)
                .frame(height: 0.5)
        }
        .sensoryFeedback(.selection, trigger: model.mode)
        .sensoryFeedback(.selection, trigger: showSongs)
        .fullScreenCover(isPresented: $showSongs) { SongsView() }
    }

    /// Songs is its own place, not a way of interpreting: it opens over the app.
    private var songs: some View {
        Button {
            model.stop()
            showSongs = true
        } label: {
            HStack(spacing: 6) {
                Sticker("🎧", size: 15, tilt: 0)
                Text("Songs")
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(Color.secondary)
                    .lineLimit(1)
            }
            .padding(.leading, 8)
            .padding(.trailing, 11)
            .padding(.vertical, 7)
            .contentShape(.capsule)
        }
        .buttonStyle(.plain)
    }

    private func segment(_ mode: InterpretMode, emoji: String, title: String) -> some View {
        let isOn = model.mode == mode
        return Button {
            withAnimation(.easeInOut(duration: 0.25)) {
                model.mode = mode
            }
        } label: {
            HStack(spacing: 6) {
                Sticker(emoji, size: 15, tilt: 0, bounce: isOn ? 1 : 0)
                Text(title)
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(isOn ? Color.primary : Color.secondary)
                    .lineLimit(1)
            }
            .padding(.leading, 8)
            .padding(.trailing, 11)
            .padding(.vertical, 7)
            .contentShape(.capsule)
        }
        .buttonStyle(.plain)
        .glassEffect(isOn ? .regular.interactive() : .identity, in: .capsule)
        .glassEffectID(mode, in: glass)
        .accessibilityAddTraits(isOn ? .isSelected : [])
    }
}

// MARK: - Phrases

struct PhraseStickerRow: View {
    @Environment(InterpretViewModel.self) private var model
    @State private var tapped: [String: Int] = [:]

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Quick phrases · no mic, no minutes")
                .font(.orisLabel(.footnote, weight: .bold))
                .foregroundStyle(.secondary)
                .padding(.leading, 4)

            ScrollView(.horizontal) {
                HStack(spacing: 10) {
                    ForEach(Phrasebook.quick) { phrase in
                        Button {
                            tapped[phrase.id, default: 0] += 1
                            model.say(phrase)
                        } label: {
                            HStack(spacing: 6) {
                                Sticker(phrase.emoji, size: 20, tilt: 0, bounce: tapped[phrase.id, default: 0])
                                Text(phrase.title)
                                    .font(.orisLabel(.subheadline, weight: .bold))
                                    .foregroundStyle(OrisTheme.ink)
                                    .lineLimit(1)
                            }
                            .padding(.leading, 8)
                            .padding(.trailing, 14)
                            .padding(.vertical, 7)
                            .orisTile(radius: 20)
                        }
                        .buttonStyle(PressScaleStyle())
                    }
                }
                .padding(.horizontal, OrisTheme.gutter)
                .padding(.vertical, 6)
            }
            .scrollIndicators(.hidden)
            .padding(.horizontal, -OrisTheme.gutter)
            .sensoryFeedback(.impact(weight: .light), trigger: tapped)
        }
    }
}
