"""First Sarvam call: speak one Hindi telecaller line (TTS), save it, then transcribe it back (STT).

Usage: .venv/bin/python -m app.voice.first_call      (reads SARVAM_API_KEY from .env)
"""
import base64
import os

from sarvamai import SarvamAI

from app.config import ROOT  # loads .env into the environment

client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
text = "नमस्ते जी, मैं Marico की AI assistant बोल रही हूँ। क्या आज Parachute का order लेना है?"

tts = client.text_to_speech.convert(text=text, language_code="hi-IN", model="bulbul:v3", speaker="priya")
out = ROOT / "outputs" / "first_call.wav"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_bytes(base64.b64decode(tts.audios[0]))
print(f"TTS ok -> {out} ({out.stat().st_size:,} bytes)")

with open(out, "rb") as f:
    stt = client.speech_to_text.transcribe(file=f, model="saaras:v4", language_code="unknown")
print(f"STT transcript: {stt.transcript}")
print(f"Detected language: {stt.language_code} (probability {stt.language_probability})")
