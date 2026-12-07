import SwiftUI

/// Oris's tiger cub, played frame by frame from the sprite sheet.
struct TigerSprite: View {
    enum Move: String {
        case idle, wave, jump, sad, wait, think

        var frames: Int {
            switch self {
            case .idle, .wait, .think: 6
            case .wave: 4
            case .jump: 5
            case .sad: 8
            }
        }

        var fps: Double {
            switch self {
            case .wave: 6
            case .jump: 10
            default: 7
            }
        }
    }

    var move: Move
    var height: CGFloat = 150
    /// When the current move started, so one-shot moves begin at frame 0.
    var startedAt: Date = .distantPast

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / move.fps, paused: reduceMotion)) { context in
            let elapsed = max(0, context.date.timeIntervalSince(startedAt == .distantPast ? .init(timeIntervalSinceReferenceDate: 0) : startedAt))
            let frame = Int(elapsed * move.fps) % move.frames
            Image("tiger-\(move.rawValue)-\(frame)")
                .resizable()
                .interpolation(.high)
                .scaledToFit()
                .frame(height: height)
        }
        .accessibilityLabel("Oris the tiger cub")
    }
}

/// The tiger with a little choreography: waves hello, settles into idle,
/// hops when tapped.
struct TigerMascot: View {
    var height: CGFloat = 170
    var greeting: Bool = true

    @State private var move: TigerSprite.Move = .idle
    @State private var startedAt = Date.now
    @State private var hop = false
    @State private var taps = 0

    var body: some View {
        TigerSprite(move: move, height: height, startedAt: startedAt)
            .offset(y: hop ? -height * 0.12 : 0)
            .background(alignment: .bottom) {
                // Soft shadow he stands on; it shrinks as he leaves the ground.
                Ellipse()
                    .fill(.black.opacity(0.28))
                    .frame(width: height * 0.55, height: height * 0.07)
                    .blur(radius: 6)
                    .scaleEffect(hop ? 0.7 : 1)
                    .offset(y: -height * 0.02)
            }
            .contentShape(.rect)
            .onTapGesture {
                taps += 1
                play(.jump, for: 0.5)
                withAnimation(.spring(duration: 0.28, bounce: 0.2)) { hop = true }
                Task {
                    try? await Task.sleep(for: .milliseconds(260))
                    withAnimation(.spring(duration: 0.45, bounce: 0.55)) { hop = false }
                }
            }
            .sensoryFeedback(.impact(weight: .light), trigger: taps)
            .task {
                guard greeting else { return }
                try? await Task.sleep(for: .milliseconds(400))
                play(.wave, for: 2.6)
            }
    }

    private func play(_ next: TigerSprite.Move, for seconds: Double) {
        move = next
        startedAt = .now
        Task {
            try? await Task.sleep(for: .seconds(seconds))
            if move == next {
                move = .idle
                startedAt = .now
            }
        }
    }
}
