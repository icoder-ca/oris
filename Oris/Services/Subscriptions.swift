import Foundation
import StoreKit
import AudioToolbox
#if DEBUG && targetEnvironment(simulator)
import StoreKitTest
#endif

// MARK: - Products

/// App Store product identifiers. These must match App Store Connect (and
/// `Oris.storekit`, which stands in for it while running from Xcode).
enum OrisProduct {
    static let annual = "com.xectalabs.oris.premium.annual"
    static let monthly = "com.xectalabs.oris.premium.monthly"
    static let trip = "com.xectalabs.oris.premium.trip"

    static func id(forPlan plan: String) -> String {
        switch plan {
        case "monthly": monthly
        case "trip": trip
        default: annual
        }
    }

    static let all = [annual, monthly, trip]
}

// MARK: - Store

/// Oris Premium through Apple In-App Purchase (StoreKit 2). Apple handles
/// the sheet, Face ID, billing, renewals and refunds; we keep track of what
/// the user is entitled to and tell our server about it.
@Observable
final class SubscriptionStore {
    enum PurchaseOutcome { case purchased, pending, cancelled }

    private(set) var products: [String: Product] = [:]
    private(set) var activeProductID: String?
    private(set) var isPurchasing = false
    var lastError: String?

    var isPremium: Bool { activeProductID != nil }

    /// Set once the account exists (the composition root does this).
    @ObservationIgnored var backend: any SubscriptionBackend
    /// The Oris user id, sent to the App Store with each purchase
    /// (appAccountToken) so the server can tie it to the user.
    @ObservationIgnored var accountTokenProvider: () -> UUID? = { nil }
    private var updates: Task<Void, Never>?

    /// Used until the server has given this install a user id.
    private let fallbackToken: UUID = {
        let key = "oris.accountToken"
        if let saved = UserDefaults.standard.string(forKey: key), let id = UUID(uuidString: saved) { return id }
        let id = UUID()
        UserDefaults.standard.set(id.uuidString, forKey: key)
        return id
    }()

    private var accountToken: UUID { accountTokenProvider() ?? fallbackToken }

    #if DEBUG && targetEnvironment(simulator)
    /// Simulator runs outside Xcode: point ORIS_STOREKIT at Oris.storekit to
    /// get Apple's real purchase sheet against the local test store.
    private var testSession: SKTestSession?
    #endif

    init(backend: any SubscriptionBackend = OfflineSubscriptionBackend()) {
        self.backend = backend
        #if DEBUG && targetEnvironment(simulator)
        if let path = ProcessInfo.processInfo.environment["ORIS_STOREKIT"],
           let session = try? SKTestSession(contentsOf: URL(fileURLWithPath: path)) {
            session.disableDialogs = false
            session.clearTransactions()
            testSession = session
        }
        #endif
        updates = Task { [weak self] in
            // Renewals, refunds, Ask to Buy approvals and purchases made on
            // other devices all arrive here.
            for await result in Transaction.updates {
                await self?.handle(result)
            }
        }
        Task { await load() }
    }

    func load() async {
        do {
            let found = try await Product.products(for: OrisProduct.all)
            products = Dictionary(uniqueKeysWithValues: found.map { ($0.id, $0) })
        } catch {
            lastError = error.localizedDescription
        }
        await refreshEntitlements()
    }

    func product(forPlan plan: String) -> Product? { products[OrisProduct.id(forPlan: plan)] }

    /// Shows Apple's purchase sheet for the plan.
    @discardableResult
    func purchase(plan: String) async -> PurchaseOutcome {
        lastError = nil
        if products.isEmpty { await load() }
        guard let product = product(forPlan: plan) else {
            lastError = "The App Store didn’t return this plan. Run from Xcode with Oris.storekit, or add the products in App Store Connect."
            return .cancelled
        }
        isPurchasing = true
        defer { isPurchasing = false }
        do {
            switch try await product.purchase(options: [.appAccountToken(accountToken)]) {
            case .success(let verification):
                await handle(verification)
                return .purchased
            case .pending:
                return .pending // Ask to Buy, or a payment that needs attention.
            case .userCancelled:
                return .cancelled
            @unknown default:
                return .cancelled
            }
        } catch {
            lastError = error.localizedDescription
            return .cancelled
        }
    }

    /// Restore: sync with the App Store, then re-read entitlements.
    func restore() async {
        do {
            try await AppStore.sync()
        } catch {
            lastError = error.localizedDescription
        }
        await refreshEntitlements()
        var signed: [String] = []
        for await result in Transaction.currentEntitlements {
            if case .verified = result { signed.append(result.jwsRepresentation) }
        }
        await backend.restore(signedTransactions: signed)
    }

    func refreshEntitlements() async {
        var active: String?
        for await result in Transaction.currentEntitlements {
            guard case .verified(let transaction) = result,
                  OrisProduct.all.contains(transaction.productID),
                  transaction.revocationDate == nil else { continue }
            active = transaction.productID
        }
        activeProductID = active
    }

    private func handle(_ result: VerificationResult<Transaction>) async {
        guard case .verified(let transaction) = result else {
            lastError = "The App Store couldn’t verify this purchase."
            return
        }
        // The signed JWS goes to our server, which checks it with Apple and
        // grants the minutes.
        await backend.verify(signedTransaction: result.jwsRepresentation)
        await transaction.finish()
        await refreshEntitlements()
    }
}

// MARK: - Backend

/// What the Oris server does for subscriptions (backend/PROTOCOL.md). Apple
/// is the source of truth for billing; the server owns minutes and the user
/// record. Renewals, expiry and refunds reach the server directly from
/// Apple (App Store Server Notifications), not through the app.
protocol SubscriptionBackend: Sendable {
    func verify(signedTransaction: String) async
    func restore(signedTransactions: [String]) async
}

/// Builds with no server: purchases still work, entitlement is read from
/// the App Store on the device.
struct OfflineSubscriptionBackend: SubscriptionBackend {
    func verify(signedTransaction: String) async {}
    func restore(signedTransactions: [String]) async {}
}

// MARK: - Sound

enum SlideSound {
    /// The system's own lock click (lock.caf, played by the OS rather than
    /// copied into the app).
    static func unlock() {
        AudioServicesPlaySystemSound(1100)
    }
}
