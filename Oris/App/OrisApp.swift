import Observation
import SwiftUI
import UIKit

@main
struct OrisApp: App {
    @State private var router: AppRouter
    @State private var interpreter: InterpretViewModel
    @State private var store: SubscriptionStore
    @State private var account: Account
    @Environment(\.scenePhase) private var scenePhase

    init() {
        // Navigation titles in the same Helvetica Neue as everything else.
        let bar = UINavigationBar.appearance()
        if let large = UIFont(name: "HelveticaNeue-Bold", size: 34), let inline = UIFont(name: "HelveticaNeue-Medium", size: 17) {
            bar.largeTitleTextAttributes = [.font: UIFontMetrics(forTextStyle: .largeTitle).scaledFont(for: large)]
            bar.titleTextAttributes = [.font: UIFontMetrics(forTextStyle: .headline).scaledFont(for: inline)]
        }
        var demo = false
        var persist = true
        #if DEBUG
        let arguments = ProcessInfo.processInfo.arguments
        demo = arguments.contains("-OrisDemoEngine")
        persist = !arguments.contains("-OrisSeedDemo")
        #endif
        let sessions = SessionStore(persist: persist)
        #if DEBUG
        if arguments.contains("-OrisSeedDemo") {
            sessions.seedSamples()
        }
        if arguments.contains("-OrisProbe") { Task { await Probe.run() } }
        #endif
        // Composition root: the server client, the account built on it, the
        // store that reports purchases to it, and the interpreter.
        let api = OrisAPI()
        let usage = UsageMeter()
        let account = Account(api: api, usage: usage, sessions: sessions)
        let store = SubscriptionStore()
        if api.isConfigured { store.backend = LiveSubscriptionBackend(account: account) }
        store.accountTokenProvider = { account.purchaseToken }
        let router = AppRouter()
        _router = State(initialValue: router)
        _account = State(initialValue: account)
        _store = State(initialValue: store)
        let interpreter = InterpretViewModel(
            engine: demo ? DemoInterpreterEngine() : LiveInterpreterEngine(api: api, usage: usage),
            speech: SystemSpeechService(),
            usage: usage,
            sessions: sessions
        )
        // Taps that don't come from a finger (VoiceOver, Voice Control) reach the mic too.
        interpreter.mayStart = {
            if account.needsSignIn {
                router.askingSignIn = true
                return false
            }
            // Audio leaves the iPhone only after a plain yes.
            if api.isConfigured, !CloudConsent.allowsStart {
                router.askingConsent = true
                return false
            }
            return true
        }
        _interpreter = State(initialValue: interpreter)
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .modifier(SignInGate())
                .environment(router)
                .environment(interpreter)
                .environment(store)
                .environment(account)
                .task { await account.refresh() }
                .onChange(of: scenePhase) { _, phase in
                    // Minutes and plan can change while away (renewal, daily reset).
                    if phase == .active { Task { await account.refresh() } }
                }
                .onChange(of: account.needsSignIn) { _, signedOut in
                    // The next person to pick up this iPhone starts clean.
                    if signedOut { interpreter.clear() }
                }
                .onChange(of: interpreter.isListening) { _, listening in
                    if !listening { Task { await account.refresh() } }
                }
                .tint(OrisTheme.ink)
                .font(.orisLabel(.body, weight: .regular))
        }
    }
}

enum AppTab: Hashable {
    case interpret, sessions, search
}

/// Which tab is showing. Lives outside the views so any screen can send
/// the user back to the interpreter.
@Observable
final class AppRouter {
    var tab: AppTab = .interpret
    /// The model picker is up: the app behind blurs and falls back.
    var pickingModel = false
    /// The sign-in sheet is up: someone without an account tapped something.
    var askingSignIn = false
    /// The mic was tapped before agreeing to send audio to Oris cloud.
    var askingConsent = false
}

struct RootView: View {
    @Environment(AppRouter.self) private var router
    @AppStorage(Appearance.key) private var appearance = Appearance.system

    var body: some View {
        @Bindable var router = router

        TabView(selection: $router.tab) {
            Tab("Interpret", systemImage: "brain.head.profile.fill", value: AppTab.interpret) {
                InterpretView()
            }
            Tab("Sessions", systemImage: "recordingtape", value: AppTab.sessions) {
                SessionsView()
            }
            // The search role lifts the magnifier out of the pill into its own circle.
            Tab(value: AppTab.search, role: .search) {
                SearchView()
            }
        }
        .tabBarMinimizeBehavior(.onScrollDown)
        .tabViewSearchActivation(.searchTabSelection)
        // 3D Touch feel: the app sinks back and blurs under the picker.
        .scaleEffect(router.pickingModel ? 0.94 : 1)
        .blur(radius: router.pickingModel ? 10 : 0)
        .overlay {
            if router.pickingModel {
                ModelPickerOverlay()
                    .transition(.opacity)
            }
        }
        .preferredColorScheme(appearance.scheme)
        #if DEBUG
        .fullScreenCover(isPresented: $debugPlans) { PlansView() }
        .fullScreenCover(isPresented: $debugPaywall) {
            PlansView(occasion: .init(welcomeEnded: true, back: .now.addingTimeInterval(5 * 3600)))
        }
        .fullScreenCover(isPresented: $debugDelete) { DeleteAccountView() }
        .fullScreenCover(isPresented: $debugProfile) { ProfileView() }
        .fullScreenCover(isPresented: $debugSongs) { SongsView() }
        #endif
    }

    #if DEBUG
    @State private var debugPlans = ProcessInfo.processInfo.arguments.contains("-OrisOpenPlans")
    @State private var debugPaywall = ProcessInfo.processInfo.arguments.contains("-OrisOpenPaywall")
    @State private var debugDelete = ProcessInfo.processInfo.arguments.contains("-OrisOpenDelete")
    @State private var debugProfile = ProcessInfo.processInfo.arguments.contains("-OrisOpenProfile")
    @State private var debugSongs = ProcessInfo.processInfo.arguments.contains("-OrisSongLocal")
    #endif
}

/// The look the user picked in Profile.
enum Appearance: String, CaseIterable, Identifiable {
    case system, light, dark

    static let key = "oris.appearance"

    var id: Self { self }

    var scheme: ColorScheme? {
        switch self {
        case .system: nil
        case .light: .light
        case .dark: .dark
        }
    }

    var title: String {
        switch self {
        case .system: "Matches device"
        case .light: "Light"
        case .dark: "Dark"
        }
    }
}
