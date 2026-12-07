import Foundation

/// The real interpreter. For each stream it picks an engine:
///
/// - Oris cloud when there are cloud seconds left and the server answers
///   (every accent, both speakers told apart automatically);
/// - Apple's on-device models otherwise (free, private, offline, one
///   language at a time).
///
/// If the cloud can't be reached it falls back to on-device by itself, so a
/// bad connection abroad never leaves someone with nothing.
final class LiveInterpreterEngine: InterpreterEngine {
    let isDemo = false

    private let api: OrisAPI
    private let usage: UsageMeter
    private let audio = AudioCapture()
    private let heard = OnDeviceStream.Heard(.you)

    static let engineKey = OrisModel.key

    init(api: OrisAPI, usage: UsageMeter) {
        self.api = api
        self.usage = usage
    }

    func hear(_ speaker: Speaker) { heard.speaker = speaker }
    func setMuted(_ muted: Bool) { audio.isMuted = muted }

    func finishUp() -> Bool {
        // Ending the audio lets each engine flush its last words and close.
        audio.stop()
        return true
    }

    func events(for pair: LanguagePair, mode: InterpretMode) -> AsyncStream<InterpreterEvent> {
        let model = OrisModel.current
        let onDeviceOnly = model == .device
        let engineName = model.isAvailable ? (model.serverName ?? "auto") : "auto"
        let tone = UserDefaults.standard.string(forKey: "oris.tone") ?? "Natural"
        let wantsCloud = !onDeviceOnly && api.isConfigured && (usage.remainingSeconds > 0 || !usage.isLive)
        heard.speaker = .you
        let hints = Vocabulary.words
        let api = api, audio = audio, heard = heard
        let file = Self.testFile

        return AsyncStream { continuation in
            let work = Task.detached {
                defer { continuation.finish() }
                guard file != nil ? true : await AudioCapture.requestPermission() else {
                    continuation.yield(.notice(.micDenied))
                    return
                }

                var limit: (code: String, resetsAt: Date?)?
                var cloudProblem: String?
                if wantsCloud {
                    do {
                        let socket = try await api.interpretSocket()
                        switch await CloudStream.run(socket: socket, pair: pair, mode: mode, tone: tone, engine: engineName, hints: hints, audio: audio, file: file, into: continuation) {
                        case .finished: return
                        case .unavailable(let why): cloudProblem = why
                        case .limited(let code, let resetsAt): limit = (code, resetsAt)
                        }
                    } catch {
                        cloudProblem = error.localizedDescription
                    }
                    if Task.isCancelled { return }
                }

                // Working out an unknown language needs the cloud.
                if pair.target.isAuto {
                    if let limit {
                        continuation.yield(.notice(.limit(code: limit.code, resetsAt: limit.resetsAt)))
                    } else {
                        continuation.yield(.notice(.unsupported("Auto-detect needs Oris cloud. \(cloudProblem ?? "Choose their language to carry on with the iPhone’s own models.")")))
                    }
                    return
                }

                switch await OnDeviceStream.support(for: pair, mode: mode) {
                case .ready:
                    if limit != nil { continuation.yield(.notice(.usage(remaining: 0))) }
                    await OnDeviceStream.run(pair: pair, mode: mode, audio: audio, file: file, heard: heard, into: continuation)
                case .needsDownload:
                    continuation.yield(.notice(.needsDownload))
                case .unsupported:
                    if let limit {
                        continuation.yield(.notice(.limit(code: limit.code, resetsAt: limit.resetsAt)))
                    } else if let cloudProblem {
                        continuation.yield(.notice(.failed("\(cloudProblem) \(pair.source.name) and \(pair.target.name) need Oris cloud, so check your connection and try again.")))
                    } else {
                        continuation.yield(.notice(.unsupported("\(pair.source.name) and \(pair.target.name) aren’t available on this iPhone without Oris cloud.")))
                    }
                }
            }
            continuation.onTermination = { _ in
                work.cancel()
                audio.stop()
            }
        }
    }

    /// Testing: `-OrisAudioFile <path>` plays a sound file as the microphone.
    private static var testFile: URL? {
        #if DEBUG
        let arguments = ProcessInfo.processInfo.arguments
        if let index = arguments.firstIndex(of: "-OrisAudioFile"), arguments.indices.contains(index + 1) {
            return URL(fileURLWithPath: arguments[index + 1])
        }
        #endif
        return nil
    }
}
