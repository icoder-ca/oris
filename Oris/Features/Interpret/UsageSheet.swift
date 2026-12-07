import SwiftUI

/// Opened from the minutes chip. No pressure, no confetti: what you have
/// left, then what that time actually buys you on each plan, counted in
/// conversations, set in ink. The case makes itself.
struct UsageSheet: View {
    @Environment(InterpretViewModel.self) private var model
    @State private var opening: PlanChoice?
    @State private var grown = false

    private struct PlanChoice: Identifiable {
        let id: String
    }

    /// A typical exchange at a counter, a desk or a table.
    private static let conversationMinutes = 10
    private static let premiumMinutes = 600

    /// What comes next: the daily refill for free, the renewal for Premium.
    private var refill: String {
        if model.usage.isPremium {
            guard let date = model.usage.resetsAt else { return "of this period’s hours" }
            return "refills \(date.formatted(.dateTime.month(.abbreviated).day()))"
        }
        guard let date = model.usage.resetsAt, date > .now else { return "+ 5 free min every day" }
        return "+ 5 free min at \(date.formatted(date: .omitted, time: .shortened))"
    }

    private var freeConversations: Int {
        max(1, model.usage.standardMinutesLeft / Self.conversationMinutes)
    }
    private var premiumConversations: Int { Self.premiumMinutes / Self.conversationMinutes }

    var body: some View {
        VStack(alignment: .leading, spacing: 22) {
            header
            ledger
            promises
            actions
        }
        .padding(.horizontal, 24)
        .padding(.top, 28)
        .padding(.bottom, 12)
        .frame(maxHeight: .infinity, alignment: .top)
        .presentationDetents([.height(560)])
        .presentationDragIndicator(.visible)
        .onAppear {
            withAnimation(.smooth(duration: 1.0).delay(0.15)) { grown = true }
        }
        .fullScreenCover(item: $opening) { choice in
            PlansView(initial: choice.id)
        }
    }

    // MARK: Header

    private var header: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("\(model.usage.standardMinutesLeft)")
                    .font(.oris(56, weight: .thin, relativeTo: .largeTitle))
                    .monospacedDigit()
                    .contentTransition(.numericText())
                VStack(alignment: .leading, spacing: 0) {
                    Text(model.usage.isPremium ? "minutes left" : "free minutes left")
                        .font(.orisLabel(.body, weight: .bold))
                    Text(refill)
                        .font(.orisLabel(.footnote, weight: .regular))
                        .foregroundStyle(.secondary)
                }
            }
            .foregroundStyle(OrisTheme.ink)

            // A single hairline that empties as you talk.
            GeometryReader { proxy in
                ZStack(alignment: .leading) {
                    Capsule().fill(OrisTheme.ink.opacity(0.10))
                    Capsule()
                        .fill(OrisTheme.ink)
                        .frame(width: proxy.size.width * (grown ? model.usage.standardFraction : 0))
                }
            }
            .frame(height: 3)
        }
    }

    // MARK: Ledger

    /// What the time is worth, in conversations: a mark for each one.
    private var ledger: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("WHAT YOUR TIME BUYS")
                .font(.oris(11, weight: .bold, relativeTo: .caption2))
                .tracking(1.6)
                .foregroundStyle(.secondary)

            ledgerRow(title: "Free", note: "\(freeConversations) conversations, once", count: freeConversations, strong: false)
            ledgerRow(title: "Premium", note: "\(premiumConversations) conversations, every month", count: premiumConversations, strong: true)

            Text("Counting a ten-minute conversation, like ordering a meal or asking for directions.")
                .font(.orisLabel(.caption, weight: .regular))
                .foregroundStyle(.tertiary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(18)
        .orisTile(radius: 24)
    }

    private func ledgerRow(title: String, note: String, count: Int, strong: Bool) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(alignment: .firstTextBaseline) {
                Text(title)
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(strong ? OrisTheme.ink : Color.secondary)
                Spacer()
                Text(note)
                    .font(.orisLabel(.caption, weight: .semibold))
                    .foregroundStyle(strong ? OrisTheme.ink : Color.secondary)
            }
            Tally(count: count, strong: strong, shown: grown)
        }
    }

    // MARK: Promises

    private var promises: some View {
        VStack(alignment: .leading, spacing: 9) {
            promise("Ten hours, refilled on the first of every month")
            promise("Every accent, both speakers told apart for you")
            promise("Cancel anytime. Your saved sessions stay")
        }
    }

    private func promise(_ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: "checkmark")
                .font(.system(size: 12, weight: .heavy))
                .foregroundStyle(OrisTheme.ink)
            Text(text)
                .font(.orisLabel(.subheadline, weight: .regular))
                .foregroundStyle(OrisTheme.ink.opacity(0.85))
        }
    }

    // MARK: Actions

    private var actions: some View {
        VStack(spacing: 10) {
            HStack(spacing: 10) {
                planButton("monthly", name: "Monthly", price: "$8.99 a month")
                planButton("annual", name: "Annual", price: "$59.99 a year")
            }
            Button {
                opening = PlanChoice(id: "annual")
            } label: {
                Text("See Premium")
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.onInk)
                    .frame(maxWidth: .infinity)
                    .frame(height: 52)
                    .background(OrisTheme.ink, in: .capsule)
            }
            .buttonStyle(PressScaleStyle())
        }
    }

    private func planButton(_ id: String, name: String, price: String) -> some View {
        Button {
            opening = PlanChoice(id: id)
        } label: {
            VStack(spacing: 1) {
                Text(name)
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                Text(price)
                    .font(.orisLabel(.caption, weight: .regular))
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 10)
            .overlay(Capsule().strokeBorder(OrisTheme.ink.opacity(0.25), lineWidth: 1))
            .contentShape(.capsule)
        }
        .buttonStyle(PressScaleStyle())
        .accessibilityLabel("\(name), \(price)")
    }
}

/// One mark per conversation, laid down like a tally on a page. Rows of
/// thirty run edge to edge, so Premium's month fills the card.
private struct Tally: View {
    let count: Int
    let strong: Bool
    let shown: Bool

    private static let perRow = 30

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(0..<max(1, (count + Self.perRow - 1) / Self.perRow), id: \.self) { row in
                HStack(spacing: 0) {
                    ForEach(0..<Self.perRow, id: \.self) { column in
                        let i = row * Self.perRow + column
                        Group {
                            if i < count {
                                Capsule()
                                    .fill(strong ? OrisTheme.ink : OrisTheme.ink.opacity(0.35))
                                    .frame(width: 4, height: 14)
                                    .scaleEffect(y: shown ? 1 : 0, anchor: .bottom)
                                    .animation(.spring(duration: 0.4, bounce: 0.3).delay(Double(i) * 0.012), value: shown)
                            } else {
                                Color.clear.frame(width: 4, height: 14)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
            }
        }
        .accessibilityHidden(true)
    }
}
