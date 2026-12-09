import SwiftUI

/// Every finished conversation, named and grouped by day, with the free
/// allowance in a slim strip on top.
struct SessionsView: View {
    @Environment(InterpretViewModel.self) private var model

    private var groups: [(title: String, sessions: [Session])] {
        let calendar = Calendar.current
        var today: [Session] = [], yesterday: [Session] = [], earlier: [Session] = []
        for session in model.sessions.sessions {
            if calendar.isDateInToday(session.startedAt) { today.append(session) }
            else if calendar.isDateInYesterday(session.startedAt) { yesterday.append(session) }
            else { earlier.append(session) }
        }
        return [("Today", today), ("Yesterday", yesterday), ("Earlier", earlier)].filter { !$0.1.isEmpty }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    VStack(alignment: .leading, spacing: 14) {
                        TopBar()
                        Text("Sessions")
                            .font(.oris(34, weight: .bold, relativeTo: .largeTitle))
                            .foregroundStyle(OrisTheme.ink)
                    }
                    UsageStrip(usage: model.usage)

                    if model.sessions.sessions.isEmpty {
                        emptyState
                    } else {
                        ForEach(groups, id: \.title) { group in
                            VStack(alignment: .leading, spacing: 12) {
                                SectionLabel(title: group.title)
                                ForEach(group.sessions) { session in
                                    NavigationLink(value: session) {
                                        SessionCard(session: session)
                                    }
                                    .buttonStyle(PressScaleStyle())
                                    .swipeToDelete {
                                        withAnimation { model.sessions.remove(session) }
                                    }
                                    .contextMenu {
                                        ShareLink(item: session.transcript) {
                                            Label("Share transcript", systemImage: "square.and.arrow.up")
                                        }
                                        Button(role: .destructive) {
                                            withAnimation { model.sessions.remove(session) }
                                        } label: {
                                            Label("Delete", systemImage: "trash")
                                        }
                                    }
                                    .transition(.scale(scale: 0.95).combined(with: .opacity))
                                }
                            }
                        }
                    }
                }
                .padding(.horizontal, OrisTheme.gutter)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .animation(.spring(duration: 0.5, bounce: 0.25), value: model.sessions.sessions)
            }
            .scrollIndicators(.hidden)
            .background { OrisBackdrop() }
            .toolbarVisibility(.hidden, for: .navigationBar)
            .navigationDestination(for: Session.self) { session in
                SessionDetailView(session: session)
            }
        }
    }

    private var emptyState: some View {
        VStack(spacing: 10) {
            TigerMascot(height: 150, greeting: false)
            Text("Nothing saved yet")
                .font(.oris(22, weight: .bold, relativeTo: .title2))
                .foregroundStyle(OrisTheme.ink)
            Text("Every conversation lands here when it ends,\nnamed for what you talked about.")
                .font(.orisLabel(.subheadline, weight: .regular))
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .padding(.top, 30)
    }
}

// MARK: - Usage

private struct UsageStrip: View {
    let usage: UsageMeter

    /// When the minutes come back, and what you always have.
    private var detail: String {
        if usage.isPremium { return "Every accent, every language" }
        if let date = usage.resetsAt, date > .now {
            return "Refills at \(date.formatted(date: .omitted, time: .shortened)) · on-device interpreting included"
        }
        return "Refills daily · on-device interpreting included"
    }

    var body: some View {
        HStack(spacing: 14) {
            ZStack {
                Circle().stroke(OrisTheme.ink.opacity(0.10), lineWidth: 5)
                Circle()
                    .trim(from: 0, to: usage.standardFraction)
                    .stroke(OrisTheme.violet, style: StrokeStyle(lineWidth: 5, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                Image(systemName: "waveform")
                    .font(.system(size: 14, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
            }
            .frame(width: 44, height: 44)

            VStack(alignment: .leading, spacing: 1) {
                HStack(alignment: .firstTextBaseline, spacing: 4) {
                    Text("\(usage.standardMinutesLeft)")
                        .font(.oris(24, weight: .bold, relativeTo: .title2))
                        .monospacedDigit()
                        .contentTransition(.numericText())
                    Text(usage.isPremium ? "minutes left this month" : "of 20 minutes left today")
                        .font(.orisLabel(.subheadline, weight: .medium))
                        .foregroundStyle(.secondary)
                }
                .foregroundStyle(OrisTheme.ink)
                Text(detail)
                    .font(.orisLabel(.caption, weight: .regular))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
            }
            Spacer(minLength: 0)
        }
        .padding(14)
        .glassEffect(.regular, in: .rect(cornerRadius: 24))
    }
}

// MARK: - Card

private struct SectionLabel: View {
    let title: String

    var body: some View {
        VStack(spacing: 9) {
            HStack {
                Text(title.uppercased())
                    .font(.oris(12, weight: .bold, relativeTo: .caption))
                    .tracking(1.6)
                    .foregroundStyle(OrisTheme.ink)
                Spacer()
            }
            Rectangle().fill(OrisTheme.ink.opacity(0.16)).frame(height: 0.5)
        }
    }
}

/// One conversation: its name, the first exchange as a subtitle, and the facts.
private struct SessionCard: View {
    let session: Session
    @Environment(\.colorScheme) private var scheme

    private var name: String {
        session.title.components(separatedBy: " · ").first ?? session.title
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 10) {
                ZStack {
                    Sticker(session.pair.source.flag, size: 20, tilt: 0)
                        .offset(x: -7, y: -5)
                    Sticker(session.pair.target.flag, size: 20, tilt: 0)
                        .offset(x: 7, y: 5)
                }
                .frame(width: 44, height: 40)

                VStack(alignment: .leading, spacing: 1) {
                    Text(verbatim: name)
                        .font(.orisLabel(.body, weight: .bold))
                        .foregroundStyle(OrisTheme.ink)
                        .lineLimit(1)
                    Text("\(session.pair.source.name) ↔\u{FE0E} \(session.pair.target.name)")
                        .font(.orisLabel(.caption, weight: .regular))
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 8)
                Text(session.startedAt, format: .dateTime.hour().minute())
                    .font(.orisLabel(.caption, weight: .medium))
                    .foregroundStyle(.secondary)
            }

            if let first = session.turns.first {
                HStack(spacing: 10) {
                    Capsule()
                        .fill(OrisTheme.violet)
                        .frame(width: 3)
                    VStack(alignment: first.from.isRTL ? .trailing : .leading, spacing: 3) {
                        Text(verbatim: first.source)
                            .font(.orisLabel(.footnote, weight: .regular))
                            .foregroundStyle(.secondary)
                        Text(verbatim: first.translation)
                            .font(.orisDisplay(.body, weight: .light))
                            .foregroundStyle(OrisTheme.ink)
                    }
                    .lineLimit(1)
                    .frame(maxWidth: .infinity, alignment: first.from.isRTL ? .trailing : .leading)
                }
                .fixedSize(horizontal: false, vertical: true)
            }

            HStack(spacing: 14) {
                fact("timer", Duration.seconds(session.seconds).formatted(.units(allowed: [.minutes, .seconds], width: .narrow)))
                fact("text.bubble", "\(session.turns.count) turns")
                Spacer()
                Image(systemName: "chevron.forward")
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(.tertiary)
            }
        }
        .padding(16)
        .background {
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .fill(scheme == .dark ? Color(red: 0.141, green: 0.141, blue: 0.153) : .white)
                .shadow(color: .black.opacity(scheme == .dark ? 0.28 : 0.10), radius: 12, y: 5)
        }
        .overlay {
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .strokeBorder(scheme == .dark ? Color.white.opacity(0.08) : Color.black.opacity(0.06), lineWidth: 0.75)
        }
    }

    private func fact(_ symbol: String, _ text: String) -> some View {
        Label {
            Text(verbatim: text)
        } icon: {
            Image(systemName: symbol)
        }
        .font(.orisLabel(.caption, weight: .semibold))
        .foregroundStyle(.secondary)
    }
}

// MARK: - Detail

/// A saved conversation, read back in full.
struct SessionDetailView: View {
    @Environment(InterpretViewModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let session: Session

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(verbatim: session.title.components(separatedBy: " · ").first ?? session.title)
                        .font(.oris(28, weight: .bold, relativeTo: .title))
                        .foregroundStyle(OrisTheme.ink)
                    Text("\(session.startedAt.formatted(.dateTime.weekday(.wide).month().day().hour().minute())) · \(Duration.seconds(session.seconds).formatted(.units(allowed: [.minutes, .seconds], width: .narrow)))")
                        .font(.orisLabel(.subheadline, weight: .regular))
                        .foregroundStyle(.secondary)
                    HStack(spacing: 6) {
                        Sticker(session.pair.source.flag, size: 15, tilt: 0)
                        Text("\(session.pair.source.name) ↔\u{FE0E} \(session.pair.target.name)")
                        Sticker(session.pair.target.flag, size: 15, tilt: 0)
                    }
                    .font(.orisLabel(.footnote, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                }
                .padding(.bottom, 6)

                ForEach(session.turns) { turn in
                    TurnBubble(turn: turn)
                }
            }
            .padding(.horizontal, OrisTheme.gutter)
            .padding(.bottom, 30)
        }
        .scrollIndicators(.hidden)
        .background { OrisBackdrop() }
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                ShareLink(item: session.transcript) {
                    Image(systemName: "square.and.arrow.up")
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Button(role: .destructive) {
                    model.sessions.remove(session)
                    dismiss()
                } label: {
                    Image(systemName: "trash")
                }
            }
        }
    }
}

extension Session {
    /// Plain-text transcript for sharing.
    var transcript: String {
        let lines = turns.map { turn in
            "\(turn.speaker.label) (\(turn.from.name)): \(turn.source)\n→ \(turn.to.name): \(turn.translation)"
        }
        return ([title] + lines).joined(separator: "\n\n")
    }
}
