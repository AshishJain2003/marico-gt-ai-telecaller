"""Reply-language detection from script + language code maps."""
from __future__ import annotations

import re

LANG_CODES = {"Hindi": "hi-IN", "English": "en-IN", "Tamil": "ta-IN", "Telugu": "te-IN", "Kannada": "kn-IN",
              "Malayalam": "ml-IN", "Marathi": "mr-IN", "Gujarati": "gu-IN", "Bengali": "bn-IN", "Odia": "od-IN",
              "Assamese": "as-IN"}
CODE_TO_LANG = {v: k for k, v in LANG_CODES.items()}

SCRIPTS = [  # (name, start, end, candidate language codes)
    ("devanagari", 0x0900, 0x097F, ["hi-IN", "mr-IN"]),
    ("bengali", 0x0980, 0x09FF, ["bn-IN", "as-IN"]),
    ("gujarati", 0x0A80, 0x0AFF, ["gu-IN"]),
    ("odia", 0x0B00, 0x0B7F, ["od-IN"]),
    ("tamil", 0x0B80, 0x0BFF, ["ta-IN"]),
    ("telugu", 0x0C00, 0x0C7F, ["te-IN"]),
    ("kannada", 0x0C80, 0x0CFF, ["kn-IN"]),
    ("malayalam", 0x0D00, 0x0D7F, ["ml-IN"]),
]
ASSAMESE_MARKERS = {"ৰ", "ৱ"}  # ৰ ৱ
HINGLISH_WORDS = {"haan", "han", "haanji", "nahi", "nahin", "na", "kar", "karo", "karna", "karein", "kijiye", "dijiye", "do", "de", "dedo",
                  "dena", "bhej", "bhejo", "bhejna", "bhai", "hai", "hain", "ho", "hoon", "hu", "tha", "thi", "ka", "ke", "ki", "ko",
                  "mein", "main", "mujhe", "hum", "aap", "kitna", "kitne", "itna", "itne", "bas", "aur", "kya", "kuch", "naya",
                  "bolo", "boliye", "theek", "thik", "sahi", "accha", "acha", "ji", "mat", "abhi", "kal", "wala", "wali", "wale",
                  "chahiye", "chaiye", "maalik", "malik", "baje", "shaam", "subah", "dobara", "pichhle", "pichla", "toot",
                  "aaye", "milega", "baat", "sakte", "rakhta", "rakho", "lena", "hoga", "bilkul", "zyada", "kam", "wapas"}
ENGLISH_WORDS = {"the", "is", "are", "am", "please", "yes", "no", "that", "that's", "thats", "all", "send", "need", "want",
                 "can", "could", "we", "continue", "english", "i", "i'm", "im", "my", "it", "this", "make", "actually", "add",
                 "also", "what", "how", "much", "me", "tomorrow", "nothing", "time", "last", "were", "was", "broken", "two",
                 "boxes", "pieces", "you", "your", "let's", "lets", "confirm", "correct", "thanks", "thank", "busy", "call",
                 "later", "today", "right", "fine", "sure", "of", "and", "for", "with", "don't", "dont", "not", "any"}


def detect_script_language(text: str, tie_break: list[str | None]) -> str:
    """Return a language code for TTS. tie_break: ordered preferences (e.g. last user lang, preferred lang)."""
    counts: dict[str, int] = {}
    latin = 0
    for ch in text:
        o = ord(ch)
        if ("a" <= ch.lower() <= "z"):
            latin += 1
            continue
        for name, a, b, _ in SCRIPTS:
            if a <= o <= b:
                counts[name] = counts.get(name, 0) + 1
                break
    total = latin + sum(counts.values())
    if not total:
        return next((t for t in tie_break if t), "en-IN")
    script, n = max(counts.items(), key=lambda kv: kv[1]) if counts else (None, 0)
    if script and n / total >= 0.15:
        cands = next(s[3] for s in SCRIPTS if s[0] == script)
        if script == "bengali" and any(c in text for c in ASSAMESE_MARKERS):
            return "as-IN"
        for t in tie_break:
            if t in cands:
                return t
        return cands[0]
    return "en-IN"


def guess_typed_language(text: str, preferred: str | None) -> str:
    """For text-mode user turns (no STT): script first, romanised Hindi heuristic second."""
    lang = detect_script_language(text, [preferred])
    if lang != "en-IN":
        return lang
    words = re.findall(r"[a-z']+", text.lower())
    hi = sum(w in HINGLISH_WORDS for w in words)
    en = sum(w in ENGLISH_WORDS for w in words)
    if hi > en:
        return "hi-IN"
    if en > hi:
        return "en-IN"
    return preferred if preferred in ("hi-IN", "en-IN") else ("hi-IN" if hi else "en-IN")  # tie: keep the current language
