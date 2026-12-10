import DeviceCheck
import Foundation
import Security

// The Oris server (see backend/PROTOCOL.md). The app talks to nothing else:
// sign-in, minutes, subscriptions, saved sessions and the live interpreting
// stream all go through here.

// MARK: - Config

nonisolated enum AppConfig {
    /// Where the Oris server lives. Empty means "not connected in this
    /// build": the app then runs on-device only and never calls out.
    static let apiBase: URL? = {
        #if DEBUG
        if let override = ProcessInfo.processInfo.environment["ORIS_API_BASE"], let url = URL(string: override) { return url }
        #endif
        guard let raw = Bundle.main.object(forInfoDictionaryKey: "OrisAPIBase") as? String,
              !raw.isEmpty, let url = URL(string: raw), url.host != nil else { return nil }
        return url
    }()

    static let appVersion = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "0"
}

// MARK: - Wire types

nonisolated struct APIUser: Codable, Sendable, Equatable {
    let id: String
    let isAnonymous: Bool
    var email: String?
    var name: String?
}

nonisolated struct APIPlan: Codable, Sendable, Equatable {
    let id: String
    var productId: String?
    var renewsAt: Date?
    var expiresAt: Date?
    var status: String?

    var isPaid: Bool { id != "free" }
}

nonisolated struct APIUsage: Codable, Sendable, Equatable {
    let remainingSeconds: Int
    let allowanceSeconds: Int
    var period: String?
    var resetsAt: Date?
    var dailyRemainingSeconds: Int?
    var welcomeRemainingSeconds: Int?
    var bonusRemainingSeconds: Int?
    var usedTodaySeconds: Int?
    /// welcome (the one-time minutes), daily or plan.
    var phase: String?
    /// Why nothing is left: welcome_used, daily_limit or plan_limit.
    var limitCode: String?
}

nonisolated struct APIReferral: Codable, Sendable, Equatable {
    let code: String
    var claimed: Int?
    var bonusSecondsEach: Int?
    var canClaim: Bool?
}

nonisolated struct APIMe: Codable, Sendable {
    let user: APIUser
    let plan: APIPlan
    let usage: APIUsage
    var referral: APIReferral?
    /// The server hasn’t been able to confirm this is a real iPhone yet.
    var needsDeviceCheck: Bool?
}

nonisolated struct APIDeviceCheck: Codable, Sendable {
    let usage: APIUsage
}

nonisolated struct APIAuth: Codable, Sendable {
    let accessToken: String
    let refreshToken: String
    let expiresIn: Int
    let user: APIUser
}

nonisolated struct APIPlanUsage: Codable, Sendable {
    let plan: APIPlan
    let usage: APIUsage
}

nonisolated struct APIClaim: Codable, Sendable {
    let bonusSeconds: Int
    let usage: APIUsage
}

/// What a promo code gave: bonus time, a plan for some days, or both.
nonisolated struct APIPromo: Codable, Sendable {
    let bonusSeconds: Int
    var plan: String?
    var planDays: Int?
    let currentPlan: APIPlan
    let usage: APIUsage
}

/// A song's lyrics, line by line, with each line translated.
nonisolated struct APISong: Codable, Sendable {
    nonisolated struct Line: Codable, Sendable, Hashable {
        /// Seconds into the song; nil when the lyrics carry no timing.
        var at: Double?
        let text: String
        var translation: String?
    }

    let found: Bool
    let synced: Bool
    var sourceLanguage: String?
    let lines: [Line]
    let chargedSeconds: Int
    let usage: APIUsage
}

nonisolated struct APIClarify: Codable, Sendable {
    let text: String
    var note: String?
    var freeRemaining: Int?
}

nonisolated struct APISessions: Codable, Sendable {
    let sessions: [SessionRecord]
}

nonisolated struct APIFailure: Error, LocalizedError, Sendable {
    let status: Int
    let code: String
    let message: String

    var errorDescription: String? { message }

    static let notConfigured = APIFailure(status: 0, code: "not_configured", message: "Oris cloud isn’t connected in this build.")
    static let offline = APIFailure(status: 0, code: "offline", message: "Can’t reach Oris right now. Check your connection.")
}

// MARK: - Client

final class OrisAPI {
    private let base: URL?
    private let session: URLSession
    private var tokens: Tokens?
    private var refreshing: Task<Tokens, Error>?

    private struct Tokens: Codable {
        var access: String
        var refresh: String
        var expiresAt: Date
    }

    private static let tokenKey = "oris.tokens"
    private static let installKey = "oris.installID"

    var isConfigured: Bool { base != nil }
    var hasSession: Bool { tokens != nil }

    /// Stable for this iPhone, kept in the Keychain so it survives a
    /// reinstall: the server uses it so free minutes can't be refilled by
    /// deleting the app.
    let installID: String

    init(base: URL? = AppConfig.apiBase) {
        self.base = base
        let configuration = URLSessionConfiguration.default
        configuration.timeoutIntervalForRequest = 15
        configuration.waitsForConnectivity = false
        session = URLSession(configuration: configuration)

        if let saved = Keychain.string(Self.installKey) {
            installID = saved
        } else {
            installID = UUID().uuidString.lowercased()
            Keychain.set(installID, for: Self.installKey)
        }
        if let data = Keychain.data(Self.tokenKey) {
            tokens = try? JSONDecoder().decode(Tokens.self, from: data)
        }
    }

    // MARK: Auth

    @discardableResult
    func signInDevice() async throws -> APIUser {
        let auth: APIAuth = try await send("POST", "/v1/auth/device", body: [
            "install_id": installID, "platform": "ios", "app_version": AppConfig.appVersion,
        ], authorized: false)
        store(auth)
        return auth.user
    }

    func signInWithApple(identityToken: String, nonce: String, name: String?, authorizationCode: String?) async throws -> APIUser {
        var body = ["identity_token": identityToken, "nonce": nonce, "install_id": installID]
        if let authorizationCode { body["authorization_code"] = authorizationCode }
        if let token = await Self.deviceToken() { body["device_token"] = token }
        if let name, !name.isEmpty { body["name"] = name }
        let auth: APIAuth = try await send("POST", "/v1/auth/apple", body: body, authorized: false)
        store(auth)
        return auth.user
    }

    /// Apple's word that this is a genuine iPhone running a genuine Oris. The
    /// server uses it to give the 30 free minutes once per device, through
    /// reinstalls, resets and new accounts. Nil on a simulator.
    private static func deviceToken() async -> String? {
        guard DCDevice.current.isSupported else { return nil }
        return try? await DCDevice.current.generateToken().base64EncodedString()
    }

    /// Answers the server's `needs_device_check`. Nil when there's nothing to send.
    func checkDevice() async throws -> APIUsage? {
        guard let token = await Self.deviceToken() else { return nil }
        let result: APIDeviceCheck = try await send("POST", "/v1/me/device", body: ["device_token": token])
        return result.usage
    }

    func signOut() async {
        _ = try? await sendVoid("POST", "/v1/auth/signout", body: ["refresh_token": tokens?.refresh ?? ""])
        clearTokens()
    }

    func clearTokens() {
        tokens = nil
        Keychain.remove(Self.tokenKey)
    }

    private func store(_ auth: APIAuth) {
        let next = Tokens(access: auth.accessToken, refresh: auth.refreshToken, expiresAt: Date.now.addingTimeInterval(TimeInterval(auth.expiresIn)))
        tokens = next
        if let data = try? JSONEncoder().encode(next) { Keychain.set(data, for: Self.tokenKey) }
    }

    /// A valid access token, signing the device in or refreshing as needed.
    func accessToken() async throws -> String {
        guard base != nil else { throw APIFailure.notConfigured }
        if let tokens, tokens.expiresAt.timeIntervalSinceNow > 60 { return tokens.access }
        if let refreshing { return try await refreshing.value.access }

        let task = Task { () throws -> Tokens in
            defer { refreshing = nil }
            if let current = tokens {
                do {
                    let auth: APIAuth = try await send("POST", "/v1/auth/refresh", body: ["refresh_token": current.refresh], authorized: false)
                    store(auth)
                    if let tokens { return tokens }
                } catch let failure as APIFailure where failure.status == 401 || failure.status == 400 {
                    clearTokens() // The session is gone; start again as this device.
                }
            }
            try await signInDevice()
            guard let tokens else { throw APIFailure.offline }
            return tokens
        }
        refreshing = task
        return try await task.value.access
    }

    // MARK: Account

    func me() async throws -> APIMe { try await send("GET", "/v1/me") }

    func deleteAccount(reason: String?, comment: String?) async throws {
        var body: [String: String] = [:]
        if let reason { body["reason"] = reason }
        if let comment, !comment.isEmpty { body["comment"] = String(comment.prefix(1000)) }
        try await sendVoid("POST", "/v1/me/delete", body: body)
        clearTokens()
    }

    func claimReferral(_ code: String) async throws -> APIClaim {
        try await send("POST", "/v1/referrals/claim", body: ["code": code])
    }

    func songLyrics(title: String, artist: String, album: String?, duration: Double?, target: String) async throws -> APISong {
        struct Body: Encodable {
            let title: String, artist: String, album: String?, durationSeconds: Double?, target: String
        }
        return try await send("POST", "/v1/songs/lyrics", body: Body(title: title, artist: artist, album: album, durationSeconds: duration, target: target))
    }

    /// Whether the server translates lyrics itself (it does when it has a
    /// language model, the same switch that turns on refine).
    func translatesSongs() async -> Bool {
        struct Config: Decodable {
            struct Features: Decodable { let refine: Bool }
            let features: Features?
        }
        let config: Config? = try? await send("GET", "/v1/config", authorized: false)
        return config?.features?.refine ?? false
    }

    func redeemPromo(_ code: String) async throws -> APIPromo {
        try await send("POST", "/v1/promo/redeem", body: ["code": code])
    }

    func sendFeedback(_ message: String, email: String?, context: String) async throws {
        var body = ["message": message, "context": context]
        if let email, !email.isEmpty { body["email"] = email }
        try await sendVoid("POST", "/v1/feedback", body: body)
    }

    // MARK: Clarify

    func clarify(action: String, turn: Turn, context: [Turn]) async throws -> APIClarify {
        struct Line: Encodable { let source: String; let translation: String }
        struct Body: Encodable {
            let action: String, source: String, translation: String, from: String, to: String
            let context: [Line]
        }
        return try await send("POST", "/v1/clarify", body: Body(
            action: action, source: String(turn.source.prefix(600)), translation: String(turn.translation.prefix(600)),
            from: turn.from.id, to: turn.to.id,
            context: context.suffix(6).map { Line(source: String($0.source.prefix(600)), translation: String($0.translation.prefix(600))) }
        ))
    }

    // MARK: Subscriptions

    func verifyPurchase(signedTransaction: String) async throws -> APIPlanUsage {
        try await send("POST", "/v1/subscriptions/verify", body: ["signed_transaction": signedTransaction])
    }

    func restorePurchases(signedTransactions: [String]) async throws -> APIPlanUsage {
        try await send("POST", "/v1/subscriptions/restore", body: ["signed_transactions": signedTransactions])
    }

    // MARK: Sessions

    func sessions() async throws -> [SessionRecord] {
        let result: APISessions = try await send("GET", "/v1/sessions")
        return result.sessions
    }

    func putSession(_ record: SessionRecord) async throws {
        try await sendVoid("PUT", "/v1/sessions/\(record.id.uuidString.lowercased())", body: record)
    }

    func deleteSession(_ id: UUID) async throws {
        try await sendVoid("DELETE", "/v1/sessions/\(id.uuidString.lowercased())")
    }

    // MARK: Live stream

    /// The interpreting WebSocket, already authorised. The caller resumes it.
    func interpretSocket() async throws -> URLSessionWebSocketTask {
        guard let base, var parts = URLComponents(url: base.appending(path: "/v1/interpret"), resolvingAgainstBaseURL: false) else {
            throw APIFailure.notConfigured
        }
        parts.scheme = parts.scheme == "http" ? "ws" : "wss"
        guard let url = parts.url else { throw APIFailure.notConfigured }
        var request = URLRequest(url: url)
        request.timeoutInterval = 10
        request.setValue("Bearer \(try await accessToken())", forHTTPHeaderField: "Authorization")
        return session.webSocketTask(with: request)
    }

    // MARK: Plumbing

    nonisolated static let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .custom { decoder in
            let text = try decoder.singleValueContainer().decode(String.self)
            if let date = try? Date(text, strategy: .iso8601) { return date }
            let fractional = Date.ISO8601FormatStyle(includingFractionalSeconds: true)
            if let date = try? Date(text, strategy: fractional) { return date }
            // Python's isoformat: microseconds and "+00:00".
            let trimmed = text.replacingOccurrences(of: #"\.\d+"#, with: "", options: .regularExpression)
            if let date = try? Date(trimmed, strategy: .iso8601) { return date }
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "Bad date \(text)"))
        }
        return decoder
    }()

    nonisolated static let encoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        encoder.dateEncodingStrategy = .iso8601
        return encoder
    }()

    private struct Envelope: Decodable {
        struct Detail: Decodable { let code: String; let message: String }
        let error: Detail
    }

    private struct Empty: Decodable {}

    private func sendVoid(_ method: String, _ path: String, body: (any Encodable)? = nil) async throws {
        let _: Empty? = try await perform(method, path, body: body, authorized: true, retried: false)
    }

    private func send<T: Decodable>(_ method: String, _ path: String, body: (any Encodable)? = nil, authorized: Bool = true) async throws -> T {
        guard let value: T = try await perform(method, path, body: body, authorized: authorized, retried: false) else {
            throw APIFailure(status: 0, code: "empty", message: "The server sent nothing back.")
        }
        return value
    }

    private func perform<T: Decodable>(_ method: String, _ path: String, body: (any Encodable)?, authorized: Bool, retried: Bool) async throws -> T? {
        guard let base else { throw APIFailure.notConfigured }
        var request = URLRequest(url: base.appending(path: path))
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            request.httpBody = try Self.encoder.encode(body)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        if authorized {
            request.setValue("Bearer \(try await accessToken())", forHTTPHeaderField: "Authorization")
        }

        let data: Data, response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw APIFailure.offline
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0

        if status == 401, authorized, !retried {
            // The access token was refused: get a fresh one and try once more.
            tokens?.expiresAt = .distantPast
            return try await perform(method, path, body: body, authorized: authorized, retried: true)
        }
        guard (200..<300).contains(status) else {
            if let envelope = try? Self.decoder.decode(Envelope.self, from: data) {
                throw APIFailure(status: status, code: envelope.error.code, message: envelope.error.message)
            }
            throw APIFailure(status: status, code: "http_\(status)", message: "Something went wrong (\(status)).")
        }
        if data.isEmpty || status == 204 { return nil }
        return try Self.decoder.decode(T.self, from: data)
    }
}

// MARK: - Keychain

nonisolated enum Keychain {
    private static let service = "com.xectalabs.oris"

    static func data(_ key: String) -> Data? {
        let query: [CFString: Any] = [
            kSecClass: kSecClassGenericPassword, kSecAttrService: service, kSecAttrAccount: key,
            kSecReturnData: true, kSecMatchLimit: kSecMatchLimitOne,
        ]
        var out: CFTypeRef?
        return SecItemCopyMatching(query as CFDictionary, &out) == errSecSuccess ? out as? Data : nil
    }

    static func string(_ key: String) -> String? {
        data(key).flatMap { String(data: $0, encoding: .utf8) }
    }

    static func set(_ value: Data, for key: String) {
        remove(key)
        let item: [CFString: Any] = [
            kSecClass: kSecClassGenericPassword, kSecAttrService: service, kSecAttrAccount: key,
            kSecValueData: value, kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlock,
        ]
        SecItemAdd(item as CFDictionary, nil)
    }

    static func set(_ value: String, for key: String) {
        set(Data(value.utf8), for: key)
    }

    static func remove(_ key: String) {
        let query: [CFString: Any] = [kSecClass: kSecClassGenericPassword, kSecAttrService: service, kSecAttrAccount: key]
        SecItemDelete(query as CFDictionary)
    }
}

// MARK: - Saved session on the wire and on disk

/// A saved conversation as stored and synced: languages by code.
nonisolated struct SessionRecord: Codable, Sendable, Identifiable {
    struct Line: Codable, Sendable {
        let id: UUID
        let speaker: String
        let from: String
        let to: String
        let source: String
        let translation: String
    }

    let id: UUID
    let source: String
    let target: String
    let startedAt: Date
    let seconds: Int
    let title: String
    let turns: [Line]

    init(_ session: Session) {
        id = session.id
        source = session.pair.source.id
        target = session.pair.target.id
        startedAt = session.startedAt
        seconds = session.seconds
        title = session.title
        turns = session.turns.map {
            Line(id: $0.id, speaker: $0.speaker.rawValue, from: $0.from.id, to: $0.to.id, source: $0.source, translation: $0.translation)
        }
    }

    var session: Session? {
        guard let source = Language.named(source), let target = Language.named(target) else { return nil }
        let lines = turns.compactMap { line -> Turn? in
            guard let from = Language.named(line.from), let to = Language.named(line.to) else { return nil }
            return Turn(id: line.id, speaker: Speaker(rawValue: line.speaker) ?? .you, from: from, to: to, source: line.source, translation: line.translation, isFinal: true)
        }
        return Session(id: id, pair: LanguagePair(source: source, target: target), startedAt: startedAt, seconds: seconds, turns: lines, title: title)
    }
}

extension Language {
    nonisolated static func named(_ id: String) -> Language? {
        catalog.first { $0.id == id }
    }
}
