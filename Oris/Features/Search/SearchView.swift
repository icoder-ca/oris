import SwiftUI

/// The standalone search tab: find a language or a phrase and jump
/// straight back into the interpreter with it.
struct SearchView: View {
    @Environment(InterpretViewModel.self) private var model
    @Environment(AppRouter.self) private var router
    @State private var query = ""

    private var languages: [Language] {
        Language.catalog.filter { $0.matches(query) }
    }

    private var phrases: [Phrase] {
        Phrasebook.quick.filter { phrase in
            phrase.title.localizedCaseInsensitiveContains(query)
                || Phrasebook.text(phrase.id, in: .english).localizedCaseInsensitiveContains(query)
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    if query.isEmpty {
                        browse
                    } else if languages.isEmpty && phrases.isEmpty {
                        ContentUnavailableView.search(text: query)
                            .padding(.top, 60)
                    } else {
                        results
                    }
                }
                .padding(.horizontal, OrisTheme.gutter)
                .padding(.bottom, 24)
                .animation(.smooth(duration: 0.25), value: query)
            }
            .background { OrisBackdrop() }
            .navigationTitle("Search")
            .searchable(text: $query, prompt: "Languages and phrases")
        }
    }

    // MARK: Browse

    private var browse: some View {
        Group {
            section("Popular pairs") {
                LazyVGrid(columns: [GridItem(.flexible(), spacing: 12), GridItem(.flexible())], spacing: 12) {
                    ForEach(LanguagePair.popular, id: \.self) { pair in
                        Button {
                            open(pair)
                        } label: {
                            PairTile(pair: pair)
                        }
                        .buttonStyle(PressScaleStyle())
                    }
                }
            }
            section("Phrases") {
                phraseList(Phrasebook.quick)
            }
        }
    }

    // MARK: Results

    private var results: some View {
        Group {
            if !languages.isEmpty {
                section("Languages") {
                    VStack(spacing: 0) {
                        ForEach(languages) { language in
                            Button {
                                model.setLanguage(language, for: .target)
                                router.tab = .interpret
                            } label: {
                                LanguageRow(language: language, isSelected: language == model.pair.target)
                                    .padding(.horizontal, 14)
                                    .padding(.vertical, 8)
                            }
                            .buttonStyle(.plain)
                            if language != languages.last {
                                Divider().padding(.leading, 66)
                            }
                        }
                    }
                    .orisTile()
                }
            }
            if !phrases.isEmpty {
                section("Phrases") {
                    phraseList(phrases)
                }
            }
        }
    }

    // MARK: Pieces

    private func section(_ title: String, @ViewBuilder content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title)
                .font(.orisLabel(.footnote, weight: .bold))
                .foregroundStyle(.secondary)
                .padding(.leading, 4)
            content()
        }
    }

    private func phraseList(_ phrases: [Phrase]) -> some View {
        VStack(spacing: 0) {
            ForEach(phrases) { phrase in
                Button {
                    model.say(phrase)
                    router.tab = .interpret
                } label: {
                    HStack(spacing: 12) {
                        Sticker(phrase.emoji, size: 28, tilt: -6)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(phrase.title)
                                .font(.orisLabel(.body, weight: .semibold))
                                .foregroundStyle(OrisTheme.ink)
                            Text(verbatim: Phrasebook.text(phrase.id, in: .english))
                                .font(.orisDisplay(.subheadline, weight: .regular))
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                        }
                        Spacer()
                        Image(systemName: "arrow.up.forward")
                            .font(.footnote.weight(.bold))
                            .foregroundStyle(.tertiary)
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 9)
                    .contentShape(.rect)
                }
                .buttonStyle(.plain)
                if phrase != phrases.last {
                    Divider().padding(.leading, 66)
                }
            }
        }
        .orisTile()
    }

    private func open(_ pair: LanguagePair) {
        guard !model.isListening else { return }
        model.pair = pair
        router.tab = .interpret
    }
}

private struct PairTile: View {
    let pair: LanguagePair

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ZStack {
                Sticker(pair.source.flag, size: 34, tilt: -10, floats: true)
                    .offset(x: -14)
                Sticker(pair.target.flag, size: 34, tilt: 9, floats: true)
                    .offset(x: 16, y: 4)
            }
            .frame(width: 84, height: 52)

            VStack(alignment: .leading, spacing: 0) {
                Text(pair.source.name)
                    .foregroundStyle(OrisTheme.ink)
                Text("↔\u{FE0E} \(pair.target.name)")
                    .foregroundStyle(.secondary)
            }
            .font(.orisLabel(.subheadline, weight: .bold))
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .orisTile()
    }
}
