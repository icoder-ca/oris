import SwiftUI

/// Each model has a face. Atlas is a globe turning on its axis; Jade is a
/// cut stone with light moving through it. A tiny flag sits in the corner.
struct ModelEmblem: View {
    let model: OrisModel
    var size: CGFloat = 40

    var body: some View {
        Group {
            switch model {
            case .atlas: AtlasGlobe(size: size)
            case .jade: JadeStone(size: size)
            default: Sticker(model.emoji, size: size * 0.7, tilt: 0)
            }
        }
        .frame(width: size, height: size)
        .overlay(alignment: .bottomTrailing) {
            if model == .atlas || model == .jade {
                Text(verbatim: model.emoji)
                    .font(.system(size: size * 0.26))
                    .offset(x: size * 0.1, y: size * 0.08)
            }
        }
        .accessibilityHidden(true)
    }
}

/// A wire globe: meridians sweep across as it turns, lit from the upper left.
private struct AtlasGlobe: View {
    let size: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30, paused: reduceMotion)) { timeline in
            let t = reduceMotion ? 0.6 : timeline.date.timeIntervalSinceReferenceDate * 0.5
            Canvas { context, canvas in
                let rect = CGRect(origin: .zero, size: canvas).insetBy(dx: 1.5, dy: 1.5)
                let r = rect.width / 2
                let center = CGPoint(x: rect.midX, y: rect.midY)
                context.fill(Path(ellipseIn: rect), with: .radialGradient(
                    Gradient(colors: [Color(red: 0.55, green: 0.78, blue: 1.0), Color(red: 0.16, green: 0.33, blue: 0.86), Color(red: 0.07, green: 0.12, blue: 0.42)]),
                    center: CGPoint(x: rect.minX + r * 0.7, y: rect.minY + r * 0.6), startRadius: 0, endRadius: r * 1.7
                ))
                // Meridians: ellipses whose width follows the turn.
                for i in 0..<6 {
                    let phase = t + Double(i) * .pi / 6
                    let w = abs(cos(phase)) * r
                    let front = sin(phase) > 0
                    let line = Path(ellipseIn: CGRect(x: center.x - w, y: rect.minY, width: w * 2, height: rect.height))
                    context.stroke(line, with: .color(.white.opacity(front ? 0.55 : 0.18)), lineWidth: 0.7)
                }
                // Parallels.
                for k in [-0.55, 0.0, 0.55] {
                    let y = center.y + r * k
                    let half = (r * r - (r * k) * (r * k)).squareRoot()
                    var p = Path()
                    p.addEllipse(in: CGRect(x: center.x - half, y: y - half * 0.16, width: half * 2, height: half * 0.32))
                    context.stroke(p, with: .color(.white.opacity(0.3)), lineWidth: 0.6)
                }
                context.stroke(Path(ellipseIn: rect), with: .color(.white.opacity(0.7)), lineWidth: 0.8)
            }
        }
        .shadow(color: Color(red: 0.2, green: 0.4, blue: 1.0).opacity(0.45), radius: size * 0.2, y: size * 0.06)
    }
}

/// A faceted jade stone with a band of light crossing it.
private struct JadeStone: View {
    let size: CGFloat
    @State private var sweep = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let light = Color(red: 0.62, green: 0.93, blue: 0.76)
    private static let mid = Color(red: 0.13, green: 0.66, blue: 0.47)
    private static let deep = Color(red: 0.03, green: 0.33, blue: 0.26)

    var body: some View {
        ZStack {
            Hexagon()
                .fill(LinearGradient(colors: [Self.light, Self.mid, Self.deep], startPoint: .topLeading, endPoint: .bottomTrailing))
            // Facets.
            Hexagon()
                .fill(Self.light.opacity(0.35))
                .scaleEffect(0.56)
            Canvas { context, canvas in
                let c = CGPoint(x: canvas.width / 2, y: canvas.height / 2)
                for i in 0..<6 {
                    let a = Double(i) * .pi / 3 - .pi / 2
                    var p = Path()
                    p.move(to: CGPoint(x: c.x + cos(a) * canvas.width * 0.26, y: c.y + sin(a) * canvas.height * 0.26))
                    p.addLine(to: CGPoint(x: c.x + cos(a) * canvas.width * 0.47, y: c.y + sin(a) * canvas.height * 0.47))
                    context.stroke(p, with: .color(.white.opacity(0.35)), lineWidth: 0.6)
                }
            }
            LinearGradient(colors: [.clear, .white.opacity(0.75), .clear], startPoint: .leading, endPoint: .trailing)
                .frame(width: size * 0.35)
                .rotationEffect(.degrees(20))
                .offset(x: sweep ? size * 0.7 : -size * 0.7)
                .mask(Hexagon())
            Hexagon().strokeBorder(.white.opacity(0.6), lineWidth: 0.8)
        }
        .shadow(color: Self.mid.opacity(0.5), radius: size * 0.2, y: size * 0.06)
        .onAppear {
            guard !reduceMotion else { return }
            withAnimation(.easeInOut(duration: 2.6).repeatForever(autoreverses: false).delay(0.4)) { sweep = true }
        }
    }
}

private struct Hexagon: InsettableShape {
    var inset: CGFloat = 0

    nonisolated func path(in rect: CGRect) -> Path {
        let r = min(rect.width, rect.height) / 2 - inset
        let c = CGPoint(x: rect.midX, y: rect.midY)
        var p = Path()
        for i in 0..<6 {
            let a = Double(i) * .pi / 3 - .pi / 2
            let point = CGPoint(x: c.x + cos(a) * r, y: c.y + sin(a) * r)
            if i == 0 { p.move(to: point) } else { p.addLine(to: point) }
        }
        p.closeSubpath()
        return p
    }

    nonisolated func inset(by amount: CGFloat) -> Hexagon {
        Hexagon(inset: inset + amount)
    }
}

/// Minutes burning down while Oris cloud is listening: a ring that
/// shortens with each second, the minutes left inside it.
struct LiveMeter: View {
    @Environment(InterpretViewModel.self) private var model

    var body: some View {
        let low = model.usage.remainingSeconds <= 60
        ZStack {
            Circle().stroke(OrisTheme.ink.opacity(0.12), lineWidth: 3.5)
            Circle()
                .trim(from: 0, to: model.usage.standardFraction)
                .stroke(low ? Color.red : OrisTheme.violet, style: StrokeStyle(lineWidth: 3.5, lineCap: .round))
                .rotationEffect(.degrees(-90))
                .animation(.linear(duration: 1), value: model.usage.remainingSeconds)
            VStack(spacing: -2) {
                Text(low ? "\(model.usage.remainingSeconds)" : "\(model.usage.standardMinutesLeft)")
                    .font(.oris(14, weight: .bold, relativeTo: .footnote))
                    .monospacedDigit()
                    .contentTransition(.numericText(countsDown: true))
                Text(low ? "sec" : "min")
                    .font(.oris(8, weight: .bold, relativeTo: .caption2))
                    .foregroundStyle(.secondary)
            }
            .foregroundStyle(OrisTheme.ink)
        }
        .padding(5)
        .frame(width: 46, height: 46)
        .glassEffect(.regular, in: .circle)
        .accessibilityElement()
        .accessibilityLabel("\(model.usage.standardMinutesLeft) minutes left")
    }
}

/// Swipe a row left to delete it, the way Mail does: the row follows your
/// finger, a red bin opens behind it, and a long pull finishes the job.
struct SwipeToDelete: ViewModifier {
    var radius: CGFloat = 24
    var delete: () -> Void

    @State private var offset: CGFloat = 0
    @State private var armed = false

    func body(content: Content) -> some View {
        content
            .offset(x: offset)
            .background(alignment: .trailing) {
                Button(action: remove) {
                    Image(systemName: "trash.fill")
                        .font(.system(size: 17, weight: .semibold))
                        .foregroundStyle(.white)
                        .scaleEffect(armed ? 1.25 : 1)
                        .frame(width: max(0, -offset - 8))
                        .frame(maxHeight: .infinity)
                        .background(Color.red, in: .rect(cornerRadius: radius, style: .continuous))
                }
                .buttonStyle(.plain)
                .opacity(offset < -12 ? 1 : 0)
                .accessibilityLabel("Delete")
            }
            .simultaneousGesture(
                DragGesture(minimumDistance: 18)
                    .onChanged { value in
                        // Sideways only, so the list still scrolls.
                        guard abs(value.translation.width) > abs(value.translation.height) * 1.4 || offset != 0 else { return }
                        offset = min(0, value.translation.width + (offset < -70 && value.translation.width > -70 ? 0 : 0))
                        let now = offset < -190
                        if now != armed { armed = now }
                    }
                    .onEnded { _ in
                        if armed {
                            remove()
                        } else {
                            withAnimation(.spring(duration: 0.35, bounce: 0.25)) { offset = offset < -60 ? -84 : 0 }
                        }
                    }
            )
            .sensoryFeedback(.impact(weight: .medium), trigger: armed)
            .accessibilityAction(named: "Delete", remove)
    }

    private func remove() {
        withAnimation(.spring(duration: 0.3, bounce: 0)) { offset = -600 }
        Task {
            try? await Task.sleep(for: .milliseconds(180))
            delete()
        }
    }
}

extension View {
    func swipeToDelete(radius: CGFloat = 24, _ delete: @escaping () -> Void) -> some View {
        modifier(SwipeToDelete(radius: radius, delete: delete))
    }
}
