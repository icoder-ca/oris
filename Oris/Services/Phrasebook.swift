import Foundation

/// A tiny offline phrasebook. It powers the phrase stickers and gives the
/// demo engine something true to say until the cloud models are wired in.
nonisolated struct Phrase: Identifiable, Hashable, Sendable {
    let id: String
    let emoji: String
    let title: String
}

nonisolated enum Phrasebook {
    static let quick: [Phrase] = [
        Phrase(id: "hello", emoji: "👋", title: "Say hello"),
        Phrase(id: "thanks", emoji: "🙏", title: "Thank you"),
        Phrase(id: "howMuch", emoji: "💸", title: "How much?"),
        Phrase(id: "whereIs", emoji: "💊", title: "Find a pharmacy"),
        Phrase(id: "menu", emoji: "🍽️", title: "See the menu"),
        Phrase(id: "taxi", emoji: "🚕", title: "Take me here"),
        Phrase(id: "doctor", emoji: "🩺", title: "I need a doctor"),
    ]

    /// The scripted exchange the demo engine plays back.
    static let demoConversation: [(speaker: Speaker, key: String)] = [
        (.you, "hello"),
        (.them, "fine"),
        (.you, "howMuch"),
        (.them, "price"),
        (.you, "whereIs"),
        (.them, "directions"),
        (.you, "thanks"),
    ]

    static func text(_ key: String, in language: Language) -> String {
        lines[key]?[language.id] ?? lines[key]?["en"] ?? ""
    }

    private static let lines: [String: [String: String]] = [
        // The invitation on an empty Home, shown in each language of the pair.
        "prompt": [
            "en": "What would you like to say?",
            "ar": "ماذا تريد أن تقول؟",
            "ur": "آپ کیا کہنا چاہتے ہیں؟",
            "es": "¿Qué te gustaría decir?",
            "fr": "Que voulez-vous dire ?",
            "zh": "你想说什么？",
            "hi": "आप क्या कहना चाहते हैं?",
            "tr": "Ne söylemek istersiniz?",
            "de": "Was möchten Sie sagen?",
            "pt": "O que você gostaria de dizer?",
            "id": "Apa yang ingin Anda katakan?",
            "ja": "何と言いたいですか？",
            "ko": "무엇을 말하고 싶으세요?",
            "ru": "Что вы хотите сказать?",
            "fa": "چه می‌خواهید بگویید؟",
            "bn": "আপনি কী বলতে চান?",
        ],
        "hello": [
            "en": "Hello! How are you?",
            "ar": "مرحباً! كيف حالك؟",
            "ur": "السلام علیکم! آپ کیسے ہیں؟",
            "es": "¡Hola! ¿Cómo estás?",
            "fr": "Bonjour ! Comment allez-vous ?",
            "zh": "你好！你好吗？",
            "hi": "नमस्ते! आप कैसे हैं?",
            "tr": "Merhaba! Nasılsınız?",
        ],
        "fine": [
            "en": "I'm well, thank you. Welcome!",
            "ar": "أنا بخير، شكراً لك. أهلاً وسهلاً!",
            "ur": "میں ٹھیک ہوں، شکریہ۔ خوش آمدید!",
            "es": "Estoy bien, gracias. ¡Bienvenido!",
            "fr": "Je vais bien, merci. Bienvenue !",
            "zh": "我很好，谢谢。欢迎！",
            "hi": "मैं ठीक हूँ, धन्यवाद। स्वागत है!",
            "tr": "İyiyim, teşekkürler. Hoş geldiniz!",
        ],
        "thanks": [
            "en": "Thank you so much.",
            "ar": "شكراً جزيلاً.",
            "ur": "بہت بہت شکریہ۔",
            "es": "Muchas gracias.",
            "fr": "Merci beaucoup.",
            "zh": "非常感谢。",
            "hi": "बहुत-बहुत धन्यवाद।",
            "tr": "Çok teşekkür ederim.",
        ],
        "howMuch": [
            "en": "How much does this cost?",
            "ar": "كم سعر هذا؟",
            "ur": "اس کی قیمت کیا ہے؟",
            "es": "¿Cuánto cuesta esto?",
            "fr": "Combien ça coûte ?",
            "zh": "这个多少钱？",
            "hi": "इसकी कीमत क्या है?",
            "tr": "Bu ne kadar?",
        ],
        "price": [
            "en": "Two hundred, but for you, one fifty.",
            "ar": "مئتان، لكن لك أنت مئة وخمسون.",
            "ur": "دو سو، لیکن آپ کے لیے ڈیڑھ سو۔",
            "es": "Doscientos, pero para ti, ciento cincuenta.",
            "fr": "Deux cents, mais pour vous, cent cinquante.",
            "zh": "两百，不过给你算一百五。",
            "hi": "दो सौ, लेकिन आपके लिए डेढ़ सौ।",
            "tr": "İki yüz, ama size yüz elli olur.",
        ],
        "whereIs": [
            "en": "Where is the nearest pharmacy?",
            "ar": "أين أقرب صيدلية؟",
            "ur": "قریب ترین فارمیسی کہاں ہے؟",
            "es": "¿Dónde está la farmacia más cercana?",
            "fr": "Où est la pharmacie la plus proche ?",
            "zh": "最近的药店在哪里？",
            "hi": "सबसे नज़दीकी दवा की दुकान कहाँ है?",
            "tr": "En yakın eczane nerede?",
        ],
        "directions": [
            "en": "Straight ahead, then left at the mosque.",
            "ar": "على طول، ثم يساراً عند المسجد.",
            "ur": "سیدھا جائیں، پھر مسجد کے پاس بائیں مڑ جائیں۔",
            "es": "Todo recto y luego a la izquierda en la mezquita.",
            "fr": "Tout droit, puis à gauche à la mosquée.",
            "zh": "一直往前走，到清真寺左转。",
            "hi": "सीधे जाइए, फिर मस्जिद के पास बाएँ मुड़िए।",
            "tr": "Dümdüz gidin, camiden sola dönün.",
        ],
        "menu": [
            "en": "Could we see the menu, please?",
            "ar": "هل يمكننا رؤية قائمة الطعام من فضلك؟",
            "ur": "کیا ہم مینو دیکھ سکتے ہیں؟",
            "es": "¿Podemos ver el menú, por favor?",
            "fr": "Pouvons-nous voir la carte, s'il vous plaît ?",
            "zh": "请给我们看一下菜单好吗？",
            "hi": "क्या हम मेन्यू देख सकते हैं?",
            "tr": "Menüyü görebilir miyiz lütfen?",
        ],
        "doctor": [
            "en": "I need a doctor.",
            "ar": "أحتاج إلى طبيب.",
            "ur": "مجھے ڈاکٹر کی ضرورت ہے۔",
            "es": "Necesito un médico.",
            "fr": "J'ai besoin d'un médecin.",
            "zh": "我需要看医生。",
            "hi": "मुझे डॉक्टर की ज़रूरत है।",
            "tr": "Bir doktora ihtiyacım var.",
        ],
        "taxi": [
            "en": "Please take me to this address.",
            "ar": "من فضلك خذني إلى هذا العنوان.",
            "ur": "براہِ کرم مجھے اس پتے پر لے چلیں۔",
            "es": "Por favor, lléveme a esta dirección.",
            "fr": "Emmenez-moi à cette adresse, s'il vous plaît.",
            "zh": "请带我去这个地址。",
            "hi": "कृपया मुझे इस पते पर ले चलिए।",
            "tr": "Lütfen beni bu adrese götürün.",
        ],
    ]
}
