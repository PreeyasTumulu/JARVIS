"""Hindi letters as people type them in a chat: "नोटपैड खोलो" is "notepad kholo" (ADR-173).

Not a scholar's transcription. It is for reading on the notch, for messages, and for the rules in
core/hinglish.py, which then need to know one script only. An "a" that is written but not spoken
goes ("karana" is "karna"), and an English word in Hindi letters comes back in English.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j",
    "झ": "jh", "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t",
    "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh",
    "म": "m", "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v", "श": "sh", "ष": "sh",
    "स": "s", "ह": "h",
}  # fmt: skip
_WITH_DOT = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "d", "ढ": "dh", "फ": "f", "य": "y"}
_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e",
    "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e", "ऎ": "e", "ऒ": "o",
}  # fmt: skip
_SIGNS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri", "े": "e", "ै": "ai",
    "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e", "ॆ": "e", "ॊ": "o",
}  # fmt: skip
_NUKTA, _VIRAMA, _NASAL, _BREATH = "़", "्", "ंँ", "ः"
_SHORT = {"aa": "a", "ee": "i", "oo": "u"}  # long vowels are written long at the start of a word
_DIGITS = str.maketrans("०१२३४५६७८९।॥", "0123456789..")
_WORD = re.compile(r"[\u0900-\u0963\u0970-\u097f\u200c\u200d]+")

# Written differently in every chat than letter by letter.
_USUAL = {
    "मैं": "main", "में": "mein", "है": "hai", "हैं": "hain", "नहीं": "nahi", "हूँ": "hoon",
    "हूं": "hoon", "यह": "yeh", "वह": "woh", "भाई": "bhai", "छह": "chhe", "छः": "chhe",
    "वाला": "wala", "वाली": "wali", "वाले": "wale", "यहाँ": "yahan", "यहां": "yahan",
    "कहाँ": "kahan", "कहां": "kahan", "वहाँ": "wahan", "वहां": "wahan", "मौसम": "mausam",
    "वापस": "wapas", "आवाज": "awaaz", "आवाज़": "awaaz", "दवाई": "dawai", "जवाब": "jawab",
    "नौ": "nau", "सवा": "sawa", "सवाल": "sawal", "वो": "wo", "वक्त": "waqt", "अभी": "abhi",
}  # fmt: skip
# English words, as Hindi writes them. Names of apps that are not here are found by their sound.
_ENGLISH = {
    "notepad": "नोटपैड नोटपेड", "volume": "वॉल्यूम वॉल्युम वोल्यूम वाल्यूम", "youtube": "यूट्यूब यूटयूब यूट्युब",
    "whatsapp": "व्हाट्सएप व्हाट्सऐप व्हाट्सअप वॉट्सएप वॉट्सऐप वाट्सएप व्हाट्सप्प", "chrome": "क्रोम",
    "brave": "ब्रेव", "music": "म्यूजिक म्यूज़िक", "song": "सॉन्ग सांग", "video": "वीडियो विडियो वीडीओ",
    "timer": "टाइमर", "minute": "मिनट मिनिट", "second": "सेकंड सेकेंड सैकंड", "alarm": "अलार्म",
    "screenshot": "स्क्रीनशॉट", "screen": "स्क्रीन", "shot": "शॉट", "message": "मैसेज मेसेज", "call": "कॉल काल",
    "phone": "फोन फ़ोन", "laptop": "लैपटॉप", "computer": "कंप्यूटर कम्प्यूटर", "brightness": "ब्राइटनेस",
    "tab": "टैब", "browser": "ब्राउज़र ब्राउजर", "settings": "सेटिंग्स सेटिंग", "file": "फाइल फ़ाइल",
    "folder": "फोल्डर फ़ोल्डर", "downloads": "डाउनलोड्स डाउनलोड", "email": "ईमेल इमेल", "mail": "मेल",
    "calculator": "कैलकुलेटर कैल्कुलेटर", "spotify": "स्पॉटिफाई स्पॉटीफाई स्पोटिफाई स्पोटीफाई स्पॉटिफ़ाई",
    "google": "गूगल", "search": "सर्च", "open": "ओपन", "close": "क्लोज क्लोज़", "play": "प्ले",
    "pause": "पॉज पॉज़", "stop": "स्टॉप", "next": "नेक्स्ट", "previous": "प्रीवियस", "lock": "लॉक",
    "mute": "म्यूट", "unmute": "अनम्यूट", "meeting": "मीटिंग", "calendar": "कैलेंडर कैलेण्डर",
    "notification": "नोटिफिकेशन", "notifications": "नोटिफिकेशंस नोटिफिकेशन्स", "reminder": "रिमाइंडर",
    "battery": "बैटरी", "wifi": "वाईफाई वाइफाइ वाईफ़ाई", "bluetooth": "ब्लूटूथ", "page": "पेज",
    "new": "न्यू", "time": "टाइम", "date": "डेट", "weather": "वेदर", "full": "फुल फ़ुल", "mode": "मोड",
    "dark": "डार्क", "light": "लाइट", "claude": "क्लॉड क्लाउड", "excel": "एक्सेल", "word": "वर्ड",
    "paint": "पेंट पेन्ट", "scroll": "स्क्रॉल", "refresh": "रिफ्रेश", "minimize": "मिनिमाइज मिनिमाइज़",
    "maximize": "मैक्सिमाइज मैक्सिमाइज़", "delete": "डिलीट", "copy": "कॉपी", "paste": "पेस्ट", "save": "सेव",
    "type": "टाइप", "send": "सेंड", "set": "सेट", "start": "स्टार्ट", "off": "ऑफ ऑफ़", "on": "ऑन",
    "percent": "परसेंट प्रतिशत", "chat": "चैट", "group": "ग्रुप", "report": "रिपोर्ट", "note": "नोट",
    "notes": "नोट्स", "jarvis": "जार्विस जारविस", "undo": "अनडू", "please": "प्लीज प्लीज़", "photo": "फोटो फ़ोटो",
    "photos": "फोटोज", "app": "ऐप एप", "good": "गुड", "morning": "मॉर्निंग", "late": "लेट", "today": "टुडे",
    "download": "डाउनलोड", "restart": "रीस्टार्ट", "shutdown": "शटडाउन", "gmail": "जीमेल", "desktop": "डेस्कटॉप",
    "window": "विंडो", "speed": "स्पीड", "schedule": "शेड्यूल", "office": "ऑफिस ऑफ़िस", "bank": "बैंक",
    "doctor": "डॉक्टर", "class": "क्लास", "okay": "ओके", "joke": "जोक", "news": "न्यूज न्यूज़", "yes": "यस", "no": "नो", "sorry": "सॉरी",
}  # fmt: skip


def _plain(word: str) -> str:
    """One way to write what Unicode allows several of."""
    return unicodedata.normalize("NFC", word).replace("\u200c", "").replace("\u200d", "")


_KNOWN = {_plain(word): said for word, said in _USUAL.items()} | {
    _plain(word): english for english, words in _ENGLISH.items() for word in words.split()
}


def in_hindi_letters(text: str) -> bool:
    return _WORD.search(text) is not None


@lru_cache(maxsize=4096)
def _word(word: str) -> str:
    known = _KNOWN.get(_plain(word))
    if known is not None:
        return known
    # [consonant, vowel, nasal]; the vowel "" was taken away on purpose, None is the "a" that is
    # not written.
    units: list[list[str | None]] = []
    for ch in _plain(word):
        if ch in _CONSONANTS:
            units.append([_CONSONANTS[ch], None, ""])
        elif ch in _VOWELS:
            units.append(["", _VOWELS[ch], ""])
        elif units and ch == _NUKTA:
            letter = next((c for c, said in _CONSONANTS.items() if said == units[-1][0]), "")
            units[-1][0] = _WITH_DOT.get(letter, units[-1][0])
        elif units and ch in _SIGNS:
            units[-1][1] = _SIGNS[ch]
        elif units and ch == _VIRAMA:
            units[-1][1] = ""
        elif units and ch in _NASAL:
            units[-1][2] = "n"
        elif units and ch == _BREATH:
            units[-1][2] = "h"
    if not units:
        return ""
    if len(units) > 1 and units[-1][1] is None and not units[-1][2]:
        spoken = units[-2][1] == "" and units[-1][0] in ("r", "y", "v")
        units[-1][1] = "a" if spoken else ""  # "aaj", not "aaja", but "Chaitanya"
    for at in range(len(units) - 2, 0, -1):  # "karna", not "karana"
        before, here, after = units[at - 1], units[at], units[at + 1]
        alone = before[1] != "" and not before[2] and after[1] != ""
        if here[1] is None and not here[2] and alone:
            here[1] = ""
    out = []
    for at, (consonant, vowel, nasal) in enumerate(units):
        vowel = "a" if vowel is None else vowel
        if at or (len(units) == 1 and not nasal):
            vowel = _SHORT.get(vowel, vowel)
        if nasal == "n" and at + 1 < len(units) and (units[at + 1][0] or "")[:1] in "pbm":
            nasal = "m"
        out.append(f"{consonant}{vowel}{nasal}")
    return "".join(out)


def roman(text: str) -> str:
    """The text with its Hindi words in Latin letters, and everything else as it was."""
    if text.isascii():
        return text
    return _WORD.sub(lambda match: _word(match[0]), _plain(text).translate(_DIGITS))
