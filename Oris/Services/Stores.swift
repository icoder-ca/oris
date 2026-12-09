import AVFoundation
import Foundation
import Observation

// MARK: - Usage

/// Cloud interpreting time left. The server owns the real number (it counts
/// every second of audio it receives); this mirrors it for the interface
/// and ticks down between server updates so the chip moves smoothly.
@Observable
final class UsageMeter {
    /// A new account's free minutes, once. Then `dailyMinutes` every day.
    static let welcomeMinutes = 30
    static let dailyMinutes = 5

    private(set) var remainingSeconds = UsageMeter.welcomeMinutes * 60
    private(set) var allowanceSeconds = UsageMeter.welcomeMinutes * 60
    /// Still on the one-time minutes.
    private(set) var isWelcome = true
    /// Why nothing is left, in the server's words.
    private(set) var limitCode: String?
    private(set) var resetsAt: Date?
    private(set) var planID = "free"
    /// True once the server has told us the balance. Until then the app
    /// only promises on-device interpreting.
    private(set) var isLive = false

    var isPremium: Bool { planID != "free" }
    /// Nothing left to spend, and nothing has come back since we last heard.
    var isOut: Bool { isLive && remainingSeconds <= 0 && (resetsAt ?? .distantFuture) > .now }
    var standardSecondsLeft: Int { remainingSeconds }
    var standardMinutesLeft: Int { Int((Double(remainingSeconds) / 60).rounded(.up)) }
    var standardFraction: Double {
        allowanceSeconds > 0 ? min(1, Double(remainingSeconds) / Double(allowanceSeconds)) : 0
    }

    var planName: String {
        switch planID {
        case "annual", "monthly": "Premium"
        case "trip": "Trip Pass"
        default: "Free"
        }
    }

    /// When more minutes come, in a few words: "Refills at 7:00 PM".
    var refillLine: String {
        if isPremium {
            guard let resetsAt else { return "Refills every month" }
            return "Refills \(resetsAt.formatted(.dateTime.month(.abbreviated).day()))"
        }
        if isWelcome { return "Then \(Self.dailyMinutes) free every day" }
        guard let resetsAt, resetsAt > .now else { return "\(Self.dailyMinutes) free every day" }
        let time = resetsAt.formatted(date: .omitted, time: .shortened)
        return remainingSeconds > 0 ? "Refills at \(time)" : "\(Self.dailyMinutes) more at \(time)"
    }

    /// What the number of minutes is out of: "of 30 free minutes".
    var allowanceLine: String {
        if isPremium { return "minutes left this month" }
        return isWelcome ? "of \(Self.welcomeMinutes) free minutes left" : "of \(Self.dailyMinutes) minutes left today"
    }

    /// Signed out: back to what a new person sees.
    func reset() {
        remainingSeconds = Self.welcomeMinutes * 60
        allowanceSeconds = Self.welcomeMinutes * 60
        isWelcome = true
        resetsAt = nil
        planID = "free"
        isLive = false
    }

    func apply(_ usage: APIUsage, plan: APIPlan) {
        remainingSeconds = max(0, usage.remainingSeconds)
        allowanceSeconds = max(usage.allowanceSeconds, usage.remainingSeconds, 1)
        isWelcome = usage.phase == "welcome"
        limitCode = usage.limitCode
        resetsAt = usage.resetsAt
        planID = plan.id
        isLive = true
    }

    /// The server's word during a stream.
    func setRemaining(_ seconds: Int) {
        remainingSeconds = max(0, seconds)
        allowanceSeconds = max(allowanceSeconds, remainingSeconds)
        isLive = true
    }

    /// The stream ended because the minutes did.
    func runOut(code: String, resetsAt: Date?) {
        setRemaining(0)
        isWelcome = false
        limitCode = code
        self.resetsAt = resetsAt ?? self.resetsAt
    }

    /// A local tick between server updates.
    func consume(seconds: Int) {
        remainingSeconds = max(0, remainingSeconds - seconds)
    }
}

// MARK: - Sessions

/// Finished conversations, kept on the iPhone. When you're signed in they
/// are also saved to your Oris account (the account wires `onSave` and
/// `onRemove`).
@Observable
final class SessionStore {
    private(set) var sessions: [Session] = []
    @ObservationIgnored var onSave: ((Session) -> Void)?
    @ObservationIgnored var onRemove: ((Session) -> Void)?
    private let file: URL?

    /// `persist: false` keeps everything in memory (previews, screenshots).
    init(persist: Bool = true) {
        if persist, let folder = try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true) {
            file = folder.appending(path: "sessions.json")
            load()
        } else {
            file = nil
        }
    }

    func add(_ session: Session) {
        sessions.insert(session, at: 0)
        save()
        onSave?(session)
    }

    func remove(_ session: Session) {
        sessions.removeAll { $0.id == session.id }
        save()
        onRemove?(session)
    }

    /// Adds sessions from the account that this iPhone doesn't have yet.
    func merge(_ records: [SessionRecord]) {
        let known = Set(sessions.map(\.id))
        let fresh = records.filter { !known.contains($0.id) }.compactMap(\.session)
        guard !fresh.isEmpty else { return }
        sessions = (sessions + fresh).sorted { $0.startedAt > $1.startedAt }
        save()
    }

    func removeAll() {
        sessions = []
        save()
    }

    private func load() {
        guard let file, let data = try? Data(contentsOf: file),
              let records = try? OrisAPI.decoder.decode([SessionRecord].self, from: data) else { return }
        sessions = records.compactMap(\.session)
    }

    private func save() {
        guard let file, let data = try? OrisAPI.encoder.encode(sessions.map(SessionRecord.init)) else { return }
        try? data.write(to: file, options: [.atomic, .completeFileProtection])
    }

    /// Sample history for design work and screenshots. Never used in a normal launch.
    func seedSamples() {
        func sample(_ pair: LanguagePair, _ keys: [String], hoursAgo: Double, seconds: Int) -> Session {
            let turns = keys.enumerated().map { index, key in
                let speaker: Speaker = index.isMultiple(of: 2) ? .you : .them
                let from = speaker == .you ? pair.source : pair.target
                let to = speaker == .you ? pair.target : pair.source
                return Turn(
                    id: UUID(), speaker: speaker, from: from, to: to,
                    source: Phrasebook.text(key, in: from),
                    translation: Phrasebook.text(key, in: to),
                    isFinal: true
                )
            }
            let started = Date.now.addingTimeInterval(-hoursAgo * 3600)
            return Session(
                id: UUID(), pair: pair, startedAt: started, seconds: seconds, turns: turns,
                title: KeywordSessionNamer().title(for: turns, pair: pair, endedAt: started)
            )
        }
        sessions = [
            sample(LanguagePair(source: .english, target: .spanish), ["howMuch", "price", "thanks"], hoursAgo: 1.5, seconds: 312),
            sample(LanguagePair(source: .english, target: .french), ["menu", "fine"], hoursAgo: 26, seconds: 148),
            sample(LanguagePair(source: .mandarin, target: .english), ["whereIs", "directions", "thanks"], hoursAgo: 74, seconds: 521),
        ]
    }
}

// MARK: - Speech out

/// Reads a translation aloud.
protocol SpeechService: AnyObject {
    /// Called when reading aloud starts (true) and stops (false).
    var onSpeakingChanged: ((Bool) -> Void)? { get set }
    func canSpeak(_ language: Language) -> Bool
    func speak(_ text: String, in language: Language)
}

/// Uses the voices already installed on the iPhone, so tap-to-hear costs nothing.
final class SystemSpeechService: NSObject, SpeechService, AVSpeechSynthesizerDelegate {
    private let synthesizer = AVSpeechSynthesizer()
    var onSpeakingChanged: ((Bool) -> Void)?

    override init() {
        super.init()
        synthesizer.delegate = self
    }

    func canSpeak(_ language: Language) -> Bool {
        AVSpeechSynthesisVoice(language: language.id) != nil
    }

    func speak(_ text: String, in language: Language) {
        guard let voice = AVSpeechSynthesisVoice(language: language.id) else { return }
        synthesizer.stopSpeaking(at: .immediate)
        let utterance = AVSpeechUtterance(string: text)
        utterance.voice = voice
        synthesizer.speak(utterance)
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didStart utterance: AVSpeechUtterance) {
        Task { @MainActor in onSpeakingChanged?(true) }
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        Task { @MainActor in onSpeakingChanged?(false) }
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        Task { @MainActor in onSpeakingChanged?(false) }
    }
}
