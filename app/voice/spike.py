"""Phase 0 spike: verify Sarvam TTS/STT round trip per language and measure latency.

Usage: SARVAM_API_KEY=... python -m app.voice.spike
Writes docs/spike_notes.md and sample WAVs under outputs/spike/.
"""
from __future__ import annotations

import asyncio
import time

from app.config import ROOT, settings
from app.voice.sarvam import SarvamSTT, SarvamTTS

SAMPLES = {
    "hi-IN": "जी, Parachute 500 ml के 11 pieces, total 1,936 रुपये। Order place कर दूँ?",
    "hi-IN-roman": "Ji, Parachute 500 ml ke 11 pieces, total 1,936 rupaye. Order place kar doon?",
    "en-IN": "Your order is 11 pieces of Parachute 500 ml, total 1,936 rupees. Shall I place it?",
    "ta-IN": "சரி, Parachute 500 ml 11 pieces, மொத்தம் 1,936 ரூபாய். Order போடட்டுமா?",
    "as-IN": "ঠিক আছে, Parachute 500 ml ১১ টা, মুঠ ১,৯৩৬ টকা।",
}


async def main():
    key = settings.SARVAM_API_KEY
    if not key:
        raise SystemExit("Set SARVAM_API_KEY in .env first.")
    tts, stt = SarvamTTS(key), SarvamSTT(key)
    out = ROOT / "outputs" / "spike"
    out.mkdir(parents=True, exist_ok=True)
    lines = ["# Spike notes (generated)", "", "| sample | TTS ok | TTS ms | STT text | STT lang | STT conf | STT ms |",
             "|---|---|---|---|---|---|---|"]
    for name, text in SAMPLES.items():
        lang = name[:5]
        try:
            t0 = time.perf_counter()
            audio = await tts.synthesize(text, lang)
            t_tts = int((time.perf_counter() - t0) * 1000)
            (out / f"{name}.wav").write_bytes(audio)
            t1 = time.perf_counter()
            res = await stt.transcribe(audio)
            t_stt = int((time.perf_counter() - t1) * 1000)
            lines.append(f"| {name} | yes | {t_tts} | {res['text']} | {res['lang']} | {res['confidence']} | {t_stt} |")
        except Exception as ex:  # noqa: BLE001
            lines.append(f"| {name} | no | - | {type(ex).__name__}: {str(ex)[:80]} | - | - | - |")
    (ROOT / "docs" / "spike_notes.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
