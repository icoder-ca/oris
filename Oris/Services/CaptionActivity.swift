@preconcurrency import ActivityKit
import Foundation

/// Keeps the lock screen and Dynamic Island captions in step with the
/// conversation. Starts with listening, ends with it.
final class CaptionActivity {
    private var activity: Activity<CaptionAttributes>?
    private var lastSent = Date.distantPast
    private var pending: Task<Void, Never>?

    func start(pair: LanguagePair) {
        end()
        guard ActivityAuthorizationInfo().areActivitiesEnabled else { return }
        let attributes = CaptionAttributes(pair: "\(pair.source.name) ⇄ \(pair.target.name)", startedAt: .now)
        let state = CaptionAttributes.ContentState(source: "", translation: "", fromFlag: pair.source.flag, toFlag: pair.target.flag, isFinal: false)
        activity = try? Activity.request(attributes: attributes, content: .init(state: state, staleDate: nil))
    }

    /// Show a turn. Updates are spaced out so the system doesn't throttle
    /// them; the newest always wins, and a finished sentence goes at once.
    func show(_ turn: Turn) {
        guard let activity else { return }
        let state = CaptionAttributes.ContentState(
            source: String(turn.source.suffix(160)), translation: String(turn.translation.suffix(220)),
            fromFlag: turn.from.flag, toFlag: turn.to.flag, isFinal: turn.isFinal
        )
        pending?.cancel()
        let wait = turn.isFinal ? 0 : max(0, 0.8 - Date.now.timeIntervalSince(lastSent))
        // Activity is safe to use from any task; the SDK doesn't mark it so.
        nonisolated(unsafe) let live = activity
        pending = Task {
            if wait > 0 { try? await Task.sleep(for: .seconds(wait)) }
            guard !Task.isCancelled else { return }
            lastSent = .now
            await live.update(.init(state: state, staleDate: nil))
        }
    }

    func end() {
        pending?.cancel()
        guard let activity else { return }
        self.activity = nil
        nonisolated(unsafe) let ending = activity
        Task { await ending.end(nil, dismissalPolicy: .immediate) }
    }
}
