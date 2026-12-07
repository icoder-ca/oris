import Foundation

/// Which engine is doing the work for a stream.
nonisolated enum EngineKind: String, Sendable {
    /// Oris cloud: every accent, auto speaker detection, metered minutes.
    case cloud
    /// Apple's models on the iPhone: free, private, works offline.
    case onDevice
    case demo
}

/// Things an engine tells the interface that aren't words.
nonisolated enum InterpreterNotice: Sendable, Equatable {
    case engine(EngineKind)
    /// "They speak: Auto" has heard enough to know the language.
    case detected(Language)
    /// Cloud seconds left, straight from the server.
    case usage(remaining: Int)
    case lowBalance(remaining: Int)
    /// The allowance ran out. The stream ends after the current sentence.
    case limit(code: String, resetsAt: Date?)
    case micDenied
    /// The on-device languages for this pair need a one-time download.
    case needsDownload
    /// Getting ready (e.g. "Getting English ready…").
    case preparing(String)
    case unsupported(String)
    case failed(String)
}

/// What an interpreter reports while it is listening.
nonisolated enum InterpreterEvent: Sendable {
    /// Input loudness, 0...1.
    case level(Double)
    case turnBegan(Turn)
    case turnUpdated(id: UUID, source: String, translation: String)
    case turnEnded(id: UUID)
    /// A finished turn, corrected by the second pass.
    case turnRefined(id: UUID, source: String, translation: String)
    case notice(InterpreterNotice)
}

/// The seam between the interface and whatever hears and translates.
///
/// The view model only ever talks to this protocol. Cancelling the task
/// that consumes the stream stops the engine.
protocol InterpreterEngine {
    /// True when the engine plays scripted audio rather than hearing the room.
    var isDemo: Bool { get }
    func events(for pair: LanguagePair, mode: InterpretMode) -> AsyncStream<InterpreterEvent>
    /// On-device only hears one language at a time: say whose turn it is.
    func hear(_ speaker: Speaker)
    /// Silence the mic while a translation is read aloud.
    func setMuted(_ muted: Bool)
    /// Stop hearing but deliver the last words. Returns false if the engine
    /// can't, and the stream should simply be cancelled.
    func finishUp() -> Bool
}

extension InterpreterEngine {
    func hear(_ speaker: Speaker) {}
    func setMuted(_ muted: Bool) {}
    func finishUp() -> Bool { false }
}

/// Plays a scripted exchange from the phrasebook, word by word, for design
/// work and screenshots (`-OrisDemoEngine`). Never used in a normal launch.
final class DemoInterpreterEngine: InterpreterEngine {
    let isDemo = true

    func events(for pair: LanguagePair, mode: InterpretMode) -> AsyncStream<InterpreterEvent> {
        AsyncStream { continuation in
            let task = Task {
                try? await Self.play(pair: pair, mode: mode, into: continuation)
                continuation.finish()
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    private static func play(
        pair: LanguagePair,
        mode: InterpretMode,
        into continuation: AsyncStream<InterpreterEvent>.Continuation
    ) async throws {
        let script = Phrasebook.demoConversation.filter { mode == .conversation || $0.speaker == .them }

        continuation.yield(.notice(.engine(.demo)))
        try await quiet(600, into: continuation)
        for line in script {
            let from = line.speaker == .you ? pair.source : pair.target
            let to = line.speaker == .you ? pair.target : pair.source
            let heard = tokens(Phrasebook.text(line.key, in: from), from)
            let translated = tokens(Phrasebook.text(line.key, in: to), to)
            let id = UUID()

            continuation.yield(.turnBegan(Turn(
                id: id, speaker: line.speaker, from: from, to: to,
                source: "", translation: "", isFinal: false
            )))

            for index in heard.indices {
                for _ in 0..<3 {
                    continuation.yield(.level(Double.random(in: 0.45...1)))
                    try await Task.sleep(for: .milliseconds(from.isUnspaced ? 30 : 55))
                }
                // The translation trails the speaker by a word, as a real one would.
                let done = translated.count * index / max(heard.count, 1)
                continuation.yield(.turnUpdated(
                    id: id,
                    source: join(heard.prefix(index + 1), from),
                    translation: join(translated.prefix(done), to)
                ))
            }

            try await quiet(260, into: continuation)
            continuation.yield(.turnUpdated(id: id, source: join(heard[...], from), translation: join(translated[...], to)))
            continuation.yield(.turnEnded(id: id))
            try await quiet(850, into: continuation)
        }
    }

    private static func quiet(_ milliseconds: Int, into continuation: AsyncStream<InterpreterEvent>.Continuation) async throws {
        for _ in 0..<max(1, milliseconds / 85) {
            continuation.yield(.level(Double.random(in: 0.03...0.14)))
            try await Task.sleep(for: .milliseconds(85))
        }
    }

    private static func tokens(_ text: String, _ language: Language) -> [String] {
        language.isUnspaced ? text.map(String.init) : text.split(separator: " ").map(String.init)
    }

    private static func join(_ tokens: ArraySlice<String>, _ language: Language) -> String {
        tokens.joined(separator: language.isUnspaced ? "" : " ")
    }
}
