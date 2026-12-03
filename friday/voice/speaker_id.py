"""
Speaker verification: Friday only obeys the boss's voice.

A small free model (3D-Speaker CAM++, English VoxCeleb, ~30 MB, runs on the
CPU with onnxruntime) turns a few seconds of speech into a "voiceprint". You
enrol once ("Friday, learn my voice": five short sentences); after that every
request is compared with your voiceprint and other voices are ignored.

Everything stays on this PC: the model in data/models/speaker/, your
voiceprint in data/voice/owner.npy. "Friday, listen to everyone" turns it off.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

import numpy as np

from friday.config import ROOT_DIR

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MODEL_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
             "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx")
MODEL_PATH = ROOT_DIR / "data" / "models" / "speaker" / "campplus_en_voxceleb.onnx"
VOICE_DIR = ROOT_DIR / "data" / "voice"
OWNER_PATH = VOICE_DIR / "owner.npy"
SETTINGS_PATH = VOICE_DIR / "speaker.json"
DEFAULT_THRESHOLD = 0.45

ENROL_SENTENCES = [
    "Friday, what's on my calendar today?",
    "Open Chrome and play some music on YouTube.",
    "Remind me to call my mother at six in the evening.",
    "The quick brown fox jumps over the lazy dog.",
    "Friday, write what I say in a new notepad file.",
]


# ── Kaldi-style log-mel filterbank (what the model was trained on) ─────


def _mel(f):
    return 1127.0 * np.log(1.0 + np.asarray(f) / 700.0)


_BANKS: dict = {}


def _mel_banks(num_bins: int = 80, n_fft: int = 512, sr: int = SAMPLE_RATE, low: float = 20.0) -> np.ndarray:
    key = (num_bins, n_fft, sr, low)
    if key in _BANKS:
        return _BANKS[key]
    high = sr / 2
    mel_low, mel_high = _mel(low), _mel(high)
    delta = (mel_high - mel_low) / (num_bins + 1)
    fft_mels = _mel(np.arange(n_fft // 2) * sr / n_fft)
    banks = np.zeros((num_bins, n_fft // 2 + 1), dtype=np.float32)
    for b in range(num_bins):
        left, center, right = mel_low + b * delta, mel_low + (b + 1) * delta, mel_low + (b + 2) * delta
        up = (fft_mels - left) / (center - left)
        down = (right - fft_mels) / (right - center)
        banks[b, : n_fft // 2] = np.maximum(0.0, np.minimum(up, down))
    _BANKS[key] = banks
    return banks


def fbank(audio: np.ndarray, num_bins: int = 80) -> np.ndarray:
    """(frames, 80) log-mel features: 25 ms povey windows every 10 ms, pre-emphasis 0.97."""
    x = np.asarray(audio, dtype=np.float32).reshape(-1) * 32768.0
    frame, shift, n_fft = 400, 160, 512
    if x.size < frame:
        x = np.pad(x, (0, frame - x.size))
    n = 1 + (x.size - frame) // shift
    idx = np.arange(frame)[None, :] + shift * np.arange(n)[:, None]
    frames = x[idx]
    frames = frames - frames.mean(axis=1, keepdims=True)  # remove DC offset
    frames = np.concatenate([frames[:, :1] * (1 - 0.97), frames[:, 1:] - 0.97 * frames[:, :-1]], axis=1)
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(frame) / (frame - 1))) ** 0.85  # povey
    spec = np.abs(np.fft.rfft(frames * window, n=n_fft)) ** 2
    mel = spec @ _mel_banks(num_bins, n_fft).T
    feats = np.log(np.maximum(mel, np.finfo(np.float32).eps))
    return (feats - feats.mean(axis=0, keepdims=True)).astype(np.float32)  # global mean normalisation


# ── The model ──────────────────────────────────────────────────────────

_session = None
_session_lock = threading.Lock()


def model_ready() -> bool:
    return MODEL_PATH.exists() and MODEL_PATH.stat().st_size > 1_000_000


def download_model() -> Path:
    """Fetch the free speaker model once (~30 MB from the sherpa-onnx releases on GitHub)."""
    if model_ready():
        return MODEL_PATH
    import httpx

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = MODEL_PATH.with_suffix(".part")
    with httpx.stream("GET", MODEL_URL, follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    tmp.replace(MODEL_PATH)
    return MODEL_PATH


def _model():
    global _session
    with _session_lock:
        if _session is None:
            import onnxruntime as ort

            _session = ort.InferenceSession(str(download_model()), providers=["CPUExecutionProvider"])
        return _session


def embed(audio: np.ndarray) -> np.ndarray:
    """A unit-length voiceprint of one utterance (16 kHz mono float)."""
    feats = fbank(audio)[None, :, :]
    session = _model()
    out = session.run(None, {session.get_inputs()[0].name: feats})[0][0].astype(np.float32)
    return out / (np.linalg.norm(out) + 1e-9)


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / ((np.linalg.norm(a) * np.linalg.norm(b)) + 1e-9))


# ── The boss's voiceprint ──────────────────────────────────────────────


def _settings() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_settings(**changes) -> dict:
    settings = {**_settings(), **changes}
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    return settings


def enrolled() -> bool:
    return OWNER_PATH.exists()


def enabled() -> bool:
    """Only the boss's voice counts: enrolled and not switched off."""
    return enrolled() and bool(_settings().get("only_owner", True))


def set_enabled(on: bool) -> None:
    _save_settings(only_owner=bool(on))


def threshold() -> float:
    return float(_settings().get("threshold") or DEFAULT_THRESHOLD)


def enrol(samples: list[np.ndarray]) -> dict:
    """Save the boss's voiceprint from a few utterances. Returns {"phrases", "threshold", "spread"}."""
    vecs = [embed(s) for s in samples if s is not None and len(s) >= SAMPLE_RATE * 0.8]
    if len(vecs) < 3:
        raise ValueError("I need at least three clear sentences to learn your voice.")
    owner = np.mean(vecs, axis=0)
    owner /= np.linalg.norm(owner) + 1e-9
    scores = [similarity(owner, v) for v in vecs]
    # Your own sentences score high against your voiceprint; leave room below the weakest one.
    limit = round(max(0.35, min(0.55, min(scores) - 0.2)), 3)
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    np.save(OWNER_PATH, owner.astype(np.float32))
    _save_settings(only_owner=True, threshold=limit, phrases=len(vecs))
    return {"phrases": len(vecs), "threshold": limit, "spread": [round(s, 3) for s in scores]}


def forget_owner() -> None:
    OWNER_PATH.unlink(missing_ok=True)
    _save_settings(only_owner=False)


def is_owner(audio: np.ndarray) -> tuple[bool, float]:
    """(is it the boss?, score). True when no voiceprint is set up or the audio is too short to tell."""
    if not enabled() or audio is None:
        return True, 1.0
    if len(audio) < SAMPLE_RATE * 0.6:  # "Friday" alone is too short to judge fairly
        return True, 1.0
    try:
        owner = np.load(OWNER_PATH)
        score = similarity(owner, embed(audio))
    except Exception as exc:  # never lock the boss out because the check broke
        log.warning("Voice check failed: %s", exc)
        return True, 1.0
    return score >= threshold(), round(score, 3)


# ── "Friday, learn my voice" (run by the hands-free loop, which owns the mic) ──

_enrol_requested = threading.Event()


def request_enrol() -> None:
    _enrol_requested.set()


def take_enrol_request() -> bool:
    if _enrol_requested.is_set():
        _enrol_requested.clear()
        return True
    return False
