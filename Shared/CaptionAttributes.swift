import ActivityKit
import Foundation

/// What the lock screen and Dynamic Island show while Oris is interpreting:
/// the latest sentence, in both languages.
nonisolated struct CaptionAttributes: ActivityAttributes {
    nonisolated struct ContentState: Codable, Hashable, Sendable {
        /// What was said.
        var source: String
        /// What it means in the other language.
        var translation: String
        /// Flag of the language being spoken.
        var fromFlag: String
        /// Flag of the language it was translated into.
        var toFlag: String
        var isFinal: Bool
    }

    /// e.g. "English ⇄ Spanish".
    var pair: String
    var startedAt: Date
}
