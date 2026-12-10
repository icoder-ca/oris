import SwiftUI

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
    let music = AppleMusicWatcher()
    let ear = SongListener()

    private var loading: Task<Void, Never>?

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

    func stop() {
        loading?.cancel()
        ear.cancel()
        music.stop()
        phase = .idle
        song = nil
        lines = []
    }

    func reset() {
        loading?.cancel()
        ear.cancel()
        phase = .idle
        song = nil
        lines = []
    }

    private func load(_ found: SongInfo, account: Account, language: Language) {
        loading?.cancel()
        song = found
        lines = []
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

    private var language: Language { interpreter.pair.source }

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
                    case .lyrics: LyricsScroll(model: model)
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
        .task { await model.connect(account: account, language: language) }
        .onChange(of: model.music.song) { model.follow(account: account, language: language) }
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

    private var footer: some View {
        VStack(spacing: 10) {
            if model.phase == .hearing {
                Button("Cancel") { model.reset() }
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                    .frame(height: 52)
            } else if model.phase != .loading {
                InkButton(title: model.phase == .idle ? "Listen for a song" : "Listen for another") {
                    model.listen(account: account, language: language)
                }
            }

            HStack(spacing: 6) {
                Circle()
                    .fill(model.music.song != nil ? Color.green : OrisTheme.graphite.opacity(0.4))
                    .frame(width: 6, height: 6)
                Text(sourceLine)
            }
            .font(.orisLabel(.caption, weight: .medium))
            .foregroundStyle(OrisTheme.graphite)
            .frame(height: 18)
        }
        .padding(.bottom, 10)
    }

    private var sourceLine: String {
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
    @Environment(Account.self) private var account
    @Environment(InterpretViewModel.self) private var interpreter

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
                if over { model.listen(account: account, language: interpreter.pair.source) }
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
