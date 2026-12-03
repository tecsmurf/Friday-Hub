"""
Speech-to-text: Friday listens.

Audio comes from the microphone through ``sounddevice`` (16 kHz mono) and is
cut into utterances with a simple energy detector: an utterance starts when
the level rises above a threshold calibrated from the room's background noise
and ends after a short silence. Each utterance is transcribed locally by
``faster-whisper``. Nothing leaves the computer; the Whisper model is
downloaded once on first use (or by ``friday voice setup``) and cached.
"""

import logging
import os
import queue
import re
from dataclasses import dataclass
from typing import Iterable, Iterator

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
BLOCK_SECONDS = 0.03
BLOCK = int(SAMPLE_RATE * BLOCK_SECONDS)

# Phrases Whisper is known to invent from silence or background noise.
_PHANTOMS = {"", "you", "thank you", "thanks", "thank you for watching", "thanks for watching", "bye",
             "please subscribe", "so", "okay", "uh", "um", "hmm", "music", "applause", "silence"}


# Video-outro lines Whisper invents from room noise ("thank you very much for watching, see you in the next video").
_PHANTOM_RE = re.compile(
    r"(?:thanks?|thank you)(?: (?:so|very) much)? for watching|see you (?:in the|next) (?:next )?(?:video|time|one)|"
    r"(?:like and )?subscribe to (?:my|the|our) channel|don'?t forget to (?:like|subscribe)|"
    r"subtitles? by|captions? by|amara\.org|transcribed by")


class VoiceUnavailable(RuntimeError):
    """Speech input can't run: a package, model or microphone is missing."""


@dataclass
class ListenSettings:
    threshold: float = 0.0        # RMS level that counts as speech; 0 = calibrate
    silence_seconds: float = 0.9  # pause that ends an utterance
    max_seconds: float = 15.0     # hard cap on one utterance
    min_seconds: float = 0.3      # shorter blips (clicks, coughs) are ignored
    start_timeout: float = 8.0    # give up when nobody starts talking (push-to-talk)

    @classmethod
    def from_config(cls) -> "ListenSettings":
        from friday.config import config

        cfg = config.get("voice", {}) or {}
        return cls(
            threshold=float(cfg.get("energy_threshold") or 0.0),
            silence_seconds=float(cfg.get("silence_seconds") or 0.9),
            max_seconds=float(cfg.get("max_record_seconds") or 15.0),
            start_timeout=float(cfg.get("listen_timeout_seconds") or 8.0),
        )


def rms(block: np.ndarray) -> float:
    if block.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(block.astype(np.float32)))))


def calibrate(blocks: Iterable[np.ndarray], seconds: float = 0.6) -> float:
    """Speech threshold from a moment of background noise."""
    levels = []
    for block in blocks:
        levels.append(rms(block))
        if len(levels) * BLOCK_SECONDS >= seconds:
            break
    noise = float(np.percentile(levels, 90)) if levels else 0.0
    return max(0.012, noise * 3.0)


def utterances(blocks: Iterable[np.ndarray], settings: ListenSettings, once: bool = False) -> Iterator[np.ndarray]:
    """Cut a stream of audio blocks into utterances.

    A little audio from just before the level rose is kept so the first
    syllable isn't clipped. With ``once``, stops after one utterance or when
    nobody speaks within ``settings.start_timeout`` seconds.
    """
    pre_roll = max(1, int(0.3 / BLOCK_SECONDS))
    silence_blocks = max(1, int(settings.silence_seconds / BLOCK_SECONDS))
    max_blocks = int(settings.max_seconds / BLOCK_SECONDS)
    min_blocks = int(settings.min_seconds / BLOCK_SECONDS)
    timeout_blocks = int(settings.start_timeout / BLOCK_SECONDS)

    history: list[np.ndarray] = []
    current: list[np.ndarray] | None = None
    voiced = quiet = waited = 0
    for block in blocks:
        loud = rms(block) >= settings.threshold
        if current is None:
            history = (history + [block])[-pre_roll:]
            waited += 1
            if loud:
                current, voiced, quiet = list(history), 1, 0
            elif once and waited >= timeout_blocks:
                return
            continue
        current.append(block)
        if loud:
            voiced += 1
            quiet = 0
        else:
            quiet += 1
        if quiet >= silence_blocks or len(current) >= max_blocks:
            if voiced >= min_blocks:
                yield np.concatenate(current).astype(np.float32)
                if once:
                    return
            current, history, waited = None, [], 0
    if current is not None and voiced >= min_blocks:
        yield np.concatenate(current).astype(np.float32)


class Microphone:
    """The default (or configured) input device as a stream of 30 ms blocks."""

    def __init__(self, device: str | int | None = None):
        try:
            import sounddevice as sd
        except Exception as exc:  # ImportError, missing PortAudio (OSError), PortAudioError at init
            raise VoiceUnavailable(
                f"Microphone support isn't working ({exc}). Run: pip install -e \".[voice]\", and check the "
                "computer has a working sound input.") from exc
        if device in ("", None):
            from friday.config import config

            device = (config.get("voice", {}) or {}).get("mic_device") or None
        if isinstance(device, str) and device.isdigit():
            device = int(device)
        self._sd = sd
        self.device = device
        self._queue: queue.Queue = queue.Queue()
        self._stream = None
        self.muted = False
        # While muted (Friday talking or working), audio can still go here so "Friday!" can interrupt her.
        self.side: queue.Queue | None = None

    def _callback(self, indata, frames, time_info, status):  # runs on the audio thread
        if status:
            log.debug("audio status: %s", status)
        if not self.muted:
            block = indata[:, 0].copy()
            self._queue.put(block)
            from friday.voice import levels

            levels.listening(levels.to_level(rms(block)))
        elif self.side is not None:
            self.side.put(indata[:, 0].copy())

    def __enter__(self) -> "Microphone":
        try:
            self._stream = self._sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                                blocksize=BLOCK, device=self.device, callback=self._callback)
            self._stream.start()
        except Exception as exc:
            raise VoiceUnavailable(f"Couldn't open the microphone: {exc}") from exc
        return self

    def __exit__(self, *exc) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def flush(self) -> None:
        """Drop audio captured so far (e.g. Friday's own voice)."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return

    def blocks(self) -> Iterator[np.ndarray]:
        while True:
            yield self._queue.get()

    @staticmethod
    def devices() -> list[str]:
        try:
            import sounddevice as sd

            devices = sd.query_devices()
        except Exception as exc:  # no PortAudio, or no sound server (e.g. a headless machine)
            log.info("Can't list microphones: %s", exc)
            return []
        names = []
        for index, dev in enumerate(devices):
            if dev.get("max_input_channels", 0) > 0:
                names.append(f"{index}: {dev['name']}")
        return names


class Transcriber:
    """faster-whisper, loaded once on first use."""

    def __init__(self, model: str | None = None, language: str | None = None):
        from friday.config import config

        from friday.voice import language as lang

        cfg = config.get("voice", {}) or {}
        self.language = language or str(cfg.get("language") or "en")
        self.auto = (language or lang.mode()) == "auto"
        self.last_original = ""
        default_model = "small" if self.auto else "base.en"
        self.model_name = model or str(cfg.get("stt_model") or default_model)
        if self.auto and self.model_name.endswith(".en"):
            # English-only models can't hear Hindi; use the multilingual one of the same size.
            self.model_name = self.model_name[:-3]
        self.device = str(cfg.get("stt_device") or "cpu").lower()
        self.compute_type = str(cfg.get("stt_compute_type") or "int8")
        self.cpu_threads = int(cfg.get("stt_cpu_threads") or min(8, max(4, (os.cpu_count() or 4) // 2)))
        self._model = None

    def load(self):
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise VoiceUnavailable(
                    "Speech recognition isn't installed. Run: pip install -e \".[voice]\"") from exc
            if self.device in ("auto", "cuda"):
                if gpu_available():
                    try:
                        # int8 weights with float16 maths: fast and small enough to share a 4 GB GPU with Ollama.
                        compute = self.compute_type if self.compute_type != "int8" else "int8_float16"
                        self._model = WhisperModel(self.model_name, device="cuda", compute_type=compute)
                        self.device = "cuda"
                        return self._model
                    except Exception as exc:
                        log.warning("Speech recognition can't use the GPU (%s); using the CPU", exc)
                self.device = "cpu"
            try:
                self._model = WhisperModel(self.model_name, device=self.device, compute_type=self.compute_type,
                                           cpu_threads=self.cpu_threads)
            except Exception as exc:
                raise VoiceUnavailable(
                    f"Couldn't load the speech model '{self.model_name}': {exc}. The first run downloads it, "
                    "so check your internet connection (or run `friday voice setup`).") from exc
        return self._model

    @staticmethod
    def _english_or_hindi(model, audio: np.ndarray) -> str:
        """"en" or "hi", whichever Whisper finds likelier (Urdu counts as Hindi: spoken, they're the same).

        Only these two are allowed, so background noise can't come out as Korean or Welsh.
        """
        probs: dict = {}
        try:
            _lang, _p, all_probs = model.detect_language(audio)
            probs = dict(all_probs)
        except Exception:  # older faster-whisper: take it from a transcription's info
            try:
                _segs, info = model.transcribe(audio, language=None, beam_size=1)
                probs = dict(getattr(info, "all_language_probs", None) or [(info.language, 1.0)])
            except Exception as exc:
                log.debug("Language detection failed: %s", exc)
        hindi = probs.get("hi", 0.0) + probs.get("ur", 0.0)
        return "hi" if hindi > probs.get("en", 0.0) else "en"

    def transcribe_song(self, audio: np.ndarray) -> str:
        """Decode a "play <song>" request again with Hindi/Punjabi song names as a hint.

        Plain English decoding turns names like "Darkhast" into English words
        ("the cast"); a prompt listing real song titles (plus the ones the boss
        has played before) steers Whisper to the right spelling.
        """
        from friday.assistant.actions import song_prompt

        model = self.load()
        segments, _info = model.transcribe(audio, language="en", beam_size=5, condition_on_previous_text=False,
                                           vad_filter=False, initial_prompt=song_prompt())
        text = " ".join(s.text.strip() for s in segments).strip()
        return "" if is_phantom(text) else text

    def transcribe_fast(self, audio: np.ndarray) -> str:
        """English only, greedy decoding: the quickest transcription, for dictation."""
        model = self.load()
        segments, _info = model.transcribe(audio, language="en", beam_size=1, best_of=1, temperature=0.0,
                                           condition_on_previous_text=False, vad_filter=False,
                                           without_timestamps=True)
        text = " ".join(s.text.strip() for s in segments).strip()
        return "" if is_phantom(text) else text

    def transcribe(self, audio: np.ndarray) -> str:
        """What was said, in English.

        With ``voice.language: auto``, Hindi or Hinglish speech is translated
        to English (so every English command works) and Friday remembers to
        answer in Hindi.
        """
        from friday.voice import language as lang

        model = self.load()
        if not self.auto:
            segments, _info = model.transcribe(
                audio, language=self.language or None, beam_size=5, condition_on_previous_text=False,
                vad_filter=False)
            text = " ".join(s.text.strip() for s in segments).strip()
            return "" if is_phantom(text) else text

        detected = self._english_or_hindi(model, audio)
        segments, _info = model.transcribe(audio, language=detected, beam_size=5, condition_on_previous_text=False,
                                           vad_filter=False)
        text = " ".join(s.text.strip() for s in segments).strip()
        if detected == "hi":
            self.last_original = text
            segments, _info = model.transcribe(audio, language="hi", task="translate", beam_size=5,
                                               condition_on_previous_text=False, vad_filter=False)
            english = " ".join(s.text.strip() for s in segments).strip()
            if is_phantom(english):
                return ""
            lang.set_current("hi", text)
            return english
        self.last_original = text
        if is_phantom(text):
            return ""
        lang.set_current("en", text)
        return text


def _add_nvidia_dlls() -> None:
    """Make pip's NVIDIA libraries (nvidia-cublas-cu12, nvidia-cudnn-cu12) findable on Windows."""
    import glob
    import sys

    for path in glob.glob(os.path.join(sys.prefix, "Lib", "site-packages", "nvidia", "*", "bin")):
        try:
            os.add_dll_directory(path)
        except (OSError, AttributeError):
            continue
        if path not in os.environ.get("PATH", ""):
            os.environ["PATH"] = path + os.pathsep + os.environ.get("PATH", "")


def gpu_available() -> bool:
    """True when an NVIDIA GPU and the CUDA libraries Whisper needs are present."""
    try:
        if os.name == "nt":
            _add_nvidia_dlls()
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def is_phantom(text: str) -> bool:
    """True for empty text or a phrase Whisper hallucinates from noise."""
    import re

    words = re.sub(r"[^\w' ]+", " ", text.lower())
    words = re.sub(r"\s+", " ", words).strip()
    return words in _PHANTOMS or bool(_PHANTOM_RE.search(words))
