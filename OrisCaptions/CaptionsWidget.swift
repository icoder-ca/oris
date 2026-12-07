import ActivityKit
import SwiftUI
import WidgetKit

@main
struct OrisCaptionsBundle: WidgetBundle {
    var body: some Widget {
        CaptionsLiveActivity()
    }
}

/// Live captions outside the app: the translation large, the original
/// small above it, on the lock screen and in the Dynamic Island.
struct CaptionsLiveActivity: Widget {
    private static let violet = Color(red: 0.58, green: 0.40, blue: 1.0)

    var body: some WidgetConfiguration {
        ActivityConfiguration(for: CaptionAttributes.self) { context in
            // Lock screen and banner.
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    Circle().fill(Self.violet).frame(width: 7, height: 7)
                    Text("ORIS · \(context.attributes.pair.uppercased())")
                        .font(.custom("HelveticaNeue-Bold", size: 11))
                        .tracking(1.2)
                        .foregroundStyle(.secondary)
                    Spacer()
                    Text(context.attributes.startedAt, style: .timer)
                        .font(.custom("HelveticaNeue-Medium", size: 12))
                        .monospacedDigit()
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: 50, alignment: .trailing)
                }
                if context.state.translation.isEmpty, context.state.source.isEmpty {
                    Text("Listening…")
                        .font(.custom("HelveticaNeue-Light", size: 22))
                        .foregroundStyle(.secondary)
                } else {
                    Text(verbatim: "\(context.state.fromFlag) \(context.state.source)")
                        .font(.custom("HelveticaNeue", size: 13))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.head)
                    Text(verbatim: context.state.translation.isEmpty ? "…" : context.state.translation)
                        .font(.custom("HelveticaNeue-Light", size: 22))
                        .lineLimit(3)
                        .truncationMode(.head)
                        .contentTransition(.opacity)
                }
            }
            .padding(16)
            .activityBackgroundTint(Color.black.opacity(0.55))
            .activitySystemActionForegroundColor(.white)
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Text(verbatim: context.state.fromFlag).font(.title3)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    Text(verbatim: context.state.toFlag).font(.title3)
                }
                DynamicIslandExpandedRegion(.center) {
                    Text(context.attributes.pair)
                        .font(.custom("HelveticaNeue-Bold", size: 12))
                        .foregroundStyle(.secondary)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(verbatim: context.state.source)
                            .font(.custom("HelveticaNeue", size: 12))
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .truncationMode(.head)
                        Text(verbatim: context.state.translation.isEmpty ? "Listening…" : context.state.translation)
                            .font(.custom("HelveticaNeue-Light", size: 19))
                            .lineLimit(3)
                            .truncationMode(.head)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            } compactLeading: {
                Image(systemName: "waveform")
                    .foregroundStyle(Self.violet)
            } compactTrailing: {
                Text(verbatim: context.state.translation.isEmpty ? context.state.toFlag : context.state.translation)
                    .font(.custom("HelveticaNeue-Medium", size: 12))
                    .lineLimit(1)
                    .truncationMode(.head)
                    .frame(maxWidth: 110)
            } minimal: {
                Image(systemName: "waveform")
                    .foregroundStyle(Self.violet)
            }
        }
    }
}
