import AuthenticationServices
import CryptoKit
import Foundation
import Observation

/// Who is using Oris and what they're entitled to. Sign in with Apple is the
/// only way in, and the account follows them from iPhone to iPhone.
@Observable
final class Account {
    private(set) var user: APIUser?
    private(set) var plan = APIPlan(id: "free")
    private(set) var referral: APIReferral?
    private(set) var isWorking = false

    let api: OrisAPI
    let usage: UsageMeter
    let sessions: SessionStore

    /// False in builds with no server address: the app is on-device only.
    var isConnected: Bool { api.isConfigured }
    var isSignedIn: Bool { user.map { !$0.isAnonymous } ?? false }

    /// Remembered between launches so a signed-in person who opens Oris
    /// offline isn't asked to sign in again.
    private(set) var rememberedSignIn = UserDefaults.standard.bool(forKey: Account.signedInKey) {
        didSet { UserDefaults.standard.set(rememberedSignIn, forKey: Account.signedInKey) }
    }
    private static let signedInKey = "oris.signedInWithApple"
    private static let lastUserKey = "oris.lastUserID"

    /// Nobody is signed in. They can look around; using anything takes an account.
    var needsSignIn: Bool { isConnected && !isSignedIn && !rememberedSignIn && !Self.allowsGuest }
    var firstName: String? { user?.name?.split(separator: " ").first.map(String.init) }
    /// Passed to the App Store with each purchase so the server can tie it to this user.
    var purchaseToken: UUID? { user.flatMap { UUID(uuidString: $0.id) } }

    private var keepsTranscripts: Bool {
        UserDefaults.standard.object(forKey: "oris.keepTranscripts") as? Bool ?? true
    }

    init(api: OrisAPI, usage: UsageMeter, sessions: SessionStore) {
        self.api = api
        self.usage = usage
        self.sessions = sessions
        sessions.onSave = { [weak self] session in
            guard let self, isSignedIn, keepsTranscripts else { return }
            Task { try? await api.putSession(SessionRecord(session)) }
        }
        sessions.onRemove = { [weak self] session in
            guard let self, isSignedIn else { return }
            Task { try? await api.deleteSession(session.id) }
        }
    }

    /// Fetches plan and minutes. Safe to call often; quiet when offline.
    func refresh() async {
        // Nobody is signed in: they're looking around and there's nothing to ask.
        guard isConnected, api.hasSession || rememberedSignIn || Self.allowsGuest else { return }
        guard let me = try? await api.me() else { return }
        apply(me)
        if me.needsDeviceCheck == true, let checked = try? await api.checkDevice() {
            usage.apply(checked, plan: plan)
        }
    }

    /// Design work without signing in (-OrisSkipWelcome).
    private static let allowsGuest: Bool = {
        #if DEBUG
        ProcessInfo.processInfo.arguments.contains("-OrisSkipWelcome")
        #else
        false
        #endif
    }()

    private func apply(_ me: APIMe) {
        user = me.user
        rememberedSignIn = !me.user.isAnonymous
        plan = me.plan
        referral = me.referral
        usage.apply(me.usage, plan: me.plan)
    }

    func apply(_ result: APIPlanUsage) {
        plan = result.plan
        usage.apply(result.usage, plan: result.plan)
    }

    // MARK: Sign in with Apple

    private var rawNonce = ""

    /// Call from the Apple button's request handler.
    func prepare(_ request: ASAuthorizationAppleIDRequest) {
        rawNonce = UUID().uuidString + UUID().uuidString
        request.requestedScopes = [.fullName, .email]
        request.nonce = SHA256.hash(data: Data(rawNonce.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// Call from the Apple button's completion handler.
    func finishAppleSignIn(_ result: Result<ASAuthorization, any Error>) async throws {
        guard isConnected else { throw APIFailure.notConfigured }
        let authorization = try result.get()
        guard let credential = authorization.credential as? ASAuthorizationAppleIDCredential,
              let tokenData = credential.identityToken, let token = String(data: tokenData, encoding: .utf8) else {
            throw APIFailure(status: 0, code: "apple", message: "Apple didn’t return a sign-in token.")
        }
        let name = credential.fullName.map { PersonNameComponentsFormatter().string(from: $0) }
        isWorking = true
        defer { isWorking = false }
        let code = credential.authorizationCode.flatMap { String(data: $0, encoding: .utf8) }
        let signedIn = try await api.signInWithApple(identityToken: token, nonce: rawNonce, name: name, authorizationCode: code)
        // Conversations on this iPhone belong to whoever was signed in before.
        // Someone else signing in must not see them, or upload them as theirs.
        if let last = UserDefaults.standard.string(forKey: Self.lastUserKey), last != signedIn.id { sessions.removeAll() }
        UserDefaults.standard.set(signedIn.id, forKey: Self.lastUserKey)
        rememberedSignIn = true
        await refresh()
        await syncSessions()
    }

    /// Sessions made before signing in go up; sessions from other devices come down.
    private func syncSessions() async {
        guard isSignedIn, keepsTranscripts else { return }
        let remote = (try? await api.sessions()) ?? []
        let known = Set(remote.map(\.id))
        for session in sessions.sessions where !known.contains(session.id) {
            try? await api.putSession(SessionRecord(session))
        }
        sessions.merge(remote)
    }

    func signOut() async {
        isWorking = true
        defer { isWorking = false }
        await api.signOut()
        user = nil
        plan = APIPlan(id: "free")
        usage.reset()
        rememberedSignIn = false
    }

    /// Everything Oris holds about this person goes: on the server, at Apple,
    /// and on this iPhone. The reason is optional and isn't tied to them.
    func deleteAccount(reason: String?, comment: String?) async throws {
        isWorking = true
        defer { isWorking = false }
        try await api.deleteAccount(reason: reason, comment: comment)
        sessions.removeAll()
        UserDefaults.standard.removeObject(forKey: Vocabulary.key)
        CloudConsent.forget()
        UserDefaults.standard.removeObject(forKey: Self.lastUserKey)
        user = nil
        referral = nil
        plan = APIPlan(id: "free")
        usage.reset()
        rememberedSignIn = false
    }

    // MARK: Referrals and feedback

    /// Returns the bonus seconds granted.
    func claim(code: String) async throws -> Int {
        let result = try await api.claimReferral(code.trimmingCharacters(in: .whitespacesAndNewlines).uppercased())
        usage.apply(result.usage, plan: plan)
        await refresh()
        return result.bonusSeconds
    }

    /// Lyrics for a song with each line translated if the plan has that; never costs minutes.
    func lyrics(for song: SongInfo, into language: Language) async throws -> APISong {
        let result = try await api.songLyrics(title: song.title, artist: song.artist, album: song.album, duration: song.duration, target: language.id)
        usage.apply(result.usage, plan: plan)
        return result
    }

    func serverTranslatesSongs() async -> Bool { await api.translatesSongs() }

    /// Redeems a promo code with the server and takes on whatever it gave.
    func redeem(promo code: String) async throws -> APIPromo {
        let result = try await api.redeemPromo(code)
        plan = result.currentPlan
        usage.apply(result.usage, plan: result.currentPlan)
        return result
    }

    func sendFeedback(_ message: String, email: String?, context: String) async throws {
        try await api.sendFeedback(message, email: email, context: context)
    }
}

/// Tells the Oris server about App Store purchases, so minutes are granted
/// by the server, not by the phone.
struct LiveSubscriptionBackend: SubscriptionBackend {
    let account: Account

    func verify(signedTransaction: String) async {
        guard let result = try? await account.api.verifyPurchase(signedTransaction: signedTransaction) else { return }
        account.apply(result)
    }

    func restore(signedTransactions: [String]) async {
        guard let result = try? await account.api.restorePurchases(signedTransactions: signedTransactions) else { return }
        account.apply(result)
    }
}
