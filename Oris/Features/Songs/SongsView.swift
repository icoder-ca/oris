import NaturalLanguage
import SwiftUI
@preconcurrency import Translation

/// Songs: Oris works out what is playing, finds the words and shows each
/// line in your language as it is sung.
@Observable
final class SongsModel {
    enum Phase: Equatable {
        case idle
        case hearing
        case loading
        case lyrics
        case missing
        case problem(String)
    }

    private(set) var phase: Phase = .idle
    private(set) var song: SongInfo?
    private(set) var lines: [APISong.Line] = []
    private(set) var synced = false
    private(set) var counted = 0
    /// Set when a language has to be downloaded first; the view asks, since
    /// Apple's download sheet is handed out through a view.
    private(set) var localJob: TranslationSession.Configuration?
    /// Why the words are showing untranslated, if they are.
    private(set) var untranslated: String?
    /// The languages a song can be shown in here; nil until that is known.
    private(set) var offered: [Language]?
    let music = AppleMusicWatcher()
    let ear = SongListener()

    private var loading: Task<Void, Never>?
    private var translating: Task<Void, Never>?

    /// The line being sung at `date`, if the lyrics carry timing.
    func currentLine(at date: Date) -> Int? {
        guard synced, let song else { return nil }
        let now = song.position(at: date) + 0.25
        var found: Int?
        for (index, line) in lines.enumerated() {
            guard let at = line.at else { continue }
            if at <= now { found = index } else { break }
        }
        return found
    }

    /// A song named by ear has run past its last line: time to listen again.
    func isOver(at date: Date) -> Bool {
        guard phase == .lyrics, let song, song.origin == .heard, synced, let last = lines.last?.at else { return false }
        return song.position(at: date) > last + 12
    }

    func connect(account: Account, language: Language) async {
        #if DEBUG
        // Design work: a made-up song already playing (-OrisSongDemo).
        if ProcessInfo.processInfo.arguments.contains("-OrisSongDemo") {
            song = SongInfo(title: "Luz de Enero", artist: "Las Mareas", origin: .heard, position: 9, stamp: .now)
            lines = [
                .init(at: 0, text: "Camino solo por la orilla", translation: "I walk alone along the shore"),
                .init(at: 5, text: "El viento sabe mi nombre", translation: "The wind knows my name"),
                .init(at: 10, text: "Y la ciudad se queda atrás", translation: "And the city falls behind"),
                .init(at: 16, text: "Como una luz de enero", translation: "Like a January light"),
                .init(at: 22, text: "Que no se quiere apagar", translation: "That doesn’t want to go out"),
                .init(at: 28, text: "Dime dónde vas", translation: "Tell me where you’re going"),
            ]
            synced = true
            counted = 215
            phase = .lyrics
            return
        }
        #endif
        #if DEBUG
        // The on-device path end to end, on a made-up song (-OrisSongLocal).
        if ProcessInfo.processInfo.arguments.contains("-OrisSongLocal") {
            song = SongInfo(title: "January Light", artist: "The Tides", origin: .heard, position: 0, stamp: .now)
            let verse = ["I walk alone along the shore", "The wind knows my name", "And the city falls behind", "Like a January light", "That does not want to go out", "Tell me where you are going"]
            lines = (0..<60).map { .init(at: Double($0 * 4), text: verse[$0 % 6] + ($0 < 30 ? "" : ", once more (\($0))"), translation: nil) }
            synced = true
            phase = .lyrics
            await translateHere(into: language)
            return
        }
        #endif
        await music.start()
        follow(account: account, language: language)
    }

    /// Takes up whatever Apple Music is playing, or just its new playhead.
    func follow(account: Account, language: Language) {
        guard let playing = music.song else { return }
        if let song, song.isSameSong(as: playing), phase != .idle {
            self.song = playing
        } else {
            ear.cancel()
            load(playing, account: account, language: language)
        }
    }

    func listen(account: Account, language: Language) {
        loading?.cancel()
        phase = .hearing
        loading = Task {
            let outcome = await ear.identify()
            guard !Task.isCancelled else { return }
            switch outcome {
            case .found(let heard): load(heard, account: account, language: language)
            case .noMatch: phase = .problem("Couldn’t name that one. Turn it up a little and try again.")
            case .failed: phase = .problem("Oris couldn’t listen just now. Check the microphone and your connection.")
            }
        }
    }

    /// With a language model on the server every language works; without
    /// one only those Apple can translate on the iPhone are offered.
    func findLanguages(account: Account) async {
        let all = Language.catalog.filter { !$0.isAuto }
        if await account.serverTranslatesSongs() {
            offered = all
            return
        }
        let apple = Set(await LanguageAvailability().supportedLanguages.compactMap { $0.languageCode?.identifier })
        offered = all.filter { apple.contains(Locale.Language(identifier: $0.id).languageCode?.identifier ?? "") }
    }

    /// The same song again, in another language.
    func retarget(account: Account, language: Language) {
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("-OrisSongDemo") { return }
        #endif
        guard let song, phase != .idle, phase != .hearing else { return }
        load(song, account: account, language: language)
    }

    /// The language finished downloading (or the download was turned down).
    func languageFetched(into language: Language) async {
        guard let job = localJob, let from = job.source, let to = job.target else { return }
        localJob = nil
        if await LanguageAvailability().status(from: from, to: to) == .installed {
            translate(from: from, to: to)
        } else {
            untranslated = "\(language.name) needs a one-time download to translate here"
        }
    }

    /// Translates on the iPhone a line at a time, starting with the one
    /// being sung, so the words turn as you listen. (Apple's all-at-once
    /// call stalls on a whole song; single lines take a fraction of a second.)
    private func translate(from: Locale.Language, to: Locale.Language) {
        translating?.cancel()
        untranslated = "Translating on your iPhone"
        let texts = lines.map(\.text)
        let first = currentLine(at: .now) ?? 0
        translating = Task {
            let translator = LineTranslator(from: from, to: to)
            var known: [String: String] = [:]
            var missed = 0
            for index in Array(first..<texts.count) + Array(0..<first) {
                let text = texts[index].trimmingCharacters(in: .whitespaces)
                guard !text.isEmpty else { continue }
                if known[text] == nil {
                    // A stuck line is dropped rather than holding up the song.
                    let work = Task { await translator.translate(text) }
                    let limit = Task { try? await Task.sleep(for: .seconds(6)); work.cancel() }
                    let answer = await work.value
                    limit.cancel()
                    guard !Task.isCancelled else { return }
                    known[text] = answer
                    if answer == nil { missed += 1 }
                    if missed >= 4, known.isEmpty { break }
                }
                guard lines.indices.contains(index), lines[index].text == texts[index] else { return }
                lines[index].translation = known[text]
            }
            untranslated = known.isEmpty ? "Couldn’t translate this one on the iPhone" : nil
        }
    }

    /// The server sent words without a translation: do it here if Apple can.
    private func translateHere(into language: Language) async {
        let sample = lines.prefix(40).map(\.text).joined(separator: "\n")
        guard let spoken = NLLanguageRecognizer.dominantLanguage(for: sample) else {
            untranslated = "Couldn’t tell this song’s language"
            return
        }
        let from = Locale.Language(identifier: spoken.rawValue)
        let to = Locale.Language(identifier: language.id)
        guard from.languageCode != to.languageCode else { return }
        switch await LanguageAvailability().status(from: from, to: to) {
        case .installed:
            translate(from: from, to: to)
        case .supported:
            // Apple's own sheet asks to download the language.
            untranslated = "Getting \(language.name) ready on your iPhone"
            localJob = TranslationSession.Configuration(source: from, target: to)
        default:
            untranslated = "\(language.name) isn’t available for this song yet"
        }
    }

    func stop() {
        translating?.cancel()
        loading?.cancel()
        ear.cancel()
        music.stop()
        phase = .idle
        song = nil
        lines = []
    }

    func reset() {
        translating?.cancel()
        loading?.cancel()
        ear.cancel()
        phase = .idle
        song = nil
        lines = []
    }

    private func load(_ found: SongInfo, account: Account, language: Language) {
        loading?.cancel()
        translating?.cancel()
        song = found
        lines = []
        localJob = nil
        untranslated = nil
        phase = .loading
        loading = Task {
            do {
                let result = try await account.lyrics(for: found, into: language)
                guard !Task.isCancelled else { return }
                guard result.found, !result.lines.isEmpty else {
                    phase = .missing
                    return
                }
                lines = result.lines
                synced = result.synced
                counted = result.chargedSeconds
                phase = .lyrics
                if !result.lines.contains(where: { $0.translation != nil }), result.sourceLanguage?.hasPrefix(language.id) != true {
                    await translateHere(into: language)
                }
            } catch {
                guard !Task.isCancelled else { return }
                phase = .problem((error as? APIFailure)?.message ?? "Couldn’t get the words. Try again.")
            }
        }
    }
}

struct SongsView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(Account.self) private var account
    @Environment(InterpretViewModel.self) private var interpreter
    @State private var model = SongsModel()
    /// The language the words are shown in; starts as the one you speak.
    @AppStorage("oris.songLanguage") private var chosen = ""

    private var languages: [Language] {
        model.offered ?? Language.catalog.filter { !$0.isAuto }
    }

    private var language: Language {
        languages.first { $0.id == chosen } ?? languages.first { $0.id == interpreter.pair.source.id } ?? languages.first ?? .english
    }

    var body: some View {
        ZStack {
            OrisBackdrop().ignoresSafeArea()

            VStack(spacing: 0) {
                bar
                Group {
                    switch model.phase {
                    case .idle: idle
                    case .hearing: hearing
                    case .loading: waiting
                    case .lyrics: LyricsScroll(model: model, language: language)
                    case .missing: note("No words found for this one", "Oris knows the song but has no lyrics for it yet.")
                    case .problem(let why): note("Something got in the way", why)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .transition(.opacity)

                footer
            }
            .padding(.horizontal, OrisTheme.gutter)
            .animation(.smooth(duration: 0.35), value: model.phase)
        }
        .task {
            await model.findLanguages(account: account)
            await model.connect(account: account, language: language)
        }
        .sensoryFeedback(.impact(weight: .medium), trigger: model.phase == .hearing)
        .onChange(of: model.music.song) { model.follow(account: account, language: language) }
        .onChange(of: chosen) { model.retarget(account: account, language: language) }
        .translationTask(model.localJob) { session in
            try? await session.prepareTranslation()
            await model.languageFetched(into: language)
        }
        .onDisappear { model.stop() }
        .sensoryFeedback(.success, trigger: model.phase) { _, new in new == .lyrics }
    }

    // MARK: Pieces

    private var bar: some View {
        HStack(spacing: 12) {
            if let song = model.song, model.phase != .idle {
                VStack(alignment: .leading, spacing: 1) {
                    Text(song.title)
                        .font(.orisLabel(.headline, weight: .bold))
                        .foregroundStyle(OrisTheme.ink)
                        .lineLimit(1)
                    Text(song.artist.isEmpty ? "Unknown artist" : song.artist)
                        .font(.orisLabel(.subheadline, weight: .regular))
                        .foregroundStyle(OrisTheme.graphite)
                        .lineLimit(1)
                }
                .transition(.opacity.combined(with: .move(edge: .leading)))
            } else {
                Text("SONGS")
                    .font(.orisLabel(.caption, weight: .bold))
                    .kerning(2.4)
                    .foregroundStyle(OrisTheme.graphite)
            }
            Spacer(minLength: 8)
            languageMenu
            Button { dismiss() } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(OrisTheme.ink)
                    .frame(width: 44, height: 44)
            }
            .buttonStyle(.plain)
            .glassEffect(.regular.interactive(), in: .circle)
            .accessibilityLabel("Close")
        }
        .padding(.top, 8)
        .padding(.bottom, 6)
    }

    /// Which language the words are shown in.
    private var languageMenu: some View {
        Menu {
            Picker("Translate to", selection: $chosen) {
                ForEach(languages) { option in
                    Text("\(option.flag)  \(option.name)").tag(option.id)
                }
            }
        } label: {
            HStack(spacing: 6) {
                Text(language.flag)
                Text(language.name)
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                    .lineLimit(1)
                Image(systemName: "chevron.up.chevron.down")
                    .font(.system(size: 10, weight: .bold))
                    .foregroundStyle(OrisTheme.graphite)
            }
            .padding(.horizontal, 14)
            .frame(height: 44)
            .contentShape(.capsule)
        }
        .glassEffect(.regular.interactive(), in: .capsule)
        .onChange(of: model.offered) { if chosen != language.id { chosen = language.id } }
        .accessibilityLabel("Translate to \(language.name)")
    }

    private var idle: some View {
        VStack(spacing: 0) {
            Spacer()
            Sticker("🎧", size: 84, tilt: -6, floats: true)
            Text("Hear a song in \(language.name)")
                .font(.orisDisplay(.largeTitle, weight: .light))
                .foregroundStyle(OrisTheme.ink)
                .multilineTextAlignment(.center)
                .padding(.top, 22)
            Text("Play it out loud from Spotify, YouTube Music or anywhere, and Oris names it by ear. Apple Music connects by itself.")
                .font(.orisLabel(.body, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .multilineTextAlignment(.center)
                .padding(.top, 10)
                .padding(.horizontal, 8)
            Spacer()
            Spacer()
        }
    }

    private var hearing: some View {
        VStack(spacing: 18) {
            WaveformBars(level: 0.7, color: OrisTheme.ink)
                .frame(width: 96, height: 56)
            Text("Listening for the song")
                .font(.orisDisplay(.title2, weight: .light))
                .foregroundStyle(OrisTheme.ink)
            Text("Hold the iPhone near the music.")
                .font(.orisLabel(.subheadline, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
        }
    }

    private var waiting: some View {
        VStack(spacing: 16) {
            ProgressView().controlSize(.large)
            Text("Finding the words")
                .font(.orisDisplay(.title2, weight: .light))
                .foregroundStyle(OrisTheme.ink)
        }
    }

    private func note(_ title: String, _ detail: String) -> some View {
        VStack(spacing: 10) {
            Text(title)
                .font(.orisDisplay(.title2, weight: .light))
                .foregroundStyle(OrisTheme.ink)
            Text(detail)
                .font(.orisLabel(.body, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
        }
        .multilineTextAlignment(.center)
        .padding(.horizontal, 12)
    }

    /// Wide and inviting until a song is found, then it tucks itself into
    /// the corner and keeps time while the words take the screen.
    private var footer: some View {
        let playing = model.phase == .lyrics
        return VStack(spacing: playing ? -37 : 12) {
            ListenButton(
                mode: playing ? .playing : model.phase == .hearing ? .hearing : .invite,
                title: model.phase == .hearing ? "Listening, tap to stop" : model.phase == .idle ? "Listen for a song" : "Listen for another"
            ) {
                if model.phase == .hearing { model.reset() } else { model.listen(account: account, language: language) }
            }
            .frame(maxWidth: .infinity, alignment: .trailing)
            .opacity(model.phase == .loading ? 0 : 1)
            .disabled(model.phase == .loading)

            HStack(spacing: 6) {
                Circle()
                    .fill(model.music.song != nil ? Color.green : OrisTheme.graphite.opacity(0.4))
                    .frame(width: 6, height: 6)
                Text(sourceLine).lineLimit(1)
            }
            .font(.orisLabel(.caption, weight: .medium))
            .foregroundStyle(OrisTheme.graphite)
            .frame(height: 18)
            .frame(maxWidth: .infinity, alignment: playing ? .leading : .center)
            .padding(.trailing, playing ? 72 : 0)
        }
        .padding(.top, 6)
        .padding(.bottom, 10)
        .animation(.spring(duration: 0.55, bounce: 0.28), value: model.phase)
    }

    private var sourceLine: String {
        if model.phase == .lyrics, let why = model.untranslated { return why }
        if model.phase == .lyrics, model.counted > 0 {
            let minutes = max(1, Int((Double(model.counted) / 60).rounded()))
            return "\(minutes) min of your interpreting time used"
        }
        if model.music.denied { return "Apple Music is off for Oris in Settings" }
        return model.music.song != nil ? "Following Apple Music" : "Apple Music connects when it plays"
    }
}

/// The words, scrolling with the song: the line being sung is large and
/// in your language, with the original beneath it.
private struct LyricsScroll: View {
    let model: SongsModel
    let language: Language
    @Environment(Account.self) private var account

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.3)) { context in
            let current = model.currentLine(at: context.date)
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 22) {
                        ForEach(Array(model.lines.enumerated()), id: \.offset) { index, line in
                            row(line, isOn: !model.synced || current == index, isPast: (current ?? -1) > index)
                                .id(index)
                        }
                    }
                    .padding(.top, 24)
                    .padding(.bottom, 220)
                }
                .scrollIndicators(.hidden)
                .scrollEdgeEffectStyle(.soft, for: .all)
                .onChange(of: current) { _, line in
                    guard let line else { return }
                    withAnimation(.smooth(duration: 0.6)) { proxy.scrollTo(line, anchor: UnitPoint(x: 0.5, y: 0.32)) }
                }
            }
            .onChange(of: model.isOver(at: context.date)) { _, over in
                // Named by ear, the next song is unknown until Oris hears it.
                if over { model.listen(account: account, language: language) }
            }
        }
    }

    private func row(_ line: APISong.Line, isOn: Bool, isPast: Bool) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(line.translation ?? line.text)
                .font(.oris(isOn && model.synced ? 30 : 24, weight: isOn ? .medium : .light, relativeTo: .title))
                .foregroundStyle(OrisTheme.ink)
            if line.translation != nil, line.translation != line.text {
                Text(line.text)
                    .font(.orisLabel(.subheadline, weight: .regular))
                    .foregroundStyle(OrisTheme.graphite)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .opacity(isOn ? 1 : (isPast ? 0.28 : 0.5))
        .animation(.smooth(duration: 0.35), value: isOn)
    }
}

/// The one control in music mode. It glows with the spectrum, its bars keep
/// time, and once a song is found it shrinks to a round key in the corner.
private struct ListenButton: View {
    enum Mode { case invite, hearing, playing }
    let mode: Mode
    let title: String
    var action: () -> Void
    @Environment(\.accessibilityReduceMotion) private var still

    private var compact: Bool { mode == .playing }
    private var colors: [Color] { OrisTheme.spectrum + [OrisTheme.spectrum[0]] }

    var body: some View {
        Button(action: action) {
            HStack(spacing: 12) {
                Beat(lively: mode != .invite, color: OrisTheme.onInk)
                if !compact {
                    Text(title)
                        .font(.orisLabel(.body, weight: .bold))
                        .foregroundStyle(OrisTheme.onInk)
                        .lineLimit(1)
                        .contentTransition(.opacity)
                        .transition(.opacity.combined(with: .scale(scale: 0.8)))
                }
            }
            .frame(maxWidth: compact ? nil : .infinity)
            .frame(width: compact ? 56 : nil, height: compact ? 56 : 60)
            .background(OrisTheme.ink, in: .capsule)
            .overlay { ring }
            .background { halo }
            .contentShape(.capsule)
        }
        .buttonStyle(PressScaleStyle())
        .accessibilityLabel(compact ? "Listen for another song" : title)
    }

    /// A turning rim of colour, brightest while listening.
    private var ring: some View {
        TimelineView(.animation(paused: still)) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            Capsule()
                .strokeBorder(
                    AngularGradient(colors: colors, center: .center, angle: .degrees(t * (mode == .hearing ? 150 : 45))),
                    lineWidth: mode == .hearing ? 2.5 : 1.5
                )
                .opacity(mode == .invite ? 0.7 : 1)
        }
    }

    /// The same colours, soft and breathing, behind the button.
    private var halo: some View {
        TimelineView(.animation(paused: still)) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            let breath = 0.5 + 0.5 * sin(t * (mode == .hearing ? 5 : 1.8))
            Capsule()
                .fill(AngularGradient(colors: colors, center: .center, angle: .degrees(t * (mode == .hearing ? 150 : 45))))
                .blur(radius: compact ? 9 : 16)
                .opacity((mode == .hearing ? 0.55 : 0.3) + 0.25 * breath)
                .scaleEffect(mode == .hearing ? 1 + 0.06 * breath : 1)
                .padding(-2)
        }
    }
}

/// Four bars keeping time.
private struct Beat: View {
    var lively: Bool
    var color: Color
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        TimelineView(.animation(paused: still)) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            HStack(spacing: 3) {
                ForEach(0..<4, id: \.self) { bar in
                    let wave = abs(sin(t * (lively ? 5.2 : 2.4) + Double(bar) * 1.7)) * (0.6 + 0.4 * abs(sin(t * 1.3 + Double(bar))))
                    Capsule()
                        .fill(color)
                        .frame(width: 3, height: 5 + 15 * wave)
                }
            }
            .frame(width: 21, height: 22)
        }
        .accessibilityHidden(true)
    }
}

/// Apple's on-device translation for one song, one line at a time.
private actor LineTranslator {
    private let from: Locale.Language
    private let to: Locale.Language
    private var session: TranslationSession?

    init(from: Locale.Language, to: Locale.Language) {
        self.from = from
        self.to = to
    }

    func translate(_ text: String) async -> String? {
        if session == nil { session = TranslationSession(installedSource: from, target: to) }
        return try? await session?.translate(text).targetText
    }
}
