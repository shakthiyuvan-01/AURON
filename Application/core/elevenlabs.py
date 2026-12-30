"""Speech from ElevenLabs, for users who bring their own key."""
from __future__ import annotations

import requests

_VOICE = "pNInz6obpgDQGcFmaJgB"               # Adam
_ADDRESS = "https://api.elevenlabs.io/v1/text-to-speech/"


def speech(text: str, key: str, speed: float = 1.0):
    """(samples, sample rate) of ``text``. Raises when the service or the decoder fails."""
    import miniaudio
    import numpy as np

    reply = requests.post(_ADDRESS + _VOICE, headers={"xi-api-key": key}, timeout=30, json={
        "text": text, "model_id": "eleven_multilingual_v2",
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "speed": min(max(speed, 0.7), 1.2)}})
    reply.raise_for_status()
    sound = miniaudio.decode(reply.content, nchannels=1, output_format=miniaudio.SampleFormat.FLOAT32)
    return np.array(sound.samples, dtype=np.float32), sound.sample_rate
