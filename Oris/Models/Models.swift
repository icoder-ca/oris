import Foundation

// MARK: - Language

nonisolated struct Language: Identifiable, Hashable, Sendable {
    /// BCP-47 language code, also used to pick fonts and voices.
    let id: String
    let name: String
    let nativeName: String
    let flag: String
    var isRTL = false
    /// Oris can transcribe speech in this language.
    var canSpeak = true
    /// Oris can read translations aloud in this language.
    var canHear = true
    /// Written without spaces between words.
    var isUnspaced = false

    static let english = Language(id: "en", name: "English", nativeName: "English", flag: "🇺🇸")
    static let arabic = Language(id: "ar", name: "Arabic", nativeName: "العربية", flag: "🇸🇦", isRTL: true)
    static let urdu = Language(id: "ur", name: "Urdu", nativeName: "اردو", flag: "🇵🇰", isRTL: true)
    static let spanish = Language(id: "es", name: "Spanish", nativeName: "Español", flag: "🇪🇸")
    static let french = Language(id: "fr", name: "French", nativeName: "Français", flag: "🇫🇷")
    static let mandarin = Language(id: "zh", name: "Mandarin", nativeName: "中文", flag: "🇨🇳", isUnspaced: true)
    static let hindi = Language(id: "hi", name: "Hindi", nativeName: "हिन्दी", flag: "🇮🇳")
    static let turkish = Language(id: "tr", name: "Turkish", nativeName: "Türkçe", flag: "🇹🇷")

    /// The launch catalog. Capability flags are placeholders until each pair
    /// has been through the clip benchmark; only pairs that pass should ship.
    static let catalog: [Language] = [
        .english, .arabic, .urdu, .spanish, .french, .mandarin, .hindi, .turkish,
        Language(id: "de", name: "German", nativeName: "Deutsch", flag: "🇩🇪"),
        Language(id: "pt", name: "Portuguese", nativeName: "Português", flag: "🇧🇷"),
        Language(id: "ja", name: "Japanese", nativeName: "日本語", flag: "🇯🇵", isUnspaced: true),
        Language(id: "ko", name: "Korean", nativeName: "한국어", flag: "🇰🇷"),
        Language(id: "id", name: "Indonesian", nativeName: "Bahasa Indonesia", flag: "🇮🇩"),
        Language(id: "bn", name: "Bengali", nativeName: "বাংলা", flag: "🇧🇩"),
        Language(id: "fa", name: "Persian", nativeName: "فارسی", flag: "🇮🇷", isRTL: true),
        Language(id: "ru", name: "Russian", nativeName: "Русский", flag: "🇷🇺"),
        Language(id: "az", name: "Azerbaijani", nativeName: "Azərbaycanca", flag: "🇦🇿"),
        Language(id: "af", name: "Afrikaans", nativeName: "Afrikaans", flag: "🇿🇦"),
        Language(id: "yue", name: "Cantonese", nativeName: "廣東話", flag: "🇭🇰", isUnspaced: true),
        Language(id: "it", name: "Italian", nativeName: "Italiano", flag: "🇮🇹"),
        Language(id: "nl", name: "Dutch", nativeName: "Nederlands", flag: "🇳🇱"),
        Language(id: "pl", name: "Polish", nativeName: "Polski", flag: "🇵🇱"),
        Language(id: "uk", name: "Ukrainian", nativeName: "Українська", flag: "🇺🇦"),
        Language(id: "vi", name: "Vietnamese", nativeName: "Tiếng Việt", flag: "🇻🇳"),
        Language(id: "th", name: "Thai", nativeName: "ไทย", flag: "🇹🇭", isUnspaced: true),
        Language(id: "tl", name: "Tagalog", nativeName: "Tagalog", flag: "🇵🇭"),
        Language(id: "ms", name: "Malay", nativeName: "Bahasa Melayu", flag: "🇲🇾"),
        Language(id: "he", name: "Hebrew", nativeName: "עברית", flag: "🇮🇱", isRTL: true),
        Language(id: "el", name: "Greek", nativeName: "Ελληνικά", flag: "🇬🇷"),
        Language(id: "sv", name: "Swedish", nativeName: "Svenska", flag: "🇸🇪"),
        Language(id: "no", name: "Norwegian", nativeName: "Norsk", flag: "🇳🇴"),
        Language(id: "da", name: "Danish", nativeName: "Dansk", flag: "🇩🇰"),
        Language(id: "fi", name: "Finnish", nativeName: "Suomi", flag: "🇫🇮"),
        Language(id: "cs", name: "Czech", nativeName: "Čeština", flag: "🇨🇿"),
        Language(id: "sk", name: "Slovak", nativeName: "Slovenčina", flag: "🇸🇰"),
        Language(id: "hu", name: "Hungarian", nativeName: "Magyar", flag: "🇭🇺"),
        Language(id: "ro", name: "Romanian", nativeName: "Română", flag: "🇷🇴"),
        Language(id: "bg", name: "Bulgarian", nativeName: "Български", flag: "🇧🇬"),
        Language(id: "hr", name: "Croatian", nativeName: "Hrvatski", flag: "🇭🇷"),
        Language(id: "sr", name: "Serbian", nativeName: "Српски", flag: "🇷🇸"),
        Language(id: "sl", name: "Slovenian", nativeName: "Slovenščina", flag: "🇸🇮"),
        Language(id: "ca", name: "Catalan", nativeName: "Català", flag: "🇪🇸"),
        Language(id: "pa", name: "Punjabi", nativeName: "ਪੰਜਾਬੀ", flag: "🇮🇳"),
        Language(id: "gu", name: "Gujarati", nativeName: "ગુજરાતી", flag: "🇮🇳"),
        Language(id: "ta", name: "Tamil", nativeName: "தமிழ்", flag: "🇮🇳"),
        Language(id: "te", name: "Telugu", nativeName: "తెలుగు", flag: "🇮🇳"),
        Language(id: "mr", name: "Marathi", nativeName: "मराठी", flag: "🇮🇳"),
        Language(id: "ml", name: "Malayalam", nativeName: "മലയാളം", flag: "🇮🇳"),
        Language(id: "kn", name: "Kannada", nativeName: "ಕನ್ನಡ", flag: "🇮🇳"),
        Language(id: "sw", name: "Swahili", nativeName: "Kiswahili", flag: "🇰🇪"),
        Language(id: "kk", name: "Kazakh", nativeName: "Қазақша", flag: "🇰🇿"),
        Language(id: "lt", name: "Lithuanian", nativeName: "Lietuvių", flag: "🇱🇹"),
        Language(id: "lv", name: "Latvian", nativeName: "Latviešu", flag: "🇱🇻"),
        Language(id: "et", name: "Estonian", nativeName: "Eesti", flag: "🇪🇪"),
    ]

    func matches(_ query: String) -> Bool {
        name.localizedCaseInsensitiveContains(query)
            || nativeName.localizedCaseInsensitiveContains(query)
            || id.localizedCaseInsensitiveContains(query)
    }
}

nonisolated struct LanguagePair: Hashable, Sendable {
    /// What the person holding the phone speaks.
    var source: Language
    /// What the person across from them speaks.
    var target: Language

    mutating func swap() {
        (source, target) = (target, source)
    }

    static let popular: [LanguagePair] = [
        LanguagePair(source: .arabic, target: .urdu),
        LanguagePair(source: .english, target: .spanish),
        LanguagePair(source: .english, target: .mandarin),
        LanguagePair(source: .urdu, target: .english),
        LanguagePair(source: .hindi, target: .arabic),
        LanguagePair(source: .french, target: .turkish),
    ]
}

nonisolated enum PairSide: String, Identifiable, Sendable {
    case source, target
    var id: String { rawValue }
}

// MARK: - Conversation

nonisolated enum Speaker: String, Sendable {
    case you, them
}

nonisolated enum InterpretMode: String, CaseIterable, Identifiable, Sendable {
    /// Both people talk; Oris works out who is speaking.
    case conversation
    /// One-way captions of the other person.
    case listen

    var id: String { rawValue }
}

nonisolated struct Turn: Identifiable, Hashable, Sendable {
    let id: UUID
    let speaker: Speaker
    let from: Language
    let to: Language
    var source: String
    var translation: String
    var isFinal: Bool
    /// A second pass fixed a mis-hearing after the sentence finished.
    var refined = false
}

nonisolated struct Session: Identifiable, Hashable, Sendable {
    let id: UUID
    let pair: LanguagePair
    let startedAt: Date
    let seconds: Int
    let turns: [Turn]
    /// Named from what was said, with the date: "Prices & directions · Dec 5".
    var title: String = ""

    var preview: String {
        turns.first?.translation ?? ""
    }
}
