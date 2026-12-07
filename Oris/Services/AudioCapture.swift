@preconcurrency import AVFoundation
import Foundation

/// The microphone, as a stream of small 16 kHz mono chunks with a loudness
/// reading. Both engines drink from this: the cloud engine sends the bytes,
/// the on-device engine hands the buffers to Apple's recogniser.
nonisolated final class AudioCapture: @unchecked Sendable {
    struct Chunk: @unchecked Sendable {
        /// 16-bit, 16 kHz, mono.
        let buffer: AVAudioPCMBuffer
        /// 0...1, for the mic's glow.
        let level: Double

        var data: Data {
            guard let samples = buffer.int16ChannelData else { return Data() }
            return Data(bytes: samples[0], count: Int(buffer.frameLength) * MemoryLayout<Int16>.size)
        }
    }

    enum Failure: Error { case noInput, denied }

    static let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000, channels: 1, interleaved: true)!

    private let engine = AVAudioEngine()
    private let lock = NSLock()
    private var continuation: AsyncStream<Chunk>.Continuation?
    private var muted = false
    private var fileTask: Task<Void, Never>?
    private var observer: (any NSObjectProtocol)?

    /// While Oris is reading a translation aloud the mic hears silence, so
    /// it never translates its own voice.
    var isMuted: Bool {
        get { lock.withLock { muted } }
        set { lock.withLock { muted = newValue } }
    }

    static func requestPermission() async -> Bool {
        await AVAudioApplication.requestRecordPermission()
    }

    /// Starts the mic (or, for testing, plays a sound file as if it were
    /// the mic). The stream ends when `stop()` is called or audio is
    /// interrupted, e.g. by a phone call.
    func start(playing file: URL? = nil) throws -> AsyncStream<Chunk> {
        stop()
        let (stream, continuation) = AsyncStream<Chunk>.makeStream(bufferingPolicy: .bufferingNewest(100))
        lock.withLock { self.continuation = continuation }

        if let file {
            try startFile(file, into: continuation)
            return stream
        }

        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetoothHFP])
        try session.setPreferredIOBufferDuration(0.02)
        try session.setActive(true)

        let input = engine.inputNode
        let native = input.outputFormat(forBus: 0)
        guard native.sampleRate > 0, native.channelCount > 0, let converter = AVAudioConverter(from: native, to: Self.format) else {
            throw Failure.noInput
        }
        let ratio = Self.format.sampleRate / native.sampleRate

        input.removeTap(onBus: 0)
        input.installTap(onBus: 0, bufferSize: 4096, format: native) { [weak self] buffer, _ in
            guard let self else { return }
            let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 32
            guard let out = AVAudioPCMBuffer(pcmFormat: Self.format, frameCapacity: capacity) else { return }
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
            guard error == nil, out.frameLength > 0 else { return }
            self.emit(out)
        }
        engine.prepare()
        try engine.start()

        observer = NotificationCenter.default.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: nil) { [weak self] note in
            let began = (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt) == AVAudioSession.InterruptionType.began.rawValue
            if began { self?.stop() }
        }
        return stream
    }

    func stop() {
        fileTask?.cancel()
        fileTask = nil
        if let observer { NotificationCenter.default.removeObserver(observer) }
        observer = nil
        if engine.isRunning {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
        let finishing = lock.withLock { () -> AsyncStream<Chunk>.Continuation? in
            defer { continuation = nil }
            return continuation
        }
        finishing?.finish()
    }

    private func emit(_ buffer: AVAudioPCMBuffer) {
        guard let samples = buffer.int16ChannelData?[0] else { return }
        let count = Int(buffer.frameLength)
        let (silenced, sink) = lock.withLock { (muted, continuation) }
        if silenced {
            for i in 0..<count { samples[i] = 0 }
        }
        var sum = 0.0
        for i in 0..<count {
            let value = Double(samples[i]) / 32768
            sum += value * value
        }
        let rms = count > 0 ? (sum / Double(count)).squareRoot() : 0
        // Speech sits around -40...-10 dBFS; spread that across 0...1.
        let decibels = 20 * log10(max(rms, 0.000_01))
        let level = min(1, max(0, (decibels + 50) / 40))
        sink?.yield(Chunk(buffer: buffer, level: level))
    }

    /// Testing: read a sound file and deliver it at the speed of speech,
    /// then stay silent, exactly as a mic in a quiet room would.
    private func startFile(_ url: URL, into continuation: AsyncStream<Chunk>.Continuation) throws {
        let file = try AVAudioFile(forReading: url)
        guard let converter = AVAudioConverter(from: file.processingFormat, to: Self.format),
              let source = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length)) else {
            throw Failure.noInput
        }
        try file.read(into: source)
        let capacity = AVAudioFrameCount(Double(source.frameLength) * Self.format.sampleRate / file.processingFormat.sampleRate) + 1024
        guard let whole = AVAudioPCMBuffer(pcmFormat: Self.format, frameCapacity: capacity) else { throw Failure.noInput }
        var fed = false
        var error: NSError?
        converter.convert(to: whole, error: &error) { _, status in
            if fed {
                status.pointee = .endOfStream
                return nil
            }
            fed = true
            status.pointee = .haveData
            return source
        }
        if let error { throw error }

        let step = 1600 // 100 ms
        let total = Int(whole.frameLength)
        let all = UnsafeBufferPointer(start: whole.int16ChannelData?[0], count: total)
        let samples = Array(all)

        fileTask = Task { [weak self] in
            var position = 0
            while !Task.isCancelled {
                guard let chunk = AVAudioPCMBuffer(pcmFormat: Self.format, frameCapacity: AVAudioFrameCount(step)),
                      let out = chunk.int16ChannelData?[0] else { return }
                chunk.frameLength = AVAudioFrameCount(step)
                for i in 0..<step {
                    out[i] = position + i < total ? samples[position + i] : 0
                }
                position += step
                self?.emit(chunk)
                try? await Task.sleep(for: .milliseconds(100))
            }
        }
    }
}
