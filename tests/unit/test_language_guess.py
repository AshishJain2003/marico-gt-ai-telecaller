"""Typed-text language guess: romanised Hindi (Hinglish) vs English; ties keep the current language."""
import pytest

from app.agent.language import guess_typed_language as guess

CASES = {
    "Bas itna hi": "hi-IN", "Haan sahi hai, confirm karo": "hi-IN", "Saffola Gold 5 litre 6 bhej do": "hi-IN",
    "Nahi, Saffola 4 hi kar do": "hi-IN", "Parachute 500 ml 10 box chahiye": "hi-IN", "Abhi busy hoon, kal shaam 5 baje call karna": "hi-IN",
    "Pichhle order mein 2 bottle toot ke aaye the": "hi-IN", "Mujhe dobara call mat karna": "hi-IN",
    "Can we continue in English please?": "en-IN", "That's all": "en-IN", "Yes, confirm it": "en-IN",
    "Send 6 Saffola Gold 5 litre": "en-IN", "I'm busy, call me tomorrow at 5 pm": "en-IN", "Last order two bottles were broken": "en-IN",
    "ஆமா, நான் தான்": "ta-IN",
}


@pytest.mark.parametrize("text,expected", CASES.items())
def test_guess(text, expected):
    assert guess(text, "hi-IN") == expected


def test_tie_keeps_current_language():
    assert guess("ok", "hi-IN") == "hi-IN" and guess("ok", "en-IN") == "en-IN"
