import Foundation

/// The legal pages, in one place.
enum OrisLinks {
    /// Apple's standard agreement for App Store apps.
    static let terms = URL(string: "https://www.apple.com/legal/internet-services/itunes/dev/stdeula/")!
    /// Our own pages, served by the Oris server.
    static let privacy = URL(string: "https://oris-api.fly.dev/privacy")!
    static let support = URL(string: "https://oris-api.fly.dev/support")!

    /// Oris on the App Store.
    static let appStoreID = "6844810831"
}
