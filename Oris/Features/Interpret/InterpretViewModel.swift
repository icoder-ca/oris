import Foundation
import Observation
import SwiftUI

/// Owns one interpreting conversation: the language pair, the turns on
/// screen, and the engine that is listening.
@Observable
final class InterpretViewModel {
    enum Phase { case idle, listening }

    /// The pair you last used, remembered between launches.
    var pair = InterpretViewModel.savedPair() {
        didSet { UserDefaults.standard.set("\(pair.source.id)|\(pair.target.id)", forKey: "oris.pair") }
    }

    private static func savedPair() -> LanguagePair {
        let ids = (UserDefaults.standard.string(forKey: "oris.pair") ?? "").split(separator: "|").map(String.init)
        if ids.count == 2, let source = Language.named(ids[0]), let target = Language.named(ids[1]), source != target {
            return LanguagePair(source: source, target: target)
        }
        if ids.count == 2, ids[1] == "auto", let source = Language.named(ids[0]) {
            return LanguagePair(source: source, target: .auto)
        }
        return LanguagePair(source: .english, target: .spanish)
    }
    var mode: InterpretMode = .conversation
    var autoSpeak = false

    private(set) var phase: Phase = .idle
    private(set) var turns: [Turn] = []
    private(set) var level: Double = 0
    private(set) var elapsed = 0
    private(set) var activeSpeaker: Speaker?
    /// Bumps on every swap so the swap control can keep turning the same way.
    private(set) var swapCount = 0
    /// The conversation just saved, for the "Saved" note on Home.
    private(set) var lastSaved: Session?
    /// Whether the "Saved" note is still showing above the mic.
    private(set) var showSavedNote = false
    /// Which engine is doing the work right now (cloud or on-device).
    private(set) var engineKind: EngineKind?
    /// On-device hears one language at a time: whose turn it is.
    private(set) var heard: Speaker = .you
    /// The transcript is unfolded. It opens with speech and folds away
    /// three seconds after the last words, or three seconds after stopping.
    private(set) var transcriptOpen = false
    private var foldTask: Task<Void, Never>?

    private func keepTranscriptOpen() {
        if !transcriptOpen {
            withAnimation(.spring(duration: 0.55, bounce: 0.22)) { transcriptOpen = true }
        }
        foldTask?.cancel()
        foldTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(3))
            guard !Task.isCancelled, let self else { return }
            withAnimation(.spring(duration: 0.55, bounce: 0.22)) { self.transcriptOpen = false }
        }
    }

    /// The mic is closed and the last words are arriving.
    private(set) var isFinishing = false
    /// "Getting English ready…" while a language downloads.
    private(set) var preparing: String?
    /// Cloud seconds left once it drops under a minute.
    private(set) var lowBalance: Int?
    /// Something the person needs to see or decide. The view presents it.
    var prompt: Prompt?

    enum Prompt: Identifiable, Equatable {
        /// The cloud allowance is spent.
        case limit(code: String, resetsAt: Date?)
        case micDenied
        /// On-device languages for this pair need a one-time download.
        case download
        case message(String)

        var id: String {
            switch self {
            case .limit: "limit"
            case .micDenied: "mic"
            case .download: "download"
            case .message(let text): text
            }
        }
    }

    /// On-device needs to be told who is talking; the cloud works it out.
    var needsSpeakerSwitch: Bool { isListening && engineKind == .onDevice && mode == .conversation }

    /// Listening stops by itself after this long without speech, so an
    /// abandoned mic never burns through minutes.
    static let silenceLimit = 60
    /// A saved conversation clears from Home after this long untouched,
    /// so the next visit starts fresh.
    static let idleReset: Duration = .seconds(5 * 60)

    let usage: UsageMeter
    let sessions: SessionStore
    private let engine: any InterpreterEngine
    private let speech: any SpeechService
    private let namer: any SessionNamer
    private var silentFor = 0
    private var resetTask: Task<Void, Never>?

    private let captions = CaptionActivity()
    private var listenTask: Task<Void, Never>?
    private var clockTask: Task<Void, Never>?
    private var firstTurnOfSession = 0
    private var startedAt = Date.now

    init(engine: any InterpreterEngine, speech: any SpeechService, usage: UsageMeter, sessions: SessionStore, namer: any SessionNamer = KeywordSessionNamer()) {
        self.namer = namer
        self.engine = engine
        self.speech = speech
        self.usage = usage
        self.sessions = sessions
        // Oris never translates its own voice: the mic is muted while it reads aloud.
        speech.onSpeakingChanged = { [weak self] speaking in
            self?.engine.setMuted(speaking)
        }
    }

    /// Asked before the mic opens; false when there's no account yet.
    var mayStart: () -> Bool = { true }

    var isListening: Bool { phase == .listening }
    var isDemo: Bool { engine.isDemo }

    // MARK: Listening

    func toggle() {
        isListening ? stop() : start()
    }

    func start() {
        guard !isListening, mayStart() else { return }
        // Out of minutes: the plans, every time, unless they chose to run on the iPhone.
        if usage.isOut, OrisModel.current != .device {
            prompt = .limit(code: usage.limitCode ?? (usage.isPremium ? "plan_limit" : "daily_limit"), resetsAt: usage.resetsAt)
            return
        }
        withAnimation(.spring(duration: 0.5, bounce: 0.3)) {
            phase = .listening
        }
        elapsed = 0
        silentFor = 0
        resetTask?.cancel()
        lastSaved = nil
        showSavedNote = false
        engineKind = nil
        heard = .you
        isFinishing = false
        preparing = nil
        lowBalance = nil
        pendingLimit = nil
        startedAt = .now
        firstTurnOfSession = turns.count
        captions.start(pair: pair)

        let stream = engine.events(for: pair, mode: mode)
        listenTask = Task { [weak self] in
            for await event in stream {
                // A stopped session takes nothing more from the engine.
                guard !Task.isCancelled else { return }
                self?.handle(event)
            }
            if !Task.isCancelled { self?.finish() }
        }
        clockTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(1))
                guard !Task.isCancelled, let self else { return }
                elapsed += 1
                silentFor += 1
                // Only the cloud is metered; the server corrects this every few seconds.
                if engineKind == .cloud { usage.consume(seconds: 1) }
                if silentFor >= Self.silenceLimit { stop() }
            }
        }
    }

    func stop() {
        guard isListening, !isFinishing else { return }
        // Close the mic but let the last words land; give up after three seconds.
        if engine.finishUp() {
            isFinishing = true
            level = 0
            clockTask?.cancel()
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(3))
                guard let self, isFinishing else { return }
                listenTask?.cancel()
                finish()
            }
        } else {
            listenTask?.cancel()
            finish()
        }
    }

    /// On-device: the other person is about to speak (or you are again).
    func switchHeard() {
        guard needsSpeakerSwitch else { return }
        heard = heard == .you ? .them : .you
        engine.hear(heard)
        withAnimation(.spring(duration: 0.4, bounce: 0.3)) { activeSpeaker = heard }
    }

    private var pendingLimit: Prompt?

    private func finish() {
        guard isListening else { return }
        clockTask?.cancel()
        listenTask = nil
        clockTask = nil
        isFinishing = false
        preparing = nil
        lowBalance = nil
        captions.end()
        // Leave the last lines up for a moment after stopping.
        if transcriptOpen || !turns.isEmpty { keepTranscriptOpen() }
        // The allowance ran out mid-conversation: say so once the mic is down.
        if let pendingLimit {
            prompt = pendingLimit
            self.pendingLimit = nil
        }

        withAnimation(.spring(duration: 0.5, bounce: 0.3)) {
            phase = .idle
            level = 0
            activeSpeaker = nil
            // Keep what was heard, drop a turn that never got a word.
            turns.removeAll { !$0.isFinal && $0.source.isEmpty }
            for index in turns.indices { turns[index].isFinal = true }
        }

        let heard = Array(turns[min(firstTurnOfSession, turns.count)...])
        // "Keep transcripts" in Profile: when off, nothing is stored.
        let keep = UserDefaults.standard.object(forKey: "oris.keepTranscripts") as? Bool ?? true
        if !heard.isEmpty, keep {
            let session = Session(
                id: UUID(), pair: pair, startedAt: startedAt, seconds: max(elapsed, 1), turns: heard,
                title: namer.title(for: heard, pair: pair, endedAt: .now)
            )
            sessions.add(session)
            withAnimation(.spring(duration: 0.5, bounce: 0.3)) {
                lastSaved = session
                showSavedNote = true
            }
            scheduleIdleReset()
        }
    }

    /// Saved already, so after a while untouched Home goes back to a fresh start.
    private func scheduleIdleReset() {
        resetTask?.cancel()
        resetTask = Task { [weak self] in
            try? await Task.sleep(for: Self.idleReset)
            guard !Task.isCancelled, let self, !self.isListening else { return }
            self.clear()
        }
    }

    func dismissSaved() {
        withAnimation(.smooth(duration: 0.3)) { showSavedNote = false }
    }

    private func handle(_ event: InterpreterEvent) {
        switch event {
        case .level(let value):
            level = value
            if value > 0.3 { silentFor = 0 }
        case .turnBegan(let turn):
            silentFor = 0
            keepTranscriptOpen()
            withAnimation(.spring(duration: 0.45, bounce: 0.35)) {
                activeSpeaker = turn.speaker
                turns.append(turn)
            }
        case .turnUpdated(let id, let source, let translation):
            guard let index = turns.lastIndex(where: { $0.id == id }) else { return }
            withAnimation(.smooth(duration: 0.22)) {
                turns[index].source = source
                turns[index].translation = translation
            }
            captions.show(turns[index])
            keepTranscriptOpen()
        case .turnEnded(let id):
            guard let index = turns.lastIndex(where: { $0.id == id }) else { return }
            withAnimation(.smooth(duration: 0.25)) {
                turns[index].isFinal = true
            }
            captions.show(turns[index])
            keepTranscriptOpen()
            if autoSpeak { speak(turns[index]) }
        case .turnRefined(let id, let source, let translation):
            guard let index = turns.lastIndex(where: { $0.id == id }) else { return }
            withAnimation(.smooth(duration: 0.35)) {
                turns[index].source = source
                turns[index].translation = translation
                turns[index].refined = true
            }
        case .notice(let notice):
            handle(notice)
        }
    }

    // MARK: Clarify

    /// The few turns before one, as context for a closer look.
    func context(before id: UUID) -> [Turn] {
        guard let index = turns.firstIndex(where: { $0.id == id }) else { return [] }
        return Array(turns[max(0, index - 6)..<index])
    }

    /// Swap in a rewritten translation (politer, simpler) and say it.
    func replaceTranslation(of id: UUID, with text: String) {
        guard let index = turns.lastIndex(where: { $0.id == id }) else { return }
        withAnimation(.smooth(duration: 0.3)) { turns[index].translation = text }
        if autoSpeak { speak(turns[index]) }
    }

    func speak(_ text: String, in language: Language) {
        speech.speak(text, in: language)
    }

    private func handle(_ notice: InterpreterNotice) {
        switch notice {
        case .detected(let language):
            // Auto has its answer: the pair settles on the real language.
            guard language != pair.source else { return }
            withAnimation(.spring(duration: 0.6, bounce: 0.35)) { pair.target = language }
        case .engine(let kind):
            engineKind = kind
            preparing = nil
            if kind == .onDevice { activeSpeaker = mode == .listen ? .them : heard }
        case .usage(let remaining):
            usage.setRemaining(remaining)
        case .lowBalance(let remaining):
            usage.setRemaining(remaining)
            withAnimation(.smooth) { lowBalance = remaining }
        case .limit(let code, let resetsAt):
            usage.runOut(code: code, resetsAt: resetsAt)
            pendingLimit = .limit(code: code, resetsAt: resetsAt)
        case .micDenied:
            prompt = .micDenied
        case .needsDownload:
            prompt = .download
        case .preparing(let text):
            withAnimation(.smooth) { preparing = text }
        case .unsupported(let text), .failed(let text):
            prompt = .message(text)
        }
    }

    // MARK: Pair

    func swap() {
        guard !isListening, !pair.target.isAuto else { return }
        withAnimation(.spring(duration: 0.55, bounce: 0.32)) {
            pair.swap()
            swapCount += 1
        }
    }

    func setLanguage(_ language: Language, for side: PairSide) {
        withAnimation(.spring(duration: 0.5, bounce: 0.3)) {
            switch side {
            case .source:
                if language == pair.target { pair.swap() } else { pair.source = language }
            case .target:
                if language == pair.source { pair.swap() } else { pair.target = language }
            }
        }
    }

    func language(for side: PairSide) -> Language {
        side == .source ? pair.source : pair.target
    }

    // MARK: Phrases and playback

    /// Drops a ready-made phrase into the conversation, already translated.
    func say(_ phrase: Phrase) {
        guard !isListening else { return }
        resetTask?.cancel()
        let turn = Turn(
            id: UUID(), speaker: .you, from: pair.source, to: pair.target,
            source: Phrasebook.text(phrase.id, in: pair.source),
            translation: Phrasebook.text(phrase.id, in: pair.target),
            isFinal: true
        )
        withAnimation(.spring(duration: 0.5, bounce: 0.38)) {
            turns.append(turn)
        }
        if autoSpeak { speak(turn) }
    }

    func canSpeak(_ turn: Turn) -> Bool {
        speech.canSpeak(turn.to)
    }

    func speak(_ turn: Turn) {
        speech.speak(turn.translation, in: turn.to)
    }

    func clear() {
        guard !isListening else { return }
        resetTask?.cancel()
        lastSaved = nil
        showSavedNote = false
        withAnimation(.spring(duration: 0.45, bounce: 0.2)) {
            turns.removeAll()
        }
        firstTurnOfSession = 0
    }
}
