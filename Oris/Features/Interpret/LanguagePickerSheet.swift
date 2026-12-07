import SwiftUI

/// Choose a language: a glass sheet over the conversation, languages as
/// tiles two to a row.
struct LanguagePickerSheet: View {
    @Environment(InterpretViewModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let side: PairSide
    @State private var query = ""

    private let columns = Array(repeating: GridItem(.flexible(), spacing: 10), count: 3)

    private var results: [Language] {
        query.isEmpty ? Language.catalog : Language.catalog.filter { $0.matches(query) }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                if side == .target, query.isEmpty {
                    Button {
                        model.setLanguage(.auto, for: .target)
                        dismiss()
                    } label: {
                        AutoLanguageTile(isSelected: model.pair.target.isAuto)
                    }
                    .buttonStyle(PressScaleStyle())
                    .padding(.horizontal, OrisTheme.gutter)
                    .padding(.top, 6)
                }
                LazyVGrid(columns: columns, spacing: 10) {
                    ForEach(results) { language in
                        Button {
                            model.setLanguage(language, for: side)
                            dismiss()
                        } label: {
                            LanguageTile(language: language, isSelected: language == model.language(for: side))
                        }
                        .buttonStyle(PressScaleStyle())
                    }
                }
                .padding(.horizontal, OrisTheme.gutter)
                .padding(.top, 6)
                .padding(.bottom, 24)
                .animation(.smooth(duration: 0.25), value: query)
            }
            .scrollIndicators(.hidden)
            .overlay {
                if results.isEmpty {
                    ContentUnavailableView.search(text: query)
                }
            }
            .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search languages")
            .navigationTitle(side == .source ? "You speak" : "They speak")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
            .toolbarBackground(.hidden, for: .navigationBar)
            .containerBackground(.clear, for: .navigation)
        }
        .presentationDetents([.medium, .fraction(0.9)])
        .presentationDragIndicator(.visible)
    }
}

/// Clear Liquid Glass behind a sheet: the page underneath shows through,
/// bent and lit at the edges, the way iOS 27 popups sit.
struct GlassSheetBackground: View {
    var body: some View {
        Rectangle()
            .fill(.clear)
            .glassEffect(.clear, in: .rect)
            .ignoresSafeArea()
    }
}

/// One language as a small glass tile: flag, name, and its own name.
struct LanguageTile: View {
    let language: Language
    var isSelected = false

    var body: some View {
        VStack(spacing: 5) {
            Sticker(language.flag, size: 26, tilt: 0)
            VStack(spacing: 1) {
                Text(language.name)
                    .font(.orisLabel(.subheadline, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                Text(verbatim: language.nativeName)
                    .font(.orisLabel(.caption, weight: .regular))
                    .foregroundStyle(.secondary)
            }
            .lineLimit(1)
            .minimumScaleFactor(0.7)
        }
        .padding(.vertical, 12)
        .padding(.horizontal, 6)
        .frame(maxWidth: .infinity)
        .background {
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .fill(OrisTheme.tile.opacity(isSelected ? 0.7 : 0.18))
        }
        .overlay {
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .strokeBorder(isSelected ? OrisTheme.ink : Color.white.opacity(0.22), lineWidth: isSelected ? 1.5 : 0.75)
        }
        .overlay(alignment: .topTrailing) {
            if isSelected {
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(OrisTheme.ink)
                    .padding(7)
                    .transition(.scale.combined(with: .opacity))
            }
        }
        .contentShape(.rect(cornerRadius: 20))
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}

/// One language as a list row, for search results.
struct LanguageRow: View {
    let language: Language
    var isSelected = false

    var body: some View {
        HStack(spacing: 12) {
            Sticker(language.flag, size: 30, tilt: 0)
            VStack(alignment: .leading, spacing: 1) {
                Text(language.name)
                    .font(.orisLabel(.body, weight: .bold))
                    .foregroundStyle(OrisTheme.ink)
                Text(verbatim: language.nativeName)
                    .font(.orisLabel(.subheadline, weight: .regular))
                    .foregroundStyle(.secondary)
            }
            Spacer()
            if isSelected {
                Image(systemName: "checkmark.circle.fill")
                    .font(.title3)
                    .foregroundStyle(OrisTheme.ink)
            }
        }
        .padding(.vertical, 2)
        .contentShape(.rect)
    }
}
