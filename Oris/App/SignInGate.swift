import SwiftUI
import UIKit

/// Signed out, Oris is there to look around: scroll it, switch tabs, search. Any
/// other tap asks for Sign in with Apple instead of doing its thing.
struct SignInGate: ViewModifier {
    @Environment(Account.self) private var account
    @Environment(AppRouter.self) private var router

    func body(content: Content) -> some View {
        @Bindable var router = router

        content
            .background {
                TapGate(isOn: account.needsSignIn && !router.askingSignIn) { router.askingSignIn = true }
            }
            .sheet(isPresented: $router.askingSignIn) { SignInSheet() }
            .sheet(isPresented: $router.askingConsent) { CloudConsentSheet() }
            .onChange(of: account.needsSignIn) { _, needed in
                if !needed { router.askingSignIn = false }
            }
            .sensoryFeedback(.impact(weight: .light), trigger: router.askingSignIn) { _, asking in asking }
    }
}

/// Catches taps for the whole window, above every button in it.
private struct TapGate: UIViewRepresentable {
    let isOn: Bool
    let onTap: () -> Void

    func makeUIView(context: Context) -> GateView { GateView() }

    func updateUIView(_ view: GateView, context: Context) {
        view.onTap = onTap
        view.tap.isEnabled = isOn
    }

    static func dismantleUIView(_ view: GateView, coordinator: ()) {
        view.tap.view?.removeGestureRecognizer(view.tap)
    }

    final class GateView: UIView, UIGestureRecognizerDelegate {
        let tap = AnyTap()
        var onTap: () -> Void = {}

        init() {
            super.init(frame: .zero)
            isUserInteractionEnabled = false
            tap.delegate = self
            tap.addTarget(self, action: #selector(tapped))
        }

        required init?(coder: NSCoder) { nil }

        override func didMoveToWindow() {
            super.didMoveToWindow()
            tap.view?.removeGestureRecognizer(tap)
            window?.addGestureRecognizer(tap)
        }

        @objc private func tapped() { onTap() }

        /// The tab bar and search stay free, so people can look around.
        func gestureRecognizer(_ gesture: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
            var view = touch.view
            while let current = view {
                if current is UITabBar { return false }
                view = current.superview
            }
            return !isOnSearchBar(touch)
        }

        /// Anywhere on the search field's row, which includes the X that
        /// leaves search: without it there'd be no way back.
        private func isOnSearchBar(_ touch: UITouch) -> Bool {
            guard let window, let field = searchField(in: window) else { return false }
            let row = field.convert(field.bounds, to: window).insetBy(dx: 0, dy: -12)
            return (row.minY...row.maxY).contains(touch.location(in: window).y)
        }

        private func searchField(in view: UIView) -> UIView? {
            if view.isHidden || view.alpha < 0.01 { return nil }
            if view is UISearchTextField, view.bounds.height > 0 { return view }
            for child in view.subviews {
                if let found = searchField(in: child) { return found }
            }
            return nil
        }

        /// Everything else waits until this turns out not to be a tap, which
        /// a scroll does as soon as the finger moves.
        func gestureRecognizer(_ gesture: UIGestureRecognizer, shouldBeRequiredToFailBy other: UIGestureRecognizer) -> Bool { true }
        func gestureRecognizer(_ gesture: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool { false }
    }

    /// One finger down and up in place, however long it's held, so a long
    /// press can't open a menu behind the gate.
    final class AnyTap: UIGestureRecognizer {
        private var start = CGPoint.zero

        override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent) {
            guard numberOfTouches == 1, let touch = touches.first else { state = .failed; return }
            start = touch.location(in: nil)
        }

        override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent) {
            guard let point = touches.first?.location(in: nil) else { return }
            if hypot(point.x - start.x, point.y - start.y) > 10 { state = .failed }
        }

        override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent) { state = .ended }
        override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent) { state = .cancelled }
    }
}
