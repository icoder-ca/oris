@preconcurrency import AVFoundation
import Foundation
import Speech
@preconcurrency import Translation

/// Standard mode: Apple's speech recognition and translation, running on
/// the iPhone. Free, private, works with no signal. It hears one language
/// at a time (the cloud engine tells speakers apart by itself), and covers
/// fewer languages.
nonisolated enum OnDeviceStream {
    enum Support: Sendable { case ready, needsDownload, unsupported }

    /// Whose language the recogniser should be listening for. Set from the
    /// interface, read from the audio loop.
    final class Heard: @unchecked Sendable {
        private let lock = NSLock()
        private var value: Speaker

        init(_ speaker: Speaker) { value = speaker }

        var speaker: Speaker {
            get { lock.withLock { value } }
            set { lock.withLock { value = newValue } }
        }
    }

    // MARK: What this iPhone can do

    private static let regions: [String: String] = [
        "en": "en-US", "es": "es-ES", "fr": "fr-FR", "zh": "zh-CN", "pt": "pt-BR", "ar": "ar-SA",
        "de": "de-DE", "ja": "ja-JP", "ko": "ko-KR", "hi": "hi-IN", "tr": "tr-TR", "id": "id-ID", "ru": "ru-RU",
    ]

    private enum Recogniser {
        case speech(Locale)
        case dictation(Locale)
    }

    private static func recogniser(for language: Language) async -> Recogniser? {
        let wanted = Locale(identifier: regions[language.id] ?? language.id)
        if SpeechTranscriber.isAvailable, let locale = await SpeechTranscriber.supportedLocale(equivalentTo: wanted) {
            return .speech(locale)
        }
        if let locale = await DictationTranscriber.supportedLocale(equivalentTo: wanted) {
            return .dictation(locale)
        }
        return nil
    }

    static func support(for pair: LanguagePair, mode: InterpretMode) async -> Support {
        let legs: [(Language, Language)] = mode == .listen
            ? [(pair.target, pair.source)]
            : [(pair.source, pair.target), (pair.target, pair.source)]
        let availability = LanguageAvailability()
        var needsDownload = false
        for (spoken, other) in legs {
            guard await recogniser(for: spoken) != nil else { return .unsupported }
            let status = await availability.status(
                from: Locale.Language(identifier: spoken.id), to: Locale.Language(identifier: other.id)
            )
            switch status {
            case .installed: continue
            case .supported: needsDownload = true
            default: return .unsupported
            }
        }
        return needsDownload ? .needsDownload : .ready
    }

    // MARK: Running

    /// One recogniser listening for one language, feeding one translator.
    private struct Leg {
        let speaker: Speaker
        let analyzer: SpeechAnalyzer
        let input: AsyncStream<AnalyzerInput>.Continuation
        let converter: AVAudioConverter?
        let format: AVAudioFormat
        let results: Task<Void, Never>

        func feed(_ buffer: AVAudioPCMBuffer) {
            guard let converter else {
                input.yield(AnalyzerInput(buffer: buffer))
                return
            }
            let capacity = AVAudioFrameCount(Double(buffer.frameLength) * format.sampleRate / buffer.format.sampleRate) + 32
            guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else { return }
            var fed = false
            var error: NSError?
            converter.convert(to: out, error: &error) { _, status in
                if fed {
                    status.pointee = .noDataNow
                    return nil
                }
                fed = true
                status.pointee = .haveData
                return buffer
            }
            if error == nil, out.frameLength > 0 { input.yield(AnalyzerInput(buffer: out)) }
        }

        func close() async {
            input.finish()
            try? await analyzer.finalizeAndFinishThroughEndOfInput()
            // Give the last sentence a moment to be translated.
            _ = await results.value
        }
    }

    static func run(
        pair: LanguagePair,
        mode: InterpretMode,
        audio: AudioCapture,
        file: URL?,
        heard: Heard,
        into continuation: AsyncStream<InterpreterEvent>.Continuation
    ) async {
        if mode == .listen { heard.speaker = .them }
        continuation.yield(.notice(.engine(.onDevice)))

        var leg: Leg?
        do {
            leg = try await open(heard.speaker, pair: pair, into: continuation)
        } catch {
            continuation.yield(.notice(.failed("On-device listening couldn’t start. \(error.localizedDescription)")))
            return
        }

        let chunks: AsyncStream<AudioCapture.Chunk>
        do {
            chunks = try audio.start(playing: file)
        } catch {
            continuation.yield(.notice(.failed("The microphone couldn’t start.")))
            await leg?.close()
            return
        }

        for await chunk in chunks {
            continuation.yield(.level(chunk.level))
            // The other person's turn: close this ear, open the other.
            let wanted = mode == .listen ? Speaker.them : heard.speaker
            if let current = leg, current.speaker != wanted {
                await current.close()
                leg = try? await open(wanted, pair: pair, into: continuation)
            }
            leg?.feed(chunk.buffer)
        }
        audio.stop()
        await leg?.close()
    }

    private static func open(_ speaker: Speaker, pair: LanguagePair, into continuation: AsyncStream<InterpreterEvent>.Continuation) async throws -> Leg {
        let spoken = speaker == .you ? pair.source : pair.target
        let other = speaker == .you ? pair.target : pair.source
        guard let kind = await recogniser(for: spoken) else {
            throw APIFailure(status: 0, code: "unsupported", message: "\(spoken.name) isn’t available on this iPhone.")
        }

        let module: any SpeechModule
        let texts: AsyncThrowingStream<(String, Bool), any Error>
        switch kind {
        case .speech(let locale):
            let transcriber = SpeechTranscriber(locale: locale, transcriptionOptions: [], reportingOptions: [.volatileResults, .fastResults], attributeOptions: [])
            module = transcriber
            texts = AsyncThrowingStream { out in
                let task = Task {
                    do {
                        for try await result in transcriber.results { out.yield((String(result.text.characters), result.isFinal)) }
                        out.finish()
                    } catch {
                        out.finish(throwing: error)
                    }
                }
                out.onTermination = { _ in task.cancel() }
            }
        case .dictation(let locale):
            let transcriber = DictationTranscriber(locale: locale, preset: .progressiveLongDictation)
            module = transcriber
            texts = AsyncThrowingStream { out in
                let task = Task {
                    do {
                        for try await result in transcriber.results { out.yield((String(result.text.characters), result.isFinal)) }
                        out.finish()
                    } catch {
                        out.finish(throwing: error)
                    }
                }
                out.onTermination = { _ in task.cancel() }
            }
        }

        // The speech model is a one-time download per language.
        if let request = try await AssetInventory.assetInstallationRequest(supporting: [module]) {
            continuation.yield(.notice(.preparing("Getting \(spoken.name) ready…")))
            try await request.downloadAndInstall()
        }

        let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [module]) ?? AudioCapture.format
        let converter = format == AudioCapture.format ? nil : AVAudioConverter(from: AudioCapture.format, to: format)
        let analyzer = SpeechAnalyzer(modules: [module])
        let (inputs, input) = AsyncStream<AnalyzerInput>.makeStream()
        try await analyzer.start(inputSequence: inputs)

        let translator = Translator(from: spoken, to: other)
        let results = Task {
            var turn: UUID?
            var translation = ""
            var translatedAt = ContinuousClock.now
            do {
                for try await (raw, isFinal) in texts {
                    let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !text.isEmpty else { continue }
                    let id: UUID
                    if let turn {
                        id = turn
                    } else {
                        id = UUID()
                        turn = id
                        translation = ""
                        continuation.yield(.turnBegan(Turn(id: id, speaker: speaker, from: spoken, to: other, source: "", translation: "", isFinal: false)))
                    }
                    continuation.yield(.turnUpdated(id: id, source: text, translation: translation))
                    // Translate as they speak, a couple of times a second, and once more at the end.
                    if isFinal || ContinuousClock.now - translatedAt > .milliseconds(600) {
                        translation = await translator.translate(text) ?? translation
                        translatedAt = .now
                        continuation.yield(.turnUpdated(id: id, source: text, translation: translation))
                    }
                    if isFinal {
                        continuation.yield(.turnEnded(id: id))
                        turn = nil
                    }
                }
            } catch {
                // The recogniser stopped; whatever was heard stays on screen.
            }
            if let turn { continuation.yield(.turnEnded(id: turn)) }
        }
        return Leg(speaker: speaker, analyzer: analyzer, input: input, converter: converter, format: format, results: results)
    }
}

/// Apple's on-device translation for one direction.
private actor Translator {
    private let source: Locale.Language
    private let target: Locale.Language
    private var session: TranslationSession?

    init(from: Language, to: Language) {
        source = Locale.Language(identifier: from.id)
        target = Locale.Language(identifier: to.id)
    }

    func translate(_ text: String) async -> String? {
        if session == nil { session = TranslationSession(installedSource: source, target: target) }
        return try? await session?.translate(text).targetText
    }
}
