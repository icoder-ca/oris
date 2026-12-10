import Foundation
import MediaPlayer
import ShazamKit

/// A song Oris knows is playing, and where in it we are.
nonisolated struct SongInfo: Equatable, Sendable {
    enum Origin: Sendable { case appleMusic, heard }

    var title: String
    var artist: String
    var album: String?
    var duration: TimeInterval?
    var artwork: URL?
    var origin: Origin
    /// The position in the song at `stamp`.
    var position: TimeInterval
    var stamp: Date
    var isPlaying = true

    /// Where the song is right now.
    func position(at date: Date) -> TimeInterval {
        isPlaying ? position + date.timeIntervalSince(stamp) : position
    }

    func isSameSong(as other: SongInfo) -> Bool {
        title.caseInsensitiveCompare(other.title) == .orderedSame && artist.caseInsensitiveCompare(other.artist) == .orderedSame
    }
}

/// What is playing in Apple Music on this iPhone. The system only shares
/// that for Apple's own Music app; no other player offers it.
@Observable
final class AppleMusicWatcher {
    private(set) var song: SongInfo?
    private(set) var denied = false
    private let player = MPMusicPlayerController.systemMusicPlayer
    private var tokens: [NSObjectProtocol] = []

    func start() async {
        let status = await MPMediaLibrary.requestAuthorization()
        guard status == .authorized else {
            denied = true
            return
        }
        denied = false
        guard tokens.isEmpty else { return read() }
        player.beginGeneratingPlaybackNotifications()
        for name in [Notification.Name.MPMusicPlayerControllerNowPlayingItemDidChange, .MPMusicPlayerControllerPlaybackStateDidChange] {
            tokens.append(NotificationCenter.default.addObserver(forName: name, object: player, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.read() }
            })
        }
        read()
    }

    func stop() {
        guard !tokens.isEmpty else { return }
        tokens.forEach(NotificationCenter.default.removeObserver)
        tokens = []
        player.endGeneratingPlaybackNotifications()
        song = nil
    }

    /// Re-reads the playhead, so a scrub in Music is followed.
    func read() {
        guard let item = player.nowPlayingItem, let title = item.title, !title.isEmpty else {
            song = nil
            return
        }
        let time = player.currentPlaybackTime
        song = SongInfo(
            title: title,
            artist: item.artist ?? "",
            album: item.albumTitle,
            duration: item.playbackDuration > 0 ? item.playbackDuration : nil,
            artwork: nil,
            origin: .appleMusic,
            position: time.isFinite ? max(0, time) : 0,
            stamp: .now,
            isPlaying: player.playbackState == .playing
        )
    }
}

/// Names a song by ear, with Apple's Shazam. Works for anything audible:
/// Spotify, YouTube Music, a speaker in a café.
@Observable
final class SongListener {
    enum Outcome: Sendable { case found(SongInfo), noMatch, failed(String) }

    private(set) var isListening = false
    private var session: SHManagedSession?

    func identify() async -> Outcome {
        cancel()
        let session = SHManagedSession()
        self.session = session
        isListening = true
        defer {
            isListening = false
            if self.session === session { self.session = nil }
        }
        let result = await session.result()
        switch result {
        case .match(let match):
            guard let item = match.mediaItems.first, let title = item.title else { return .noMatch }
            return .found(SongInfo(
                title: title,
                artist: item.artist ?? "",
                album: nil,
                duration: nil,
                artwork: item.artworkURL,
                origin: .heard,
                position: max(0, item.predictedCurrentMatchOffset),
                stamp: .now
            ))
        case .noMatch:
            return .noMatch
        case .error(let error, _):
            return .failed(error.localizedDescription)
        }
    }

    func cancel() {
        session?.cancel()
        session = nil
        isListening = false
    }
}
