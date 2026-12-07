import Foundation

/// One live interpreting stream through the Oris server: microphone audio
/// goes up, turns come back. The server counts the seconds and decides
/// when the allowance is spent (backend/PROTOCOL.md, `WS /v1/interpret`).
nonisolated enum CloudStream {
    enum Outcome: Sendable {
        /// The stream ran (and ended, cleanly or not).
        case finished
        /// It never started: the caller may fall back to on-device.
        case unavailable(String)
        /// Refused at the door: no cloud seconds left.
        case limited(code: String, resetsAt: Date?)
    }

    private struct Message: Decodable {
        let type: String
        var id: String?
        var speaker: String?
        var from: String?
        var to: String?
        var source: String?
        var translation: String?
        var `final`: Bool?
        var refined: Bool?
        var language: String?
        var remainingSeconds: Int?
        var code: String?
        var message: String?
        var resetsAt: Date?
    }

    static func run(
        socket: URLSessionWebSocketTask,
        pair: LanguagePair,
        mode: InterpretMode,
        tone: String,
        engine: String,
        hints: [String],
        audio: AudioCapture,
        file: URL?,
        into continuation: AsyncStream<InterpreterEvent>.Continuation
    ) async -> Outcome {
        socket.resume()
        defer {
            audio.stop()
            // Ask for a clean finish; the server bills what it received either way.
            socket.send(.string(#"{"type":"stop"}"#)) { _ in
                socket.cancel(with: .normalClosure, reason: nil)
            }
        }

        // 1. Say what we want.
        var start: [String: Any] = [
            "type": "start", "source": pair.source.id, "target": pair.target.id,
            "mode": mode.rawValue, "tone": tone, "engine": engine, "client_session_id": UUID().uuidString.lowercased(),
            "audio": ["format": "pcm_s16le", "sample_rate": 16_000, "channels": 1],
        ]
        if !hints.isEmpty { start["hints"] = hints }
        guard let payload = try? JSONSerialization.data(withJSONObject: start),
              let text = String(data: payload, encoding: .utf8) else { return .unavailable("bad start") }
        do {
            try await socket.send(.string(text))
        } catch {
            return .unavailable("Can’t reach Oris cloud.")
        }

        // 2. Wait for the server to say go (or no).
        guard let first = await firstMessage(from: socket) else { return .unavailable("Oris cloud didn’t answer.") }
        switch first.type {
        case "ready":
            continuation.yield(.notice(.engine(.cloud)))
            if let remaining = first.remainingSeconds { continuation.yield(.notice(.usage(remaining: remaining))) }
        case "limit":
            return .limited(code: first.code ?? "daily_limit", resetsAt: first.resetsAt)
        case "error" where first.code == "unsupported_pair":
            return .unavailable(first.message ?? "This pair isn’t on Oris cloud yet.")
        default:
            return .unavailable(first.message ?? "Oris cloud isn’t available.")
        }

        // 3. Mic up, words down, until someone stops.
        let chunks: AsyncStream<AudioCapture.Chunk>
        do {
            chunks = try audio.start(playing: file)
        } catch {
            continuation.yield(.notice(.failed("The microphone couldn’t start.")))
            return .finished
        }

        await withTaskGroup(of: Void.self) { group in
            group.addTask {
                for await chunk in chunks {
                    continuation.yield(.level(chunk.level))
                    do {
                        try await socket.send(.data(chunk.data))
                    } catch {
                        return
                    }
                }
                // The mic closed: ask for the last words and wait briefly for them.
                try? await socket.send(.string(#"{"type":"stop"}"#))
                try? await Task.sleep(for: .seconds(2.5))
            }
            group.addTask {
                var began: Set<UUID> = []
                while !Task.isCancelled {
                    guard let message = try? await socket.receive() else {
                        if !Task.isCancelled { continuation.yield(.notice(.failed("The connection dropped."))) }
                        return
                    }
                    guard case .string(let text) = message, let parsed = decode(text) else { continue }
                    if handle(parsed, pair: pair, began: &began, into: continuation) { return }
                }
            }
            // Whichever side ends first ends the stream.
            await group.next()
            group.cancelAll()
        }
        return .finished
    }

    /// Returns true when the stream is over.
    private static func handle(_ message: Message, pair: LanguagePair, began: inout Set<UUID>, into continuation: AsyncStream<InterpreterEvent>.Continuation) -> Bool {
        switch message.type {
        case "turn":
            guard let raw = message.id, let id = UUID(uuidString: raw) else { return false }
            let speaker = Speaker(rawValue: message.speaker ?? "") ?? .you
            let from = message.from.flatMap(Language.named) ?? (speaker == .you ? pair.source : pair.target)
            let to = message.to.flatMap(Language.named) ?? (speaker == .you ? pair.target : pair.source)
            if began.insert(id).inserted {
                continuation.yield(.turnBegan(Turn(id: id, speaker: speaker, from: from, to: to, source: "", translation: "", isFinal: false)))
            }
            if message.refined == true {
                continuation.yield(.turnRefined(id: id, source: message.source ?? "", translation: message.translation ?? ""))
                return false
            }
            continuation.yield(.turnUpdated(id: id, source: message.source ?? "", translation: message.translation ?? ""))
            if message.final == true { continuation.yield(.turnEnded(id: id)) }
        case "detected":
            if let language = message.language.flatMap(Language.named) { continuation.yield(.notice(.detected(language))) }
        case "usage":
            if let remaining = message.remainingSeconds { continuation.yield(.notice(.usage(remaining: remaining))) }
        case "warning":
            if let remaining = message.remainingSeconds { continuation.yield(.notice(.lowBalance(remaining: remaining))) }
        case "limit":
            continuation.yield(.notice(.limit(code: message.code ?? "daily_limit", resetsAt: message.resetsAt)))
        case "error":
            continuation.yield(.notice(.failed(message.message ?? "Oris cloud had a problem.")))
            return true
        case "ended":
            if let remaining = message.remainingSeconds { continuation.yield(.notice(.usage(remaining: remaining))) }
            return true
        default:
            break
        }
        return false
    }

    private static func decode(_ text: String) -> Message? {
        try? OrisAPI.decoder.decode(Message.self, from: Data(text.utf8))
    }

    /// The first server message, or nil after six seconds of nothing.
    private static func firstMessage(from socket: URLSessionWebSocketTask) async -> Message? {
        await withTaskGroup(of: Message?.self) { group in
            group.addTask {
                guard case .string(let text)? = try? await socket.receive() else { return nil }
                return decode(text)
            }
            group.addTask {
                try? await Task.sleep(for: .seconds(6))
                return nil
            }
            let first = await group.next() ?? nil
            group.cancelAll()
            return first
        }
    }
}
