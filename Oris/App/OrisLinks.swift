import Foundation

/// The legal pages, in one place.
enum OrisLinks {
    /// Apple's standard agreement for App Store apps.
    static let terms = URL(string: "https://www.apple.com/legal/internet-services/itunes/dev/stdeula/")!
    /// TODO before launch: oris.app isn't ours. Point this at our own page.
    static let privacy = URL(string: "https://oris.app/privacy")!

    /// Oris on the App Store.
    static let appStoreID = "6844810831"
}
