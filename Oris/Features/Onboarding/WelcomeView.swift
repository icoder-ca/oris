import AuthenticationServices
import SwiftUI

/// The front door: the tiger cub says hello in language after language over
/// a field of drifting greetings, then Sign in with Apple, the only way in.
/// Shown on every launch until the person has an account.
struct WelcomeView: View {
    @Environment(Account.self) private var account
    @State private var stage = 0
    @State private var apple = AppleSignIn()
    @State private var problem: String?

    private static let hellos: [(flag: String, text: String)] = [
        ("🇺🇸", "Hello!"), ("🇭🇰", "哈囉！"), ("🇮🇹", "Ciao!"), ("🇪🇸", "¡Hola!"),
        ("🇫🇷", "Bonjour !"), ("🇨🇳", "你好！"), ("🇹🇷", "Merhaba!"), ("🇩🇪", "Hallo!"),
    ]

    var body: some View {
        ZStack {
            Linen(dark: true).ignoresSafeArea()
            RadialGradient(
                colors: [OrisTheme.violet.opacity(0.38), OrisTheme.violet.opacity(0)],
                center: UnitPoint(x: 0.5, y: 0.3), startRadius: 0, endRadius: 330
            )
            .ignoresSafeArea()
            GreetingField()
                .opacity(stage >= 1 ? 1 : 0)

            VStack(spacing: 0) {
                HStack(spacing: 7) {
                    OrisMark(size: 18)
                    Text("ORIS")
                        .font(.oris(13, weight: .bold, relativeTo: .footnote))
                        .tracking(3)
                        .foregroundStyle(.white)
                }
                .padding(.top, 12)
                .opacity(stage >= 1 ? 1 : 0)

                Spacer(minLength: 8)

                VStack(spacing: 4) {
                    hello
                    TigerMascot(height: 190)
                }
                .opacity(stage >= 1 ? 1 : 0)
                .scaleEffect(stage >= 1 ? 1 : 0.8, anchor: .bottom)

                Spacer(minLength: 14)

                VStack(spacing: 10) {
                    Text("Speak freely.\nBe understood.")
                        .font(.oris(36, weight: .bold, relativeTo: .largeTitle))
                        .foregroundStyle(.white)
                        .multilineTextAlignment(.center)
                    Text("Oris interprets both sides of a conversation, live, in 54 languages.")
                        .font(.orisDisplay(.body, weight: .light))
                        .foregroundStyle(.white.opacity(0.7))
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 12)
                }
                .opacity(stage >= 2 ? 1 : 0)
                .offset(y: stage >= 2 ? 0 : 18)

                Spacer(minLength: 18)

                VStack(spacing: 12) {
                    FreeMinutesBadge()

                    WelcomeButton(title: account.isWorking ? "Signing in…" : "Continue with Apple", style: .light) {
                        if account.isWorking {
                            ProgressView().tint(.black)
                        } else {
                            Image(systemName: "apple.logo")
                                .font(.system(size: 21, weight: .medium))
                        }
                    } action: {
                        signIn()
                    }
                    .disabled(account.isWorking)

                    if let problem {
                        Text(problem)
                            .font(.orisLabel(.footnote, weight: .medium))
                            .foregroundStyle(Color(red: 1, green: 0.45, blue: 0.45))
                            .multilineTextAlignment(.center)
                            .transition(.opacity)
                    }

                    (Text("By continuing you agree to the ") + Text("Terms").underline() + Text(" and ") + Text("Privacy Policy").underline() + Text("."))
                        .font(.orisLabel(.caption2, weight: .regular))
                        .foregroundStyle(.white.opacity(0.42))
                        .multilineTextAlignment(.center)
                        .padding(.top, 2)
                }
                .opacity(stage >= 3 ? 1 : 0)
                .offset(y: stage >= 3 ? 0 : 28)
            }
            .padding(.horizontal, 24)
            .padding(.bottom, 8)
        }
        .environment(\.colorScheme, .dark)
        .task {
            // A short, staggered entrance: tiger, then the line, then the way in.
            for next in 1...3 {
                try? await Task.sleep(for: .milliseconds(next == 1 ? 120 : 260))
                withAnimation(.spring(duration: 0.8, bounce: 0.28)) { stage = next }
            }
        }
    }

    private func signIn() {
        problem = nil
        apple.start(prepare: account.prepare) { result in
            Task {
                do {
                    try await account.finishAppleSignIn(result)
                } catch let error as ASAuthorizationError where error.code == .canceled {
                    // Closed Apple's sheet: stay here, nothing to say.
                } catch {
                    withAnimation { problem = "Couldn’t sign in. Check your connection and try again." }
                }
            }
        }
    }

    /// A speech bubble over the tiger, greeting in a new language every so often.
    private var hello: some View {
        TimelineView(.periodic(from: .now, by: 1.7)) { context in
            let index = Int(context.date.timeIntervalSinceReferenceDate / 1.7) % Self.hellos.count
            let line = Self.hellos[index]
            VStack(spacing: 0) {
                HStack(spacing: 7) {
                    Text(verbatim: line.flag).font(.system(size: 16))
                    Text(verbatim: line.text)
                        .font(.orisDisplay(.title3, weight: .light))
                        .foregroundStyle(.white)
                }
                .id(index)
                .transition(.asymmetric(
                    insertion: .scale(scale: 0.6).combined(with: .opacity),
                    removal: .opacity
                ))
                .padding(.horizontal, 18)
                .padding(.vertical, 10)
                .glassEffect(.regular, in: .capsule)
                // The tail, pointing down at the tiger.
                Triangle()
                    .fill(.white.opacity(0.16))
                    .frame(width: 14, height: 8)
            }
            .animation(.spring(duration: 0.5, bounce: 0.45), value: index)
        }
        .frame(height: 58)
    }
}

// MARK: - Pieces

/// The gift: 30 free minutes, then 5 a day, with a slow shine crossing it.
private struct FreeMinutesBadge: View {
    @State private var shine = false

    var body: some View {
        HStack(spacing: 8) {
            Text(verbatim: "🎁").font(.system(size: 15))
            Text("\(UsageMeter.welcomeMinutes) free minutes, then \(UsageMeter.dailyMinutes) every day")
                .font(.orisLabel(.footnote, weight: .bold))
                .foregroundStyle(.white)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 9)
        .glassEffect(.regular.tint(OrisTheme.violet.opacity(0.4)), in: .capsule)
        .overlay {
            LinearGradient(colors: [.clear, .white.opacity(0.35), .clear], startPoint: .leading, endPoint: .trailing)
                .frame(width: 60)
                .offset(x: shine ? 160 : -160)
                .blendMode(.plusLighter)
                .clipShape(.capsule)
                .allowsHitTesting(false)
        }
        .clipShape(.capsule)
        .onAppear {
            withAnimation(.easeInOut(duration: 2.4).repeatForever(autoreverses: false).delay(1.2)) { shine = true }
        }
    }
}

/// A full-width sign-in button with its mark pinned to the left edge and
/// the title centred, the way Apple sets its own.
private struct WelcomeButton<Mark: View>: View {
    enum Style { case light, glass }

    let title: String
    let style: Style
    @ViewBuilder var mark: () -> Mark
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack {
                Text(title)
                    .font(.orisLabel(.body, weight: .bold))
                HStack {
                    mark()
                        .frame(width: 28)
                    Spacer()
                }
                .padding(.leading, 22)
            }
            .foregroundStyle(style == .light ? Color.black : Color.white)
            .frame(maxWidth: .infinity)
            .frame(height: 56)
            .background {
                if style == .light {
                    Capsule().fill(.white)
                        .shadow(color: .black.opacity(0.35), radius: 12, y: 6)
                }
            }
            .glassEffect(style == .glass ? .regular.interactive() : .identity, in: .capsule)
            .contentShape(.capsule)
        }
        .buttonStyle(PressScaleStyle())
    }
}

/// Greetings drifting slowly across the background, barely there.
private struct GreetingField: View {
    private static let words: [(String, CGFloat, CGFloat, CGFloat)] = [
        ("Hello", -120, -330, 22), ("مرحباً", 110, -270, 26), ("你好", -140, -120, 24),
        ("Hola", 135, -60, 20), ("Bonjour", -105, 120, 19), ("Ciao", 125, 175, 24),
        ("Merhaba", -90, 300, 18), ("Hallo", 120, 330, 20),
    ]
    @State private var drift = false

    var body: some View {
        ZStack {
            ForEach(Self.words.indices, id: \.self) { i in
                let word = Self.words[i]
                Text(verbatim: word.0)
                    .font(.oris(word.3, weight: .thin))
                    .foregroundStyle(.white.opacity(0.07))
                    .offset(x: word.1 + (drift ? (i.isMultiple(of: 2) ? 14 : -14) : 0),
                            y: word.2 + (drift ? -10 : 10))
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
        .onAppear {
            withAnimation(.easeInOut(duration: 9).repeatForever(autoreverses: true)) { drift = true }
        }
    }
}

nonisolated private struct Triangle: Shape {
    func path(in rect: CGRect) -> Path {
        Path { p in
            p.move(to: CGPoint(x: rect.minX, y: rect.minY))
            p.addLine(to: CGPoint(x: rect.maxX, y: rect.minY))
            p.addLine(to: CGPoint(x: rect.midX, y: rect.maxY))
            p.closeSubpath()
        }
    }
}

// MARK: - Sign in with Apple

/// Runs the Sign in with Apple sheet for a custom button and hands back
/// Apple's answer for the account to verify with the Oris server.
@Observable
final class AppleSignIn: NSObject, ASAuthorizationControllerDelegate, ASAuthorizationControllerPresentationContextProviding {
    private var done: ((Result<ASAuthorization, any Error>) -> Void)?

    func start(prepare: (ASAuthorizationAppleIDRequest) -> Void, _ completion: @escaping (Result<ASAuthorization, any Error>) -> Void) {
        done = completion
        let request = ASAuthorizationAppleIDProvider().createRequest()
        prepare(request)
        let controller = ASAuthorizationController(authorizationRequests: [request])
        controller.delegate = self
        controller.presentationContextProvider = self
        controller.performRequests()
    }

    nonisolated func authorizationController(controller: ASAuthorizationController, didCompleteWithAuthorization authorization: ASAuthorization) {
        MainActor.assumeIsolated { finish(.success(authorization)) }
    }

    nonisolated func authorizationController(controller: ASAuthorizationController, didCompleteWithError error: Error) {
        MainActor.assumeIsolated { finish(.failure(error)) }
    }

    nonisolated func presentationAnchor(for controller: ASAuthorizationController) -> ASPresentationAnchor {
        MainActor.assumeIsolated {
            UIApplication.shared.connectedScenes
                .compactMap { $0 as? UIWindowScene }
                .flatMap(\.windows)
                .first { $0.isKeyWindow } ?? ASPresentationAnchor()
        }
    }

    private func finish(_ result: Result<ASAuthorization, any Error>) {
        done?(result)
        done = nil
    }
}

#Preview {
    WelcomeView()
}
