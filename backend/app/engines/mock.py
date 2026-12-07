"""MockEngine: a deterministic scripted conversation, no network.

Paced only by how much audio has been received: one new word per
`ms_per_word` of audio (300 ms by default), whatever the audio contains
(silence works). The same audio always produces the same events, so tests
can assert exact output and the iOS app can be demoed against a local
server.

Timeline of one turn with N words, in ticks of `ms_per_word`:
    ticks 1..N   one more word each (non-final snapshot + speech activity)
    tick  N+1    pause
    tick  N+2    the final snapshot (full source and translation)
    tick  N+3    gap, then the next line starts
The translation trails the speech by one word until the turn is final.

`target: "auto"` (v1.1): the other person speaks Japanese (English when the
user's own language is Japanese). Until their first turn is final, "you"
turns have an empty translation and `to: "auto"`; right after it the engine
emits `Detected` and every later turn uses that language as the target.
`hints` are accepted and ignored.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from typing import AsyncIterator, Optional, Sequence

from .base import (
    MODE_LISTEN,
    SPEAKER_THEM,
    SPEAKER_YOU,
    TARGET_AUTO,
    Detected,
    EngineEvent,
    SpeechActivity,
    StreamParams,
    Turn,
)

# Four lines of one small exchange, in every catalog language.
# Lines 0 and 2 are said by "you", lines 1 and 3 by "them".
PHRASES: dict[str, tuple[str, str, str, str]] = {
    "en": (
        "Hello, could you help me find the train station?",
        "Of course. Go straight ahead and turn left at the corner.",
        "Thank you. How long does it take to walk there?",
        "About ten minutes. Have a nice day!",
    ),
    "ar": (
        "مرحبا، هل يمكنك مساعدتي في العثور على محطة القطار؟",
        "بالطبع. امش مباشرة ثم انعطف يسارا عند الزاوية.",
        "شكرا لك. كم من الوقت يستغرق المشي إلى هناك؟",
        "حوالي عشر دقائق. أتمنى لك يوما سعيدا!",
    ),
    "ur": (
        "السلام علیکم، کیا آپ ٹرین اسٹیشن ڈھونڈنے میں میری مدد کر سکتے ہیں؟",
        "جی بالکل۔ سیدھے جائیں اور کونے پر بائیں مڑ جائیں۔",
        "شکریہ۔ وہاں پیدل جانے میں کتنا وقت لگتا ہے؟",
        "تقریباً دس منٹ۔ آپ کا دن اچھا گزرے!",
    ),
    "es": (
        "Hola, ¿podría ayudarme a encontrar la estación de tren?",
        "Por supuesto. Siga recto y gire a la izquierda en la esquina.",
        "Gracias. ¿Cuánto se tarda en llegar caminando?",
        "Unos diez minutos. ¡Que tenga un buen día!",
    ),
    "fr": (
        "Bonjour, pourriez-vous m'aider à trouver la gare ?",
        "Bien sûr. Allez tout droit et tournez à gauche au coin.",
        "Merci. Combien de temps faut-il pour y aller à pied ?",
        "Environ dix minutes. Bonne journée !",
    ),
    "zh": (
        "你好，能帮我找一下火车站吗？",
        "当然可以。一直往前走，在拐角处左转。",
        "谢谢。走到那里要多长时间？",
        "大约十分钟。祝你今天愉快！",
    ),
    "yue": (
        "你好，可唔可以幫我搵火車站呀？",
        "梗係得啦。一直行，喺轉角位轉左。",
        "唔該晒。行過去要幾耐呀？",
        "大約十分鐘。祝你有愉快嘅一日！",
    ),
    "hi": (
        "नमस्ते, क्या आप रेलवे स्टेशन ढूँढने में मेरी मदद कर सकते हैं?",
        "ज़रूर। सीधे जाइए और कोने पर बाएँ मुड़ जाइए।",
        "धन्यवाद। वहाँ पैदल जाने में कितना समय लगता है?",
        "लगभग दस मिनट। आपका दिन शुभ हो!",
    ),
    "tr": (
        "Merhaba, tren istasyonunu bulmama yardım eder misiniz?",
        "Tabii ki. Düz gidin ve köşeden sola dönün.",
        "Teşekkür ederim. Oraya yürümek ne kadar sürer?",
        "Yaklaşık on dakika. İyi günler!",
    ),
    "de": (
        "Hallo, könnten Sie mir helfen, den Bahnhof zu finden?",
        "Natürlich. Gehen Sie geradeaus und biegen Sie an der Ecke links ab.",
        "Danke. Wie lange dauert es, dorthin zu laufen?",
        "Etwa zehn Minuten. Einen schönen Tag noch!",
    ),
    "pt": (
        "Olá, poderia me ajudar a encontrar a estação de trem?",
        "Claro. Siga em frente e vire à esquerda na esquina.",
        "Obrigado. Quanto tempo leva para ir a pé até lá?",
        "Cerca de dez minutos. Tenha um bom dia!",
    ),
    "ja": (
        "こんにちは、駅を探すのを手伝っていただけますか？",
        "もちろんです。まっすぐ進んで、角を左に曲がってください。",
        "ありがとうございます。そこまで歩いてどのくらいかかりますか？",
        "十分くらいです。良い一日を！",
    ),
    "ko": (
        "안녕하세요, 기차역 찾는 것을 도와주실 수 있나요?",
        "물론이죠. 곧장 가다가 모퉁이에서 왼쪽으로 도세요.",
        "감사합니다. 거기까지 걸어서 얼마나 걸리나요?",
        "십 분 정도 걸려요. 좋은 하루 보내세요!",
    ),
    "id": (
        "Halo, bisakah Anda membantu saya menemukan stasiun kereta?",
        "Tentu. Jalan lurus lalu belok kiri di tikungan.",
        "Terima kasih. Berapa lama jalan kaki ke sana?",
        "Sekitar sepuluh menit. Semoga harimu menyenangkan!",
    ),
    "bn": (
        "হ্যালো, আপনি কি আমাকে রেলস্টেশন খুঁজে পেতে সাহায্য করতে পারেন?",
        "অবশ্যই। সোজা যান এবং মোড়ে বাঁ দিকে ঘুরুন।",
        "ধন্যবাদ। সেখানে হেঁটে যেতে কত সময় লাগে?",
        "প্রায় দশ মিনিট। আপনার দিনটি ভালো কাটুক!",
    ),
    "fa": (
        "سلام، می‌توانید کمکم کنید ایستگاه قطار را پیدا کنم؟",
        "البته. مستقیم بروید و سر نبش به چپ بپیچید.",
        "متشکرم. پیاده تا آنجا چقدر طول می‌کشد؟",
        "حدود ده دقیقه. روز خوبی داشته باشید!",
    ),
    "ru": (
        "Здравствуйте, не могли бы вы помочь мне найти вокзал?",
        "Конечно. Идите прямо и на углу поверните налево.",
        "Спасибо. Сколько времени идти туда пешком?",
        "Около десяти минут. Хорошего дня!",
    ),
    "az": (
        "Salam, qatar stansiyasını tapmağa kömək edə bilərsinizmi?",
        "Əlbəttə. Düz gedin və küncdən sola dönün.",
        "Təşəkkür edirəm. Ora piyada getmək nə qədər vaxt aparır?",
        "Təxminən on dəqiqə. Gününüz xoş keçsin!",
    ),
    "af": (
        "Hallo, kan jy my help om die treinstasie te vind?",
        "Natuurlik. Gaan reguit aan en draai links by die hoek.",
        "Dankie. Hoe lank neem dit om soontoe te stap?",
        "Omtrent tien minute. Geniet jou dag!",
    ),
}

_UNSPACED = frozenset({"zh", "yue", "ja"})  # written without spaces between words
AUTO_LANGUAGE = "ja"  # what `target: "auto"` detects...
AUTO_LANGUAGE_FOR_JA = "en"  # ...unless the user's own language is Japanese
_END = object()


@dataclass(frozen=True)
class MockLine:
    speaker: str  # you | them
    text: str  # what is said (in the speaker's language)
    translation: str
    from_lang: Optional[str] = None  # default: source for "you", target for "them"
    to_lang: Optional[str] = None


def _pieces(text: str, lang: Optional[str]) -> tuple[list[str], str]:
    """Split into word-sized pieces and the joiner that puts them back."""
    if lang in _UNSPACED:
        return [text[i : i + 2] for i in range(0, len(text), 2)], ""
    return text.split(), " "


def auto_language(params: StreamParams) -> str:
    return AUTO_LANGUAGE_FOR_JA if params.source == AUTO_LANGUAGE else AUTO_LANGUAGE


def default_script(params: StreamParams) -> list[MockLine]:
    mine = PHRASES.get(params.source, PHRASES["en"])
    target = auto_language(params) if params.target == TARGET_AUTO else params.target
    theirs = PHRASES.get(target, PHRASES["en"])
    if params.mode == MODE_LISTEN:
        # only the other side is heard: every line is "them", into `source`
        return [MockLine(SPEAKER_THEM, theirs[i], mine[i]) for i in range(4)]
    return [
        MockLine(SPEAKER_YOU if i % 2 == 0 else SPEAKER_THEM, (mine if i % 2 == 0 else theirs)[i],
                 (theirs if i % 2 == 0 else mine)[i])
        for i in range(4)
    ]


class MockStream:
    def __init__(
        self, params: StreamParams, script: Sequence[MockLine], ms_per_word: int, loop: bool
    ) -> None:
        self._params = params
        self._script = list(script)
        self._loop = loop
        self._bytes_per_tick = max(
            2, params.sample_rate * 2 * params.channels * ms_per_word // 1000
        )
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._buffered = 0  # bytes not yet turned into a tick
        self._line = 0  # index into the (looping) script
        self._step = 0  # tick within the current line
        self._turn_no = 0
        self._turn_id: Optional[str] = None
        self._words_out = 0
        self._done = not self._script
        self._closed = False
        # target "auto": None until the first "them" turn is final
        self._auto = params.target == TARGET_AUTO
        self._detected: Optional[str] = None

    # ---- script helpers

    def _langs(self, line: MockLine) -> tuple[str, str]:
        target = self._params.target
        if self._auto:
            if line.speaker == SPEAKER_YOU:
                target = self._detected or TARGET_AUTO  # not known yet: nothing to translate into
            else:
                target = self._detected or auto_language(self._params)
        if line.speaker == SPEAKER_YOU:
            default = (self._params.source, target)
        else:
            default = (target, self._params.source)
        return line.from_lang or default[0], line.to_lang or default[1]

    def _detect(self, turn: Turn) -> list[EngineEvent]:
        """After the first final "them" turn of an auto stream: announce its language."""
        if not self._auto or self._detected is not None or turn.speaker != SPEAKER_THEM:
            return []
        self._detected = turn.from_lang
        return [Detected(turn.from_lang)]

    def _new_turn_id(self) -> str:
        self._turn_no += 1
        if self._params.stream_id:
            return str(uuid.uuid5(uuid.NAMESPACE_OID, f"{self._params.stream_id}:{self._turn_no}"))
        return str(uuid.uuid4())

    def _snapshot(self, line: MockLine, words: int, final: bool) -> Turn:
        from_lang, to_lang = self._langs(line)
        src, src_join = _pieces(line.text, from_lang)
        dst, dst_join = _pieces(line.translation, to_lang)
        if to_lang == TARGET_AUTO:
            dst = []  # the other language is not known yet
        if final and words >= len(src):
            shown = len(dst)
        elif final:  # cut short by finish(): translate what was said
            shown = -(-words * len(dst) // len(src))
        else:  # live: the translation trails by one word
            shown = (words - 1) * len(dst) // len(src)
        assert self._turn_id is not None
        return Turn(
            id=self._turn_id,
            speaker=line.speaker,
            from_lang=from_lang,
            to_lang=to_lang,
            source=src_join.join(src[:words]),
            translation=dst_join.join(dst[:shown]),
            final=final,
        )

    def _tick(self) -> list[EngineEvent]:
        if self._done:
            return []
        line = self._script[self._line % len(self._script)]
        n_words = len(_pieces(line.text, self._langs(line)[0])[0])
        self._step += 1
        if self._step <= n_words:
            if self._step == 1:
                self._turn_id = self._new_turn_id()
            self._words_out = self._step
            return [SpeechActivity(), self._snapshot(line, self._step, final=False)]
        if self._step == n_words + 2:
            turn = self._snapshot(line, n_words, final=True)
            self._turn_id = None
            self._words_out = 0
            return [turn, *self._detect(turn)]
        if self._step >= n_words + 3:
            self._line += 1
            self._step = 0
            if not self._loop and self._line >= len(self._script):
                self._done = True
        return []

    # ---- EngineStream

    async def send_audio(self, pcm: bytes) -> None:
        if self._closed:
            return
        self._buffered += len(pcm)
        while self._buffered >= self._bytes_per_tick:
            self._buffered -= self._bytes_per_tick
            for event in self._tick():
                await self._queue.put(event)

    async def finish(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._turn_id is not None and self._words_out > 0:
            line = self._script[self._line % len(self._script)]
            turn = self._snapshot(line, self._words_out, final=True)
            await self._queue.put(turn)
            for event in self._detect(turn):
                await self._queue.put(event)
            self._turn_id = None
        await self._queue.put(_END)

    async def events(self) -> AsyncIterator[EngineEvent]:
        while True:
            item = await self._queue.get()
            if item is _END:
                return
            yield item

    async def aclose(self) -> None:
        self._closed = True
        while True:  # make room, then wake any reader
            try:
                self._queue.put_nowait(_END)
                return
            except asyncio.QueueFull:
                self._queue.get_nowait()


class MockEngine:
    name = "mock"
    auto_target = True

    def supports(self, params: StreamParams) -> bool:
        return True

    def __init__(
        self,
        script: Optional[Sequence[MockLine]] = None,
        *,
        ms_per_word: int = 300,
        loop: bool = True,
    ) -> None:
        self._script = list(script) if script is not None else None
        self._ms_per_word = ms_per_word
        self._loop = loop

    async def open(self, params: StreamParams) -> MockStream:
        script = self._script if self._script is not None else default_script(params)
        return MockStream(params, script, self._ms_per_word, self._loop)

    async def aclose(self) -> None:
        return None
