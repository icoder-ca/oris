import Foundation

/// Names a finished conversation from what was said in it.
///
/// The keyword namer is the on-device first pass: instant, free, and works
/// offline. Once the backend is in, an LLM namer can sit behind the same
/// protocol and return a sharper title from the transcript.
protocol SessionNamer {
    func title(for turns: [Turn], pair: LanguagePair, endedAt date: Date) -> String
}

/// Spots the topics a conversation touched, in any of its languages, and
/// names it after the two strongest, with the date: "Prices & directions · Dec 5".
struct KeywordSessionNamer: SessionNamer {
    private struct Topic {
        let name: String
        let words: [String]
    }

    /// Greetings come first so they lose ties: almost every conversation
    /// opens with one, so they only name a session that had nothing else.
    private static let topics: [Topic] = [
        Topic(name: "Greetings", words: ["hello", "how are you", "مرحب", "السلام", "کیسے", "hola", "bonjour", "你好", "नमस्ते", "merhaba"]),
        Topic(name: "Prices", words: ["how much", "price", "cost", "pay", "كم", "سعر", "قیمت", "ریال", "precio", "cuánto", "prix", "combien", "多少钱", "价格", "कीमत", "fiyat", "ne kadar"]),
        Topic(name: "Directions", words: ["where is", "station", "street", "turn left", "turn right", "أين", "محطة", "شارع", "کہاں", "اسٹیشن", "dónde", "estación", "où est", "gare", "哪里", "车站", "कहाँ", "स्टेशन", "nerede", "istasyon"]),
        Topic(name: "Pharmacy", words: ["pharmacy", "medicine", "صيدلية", "دواء", "فارمیسی", "دوا", "farmacia", "pharmacie", "药店", "फार्मेसी", "eczane"]),
        Topic(name: "Food", words: ["menu", "restaurant", "food", "eat", "قائمة", "مطعم", "طعام", "مینو", "کھانا", "menú", "restaurante", "carte", "菜单", "餐厅", "मेनू", "खाना", "menü", "yemek"]),
        Topic(name: "Doctor", words: ["doctor", "hospital", "pain", "طبيب", "مستشفى", "ڈاکٹر", "ہسپتال", "médico", "médecin", "医生", "医院", "डॉक्टर", "doktor", "hastane"]),
        Topic(name: "Taxi", words: ["taxi", "airport", "تاكسي", "مطار", "ٹیکسی", "ایئرپورٹ", "aeropuerto", "aéroport", "出租车", "机场", "टैक्सी", "taksi", "havalimanı"]),
        Topic(name: "Hotel", words: ["hotel", "room", "check in", "فندق", "غرفة", "ہوٹل", "کمرہ", "habitación", "chambre", "酒店", "房间", "होटल", "otel", "oda"]),
    ]

    func title(for turns: [Turn], pair: LanguagePair, endedAt date: Date) -> String {
        let text = turns.map { "\($0.source) \($0.translation)" }.joined(separator: " ").lowercased()

        let scored = Self.topics.enumerated().compactMap { index, topic -> (Int, Int, String)? in
            let hits = topic.words.reduce(0) { $0 + text.components(separatedBy: $1).count - 1 }
            return hits > 0 ? (hits, index, topic.name) : nil
        }
        var ranked = scored.sorted { ($0.0, $0.1) > ($1.0, $1.1) }.map(\.2)
        if ranked.count > 1 { ranked.removeAll { $0 == "Greetings" } }

        let subject: String = switch ranked.count {
        case 0: "\(pair.source.name) & \(pair.target.name) chat"
        case 1: ranked[0]
        default: "\(ranked[0]) & \(ranked[1].lowercased())"
        }
        return "\(subject) · \(date.formatted(.dateTime.month(.abbreviated).day()))"
    }
}
