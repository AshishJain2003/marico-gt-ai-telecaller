"""Sarvam STT/TTS adapters, via the official `sarvamai` SDK.

Models and voice follow https://docs.sarvam.ai (checked 2026-12-07): STT `saaras:v4`, TTS `bulbul:v3`
with a female voice (the Hindi prompt uses feminine verb forms). All overridable via env.
"""
from __future__ import annotations

import base64
import io
import os
import wave

from sarvamai import AsyncSarvamAI

STT_MODEL = os.getenv("SARVAM_STT_MODEL", "saaras:v4")
TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "bulbul:v3")
TTS_SPEAKER = os.getenv("SARVAM_TTS_SPEAKER", "priya")
TTS_SUPPORTED = {"hi-IN", "en-IN", "ta-IN", "te-IN", "kn-IN", "ml-IN", "mr-IN", "gu-IN", "bn-IN", "od-IN", "pa-IN"}
TTS_MAX_CHARS = 2500  # per REST request
STT_MAX_SECONDS = 30  # per REST request


def wav_duration_s(data: bytes) -> float:
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:  # noqa: BLE001
        return 0.0


class SarvamSTT:
    def __init__(self, api_key: str):
        self.client = AsyncSarvamAI(api_subscription_key=api_key, timeout=30.0)

    async def transcribe(self, wav: bytes, lang_hint: str | None = None) -> dict:
        dur = wav_duration_s(wav)
        if dur > STT_MAX_SECONDS:
            raise ValueError(f"Audio is {dur:.0f}s; Sarvam REST STT accepts at most {STT_MAX_SECONDS}s per request")
        r = await self.client.speech_to_text.transcribe(
            file=("turn.wav", wav, "audio/wav"), model=STT_MODEL, mode="transcribe", language_code=lang_hint or "unknown")
        # Sarvam returns no transcript confidence; language_probability (only when auto-detecting) is the closest signal.
        conf = getattr(r, "language_probability", None)
        return {"text": r.transcript or "", "lang": r.language_code or lang_hint,
                "confidence": float(conf) if conf is not None else None, "duration_s": dur, "raw": r.model_dump()}


class SarvamTTS:
    def __init__(self, api_key: str):
        self.client = AsyncSarvamAI(api_subscription_key=api_key, timeout=30.0)

    async def synthesize(self, text: str, lang: str) -> bytes:
        if lang not in TTS_SUPPORTED:
            raise ValueError(f"TTS language {lang} not supported by Sarvam (fallback: show text / offer Hindi or English)")
        r = await self.client.text_to_speech.convert(
            text=text[:TTS_MAX_CHARS], language_code=lang, model=TTS_MODEL, speaker=TTS_SPEAKER, output_audio_codec="wav")
        return base64.b64decode(r.audios[0])
