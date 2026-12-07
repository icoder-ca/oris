import AuthenticationServices
import SwiftUI

// The small sheets that open from Profile: sign in, help and feedback,
// Oris for business, and inviting a friend.

/// A sheet's frame: icon, a light title, a line of explanation, then content.
private struct SheetFrame<Content: View>: View {
    let symbol: String
    let title: String
    let detail: String
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Image(systemName: symbol)
                .font(.system(size: 30, weight: .light))
                .foregroundStyle(OrisTheme.ink)
            Text(title)
                .font(.orisDisplay(.title, weight: .light))
                .foregroundStyle(OrisTheme.ink)
                .fixedSize(horizontal: false, vertical: true)
            Text(detail)
                .font(.orisLabel(.body, weight: .regular))
                .foregroundStyle(OrisTheme.graphite)
                .fixedSize(horizontal: false, vertical: true)
            content
        }
        .padding(24)
        .padding(.top, 10)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .presentationDragIndicator(.visible)
    }
}

private struct InkButton: View {
    let title: String
    var busy = false
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack {
                if busy {
                    ProgressView().tint(OrisTheme.onInk)
                } else {
                    Text(title).font(.orisLabel(.body, weight: .bold))
                }
            }
            .foregroundStyle(OrisTheme.onInk)
            .frame(maxWidth: .infinity)
            .frame(height: 52)
            .background(OrisTheme.ink, in: .capsule)
        }
        .buttonStyle(PressScaleStyle())
        .disabled(busy)
    }
}

private struct FieldStyle: ViewModifier {
    func body(content: Content) -> some View {
        content
            .font(.orisLabel(.body, weight: .regular))
            .padding(14)
            .background(OrisTheme.tile, in: .rect(cornerRadius: 16, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(OrisTheme.hairline))
    }
}

// MARK: - Sign in

struct SignInSheet: View {
    @Environment(Account.self) private var account
    @Environment(\.colorScheme) private var scheme
    @Environment(\.dismiss) private var dismiss
    @State private var problem: String?

    var body: some View {
        SheetFrame(
            symbol: "person.crop.circle.badge.checkmark",
            title: "Keep your conversations",
            detail: account.isConnected
                ? "Sign in and your saved sessions, minutes and Premium follow you to a new iPhone. Oris only gets your name and an email address, which Apple can hide."
                : "Accounts aren’t switched on in this build yet. Everything you save stays on this iPhone."
        ) {
            Spacer(minLength: 0)
            if let problem {
                Text(problem)
                    .font(.orisLabel(.footnote, weight: .regular))
                    .foregroundStyle(.red)
            }
            if account.isConnected {
                SignInWithAppleButton(.signIn) { request in
                    account.prepare(request)
                } onCompletion: { result in
                    Task {
                        do {
                            try await account.finishAppleSignIn(result)
                            dismiss()
                        } catch let error as ASAuthorizationError where error.code == .canceled {
                            // Closed Apple's sheet: nothing to say.
                        } catch {
                            problem = error.localizedDescription
                        }
                    }
                }
                .signInWithAppleButtonStyle(scheme == .dark ? .white : .black)
                .frame(height: 52)
                .clipShape(.capsule)
                .disabled(account.isWorking)
            }
        }
        .presentationDetents([.height(account.isConnected ? 400 : 300)])
    }
}

// MARK: - Help, feedback, business

struct FeedbackSheet: View {
    enum Kind {
        case help, business

        var symbol: String { self == .help ? "questionmark.bubble" : "building.2" }
        var title: String { self == .help ? "How can we help?" : "Oris for your team" }
        var detail: String {
            self == .help
                ? "Tell us what went wrong or what you’d love Oris to do. A person reads every message."
                : "Front desks, clinics, sales teams and crews use Oris to serve people in their own language. Tell us about your team and we’ll set you up with shared minutes and one bill."
        }
        var placeholder: String { self == .help ? "Your message" : "Your company, team size and languages" }
        var context: String { self == .help ? "help" : "business" }
    }

    let kind: Kind
    @Environment(Account.self) private var account
    @Environment(\.dismiss) private var dismiss
    @State private var message = ""
    @State private var email = ""
    @State private var sending = false
    @State private var sent = false
    @State private var problem: String?

    private var canSend: Bool {
        message.trimmingCharacters(in: .whitespacesAndNewlines).count >= 5 && (kind == .help || email.contains("@"))
    }

    var body: some View {
        SheetFrame(symbol: sent ? "checkmark.circle" : kind.symbol, title: sent ? "Sent. Thank you." : kind.title, detail: sent ? "We’ll reply by email if you left one." : kind.detail) {
            if !sent {
                TextField(kind.placeholder, text: $message, axis: .vertical)
                    .lineLimit(4...8)
                    .modifier(FieldStyle())
                TextField(kind == .help ? "Email for a reply (optional)" : "Work email", text: $email)
                    .textContentType(.emailAddress)
                    .keyboardType(.emailAddress)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .modifier(FieldStyle())
                if let problem {
                    Text(problem)
                        .font(.orisLabel(.footnote, weight: .regular))
                        .foregroundStyle(.red)
                }
                Spacer(minLength: 0)
                InkButton(title: "Send", busy: sending) { send() }
                    .opacity(canSend ? 1 : 0.4)
                    .disabled(!canSend)
            } else {
                Spacer(minLength: 0)
                InkButton(title: "Done") { dismiss() }
            }
        }
        .presentationDetents([.large])
    }

    private func send() {
        guard account.isConnected else {
            problem = "Messages aren’t switched on in this build yet."
            return
        }
        sending = true
        problem = nil
        Task {
            defer { sending = false }
            do {
                try await account.sendFeedback(message, email: email, context: "\(kind.context) · iOS \(AppConfig.appVersion)")
                withAnimation(.smooth) { sent = true }
            } catch {
                problem = error.localizedDescription
            }
        }
    }
}

// MARK: - Invite

struct InviteSheet: View {
    @Environment(Account.self) private var account
    @State private var code = ""
    @State private var claiming = false
    @State private var result: String?
    @State private var problem: String?

    private var minutesEach: Int { (account.referral?.bonusSecondsEach ?? 1800) / 60 }

    var body: some View {
        SheetFrame(
            symbol: "gift",
            title: "Give \(minutesEach) minutes, get \(minutesEach)",
            detail: "When a friend enters your code in their first two weeks, you both get \(minutesEach) extra minutes of Oris cloud. They never expire."
        ) {
            if let mine = account.referral?.code {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("YOUR CODE")
                            .font(.oris(11, weight: .bold, relativeTo: .caption2))
                            .tracking(1.6)
                            .foregroundStyle(.secondary)
                        Text(verbatim: mine)
                            .font(.oris(24, weight: .bold, relativeTo: .title2))
                            .monospaced()
                            .foregroundStyle(OrisTheme.ink)
                            .textSelection(.enabled)
                    }
                    Spacer()
                    ShareLink(item: "Try Oris, the live interpreter in your pocket. Use my code \(mine) for \(minutesEach) extra free minutes.") {
                        Image(systemName: "square.and.arrow.up")
                            .font(.system(size: 17, weight: .semibold))
                            .foregroundStyle(OrisTheme.ink)
                            .frame(width: 46, height: 46)
                            .glassEffect(.regular.interactive(), in: .circle)
                    }
                }
                .padding(16)
                .orisTile(radius: 20)

                if let claimed = account.referral?.claimed, claimed > 0 {
                    Text("\(claimed) \(claimed == 1 ? "friend has" : "friends have") joined with your code.")
                        .font(.orisLabel(.footnote, weight: .regular))
                        .foregroundStyle(.secondary)
                }
            } else {
                Text(account.isConnected ? "Your code appears here once Oris is online." : "Invites aren’t switched on in this build yet.")
                    .font(.orisLabel(.footnote, weight: .regular))
                    .foregroundStyle(.secondary)
            }

            if account.referral?.canClaim ?? false {
                HStack(spacing: 10) {
                    TextField("Have a friend’s code?", text: $code)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                        .modifier(FieldStyle())
                    Button {
                        claim()
                    } label: {
                        Text("Apply")
                            .font(.orisLabel(.body, weight: .bold))
                            .foregroundStyle(OrisTheme.onInk)
                            .padding(.horizontal, 18)
                            .frame(height: 50)
                            .background(OrisTheme.ink, in: .capsule)
                    }
                    .buttonStyle(PressScaleStyle())
                    .disabled(code.count < 4 || claiming)
                    .opacity(code.count < 4 ? 0.4 : 1)
                }
            }
            if let result {
                Text(result)
                    .font(.orisLabel(.footnote, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
            }
            if let problem {
                Text(problem)
                    .font(.orisLabel(.footnote, weight: .regular))
                    .foregroundStyle(.red)
            }
        }
        .presentationDetents([.height(520)])
        .task { await account.refresh() }
    }

    private func claim() {
        claiming = true
        problem = nil
        Task {
            defer { claiming = false }
            do {
                let seconds = try await account.claim(code: code)
                withAnimation(.smooth) { result = "\(seconds / 60) minutes added. Enjoy." }
                code = ""
            } catch {
                problem = error.localizedDescription
            }
        }
    }
}
