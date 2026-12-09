import Observation
import SwiftUI
import UIKit

@main
struct OrisApp: App {
    @State private var router = AppRouter()
    @State private var interpreter: InterpretViewModel
    @State private var store: SubscriptionStore
    @State private var account: Account
    @Environment(\.scenePhase) private var scenePhase
    #if DEBUG
    private let skipSignIn = ProcessInfo.processInfo.arguments.contains("-OrisSkipWelcome")
    #else
    private let skipSignIn = false
    #endif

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
        _account = State(initialValue: account)
        _store = State(initialValue: store)
        _interpreter = State(initialValue: InterpretViewModel(
            engine: demo ? DemoInterpreterEngine() : LiveInterpreterEngine(api: api, usage: usage),
            speech: SystemSpeechService(),
            usage: usage,
            sessions: sessions
        ))
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .overlay {
                    // No account, no app: Sign in with Apple every launch until they do.
                    if account.needsSignIn && !skipSignIn {
                        WelcomeView()
                            .transition(.opacity.combined(with: .scale(scale: 1.06)))
                    }
                }
                .animation(.smooth(duration: 0.5), value: account.needsSignIn)
                .environment(router)
                .environment(interpreter)
                .environment(store)
                .environment(account)
                .task { await account.refresh() }
                .onChange(of: scenePhase) { _, phase in
                    // Minutes and plan can change while away (renewal, daily reset).
                    if phase == .active { Task { await account.refresh() } }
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
        #endif
    }

    #if DEBUG
    @State private var debugPlans = ProcessInfo.processInfo.arguments.contains("-OrisOpenPlans")
    @State private var debugPaywall = ProcessInfo.processInfo.arguments.contains("-OrisOpenPaywall")
    @State private var debugDelete = ProcessInfo.processInfo.arguments.contains("-OrisOpenDelete")
    @State private var debugProfile = ProcessInfo.processInfo.arguments.contains("-OrisOpenProfile")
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
