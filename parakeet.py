"""Parakeet, NVIDIA's speech model, as a second choice next to Whisper (speech_engine in config.json).

    model = parakeet.load_cpu(path, threads)      # a Listener
    segments, _ = model.transcribe(audio)         # like faster-whisper's WhisperModel

A Listener gives the same segments and words as faster-whisper, so the cut rules in prelude.py are
the same for both. The model is Parakeet TDT 0.6B v2 (English; NVIDIA, CC-BY-4.0). It runs on the
processor with onnx-asr and onnxruntime, on an NVIDIA card with the pack in gpu.py (Windows), and on
a Mac with MLX (macOS 15 or newer).

Measured in December 2026 on read speech over organ-like sound (8.6 min, 3 threads; not a real
service): 20 s against 98 s for Whisper small.en; 95 % of the quiet words against 70 %; no words made
up over the organ alone. Parakeet is nearly always sure of its words (median 100 %).
"""
from collections import namedtuple

RATE = 16000
PIECE_SEC = 30.0     # long audio is heard in pieces ...
OVERLAP_SEC = 5.0    # ... that overlap, so a word on the border is heard whole
MIN_SEC = 0.1        # shorter audio has no word in it (and is too short for the model)

Word = namedtuple("Word", "word start end probability")
Segment = namedtuple("Segment", "words")


def words_from_tokens(tokens):
    """Words from the model's tokens (text, start, end, probability). A token that starts with a
    space (or its sign in the model's list, U+2581) starts a word. A word is as sure as its least
    sure token."""
    words = []
    for text, start, end, sure in tokens:
        clean = text.replace("\u2581", " ")
        if words and not clean.startswith(" "):
            w = words[-1]
            words[-1] = Word(w.word + clean, w.start, max(w.end, end), min(w.probability, sure))
        else:
            words.append(Word(clean.strip(), start, end, sure))
    return words


class Listener:
    """hear(audio) gives the tokens of up to PIECE_SEC of audio; transcribe has WhisperModel's shape."""

    def __init__(self, hear):
        self.hear = hear

    def transcribe(self, audio, **_whisper_options):
        """(segments, None). One segment per piece, heard only when it is asked for: a search that
        has found its words stops the listening."""
        return self._segments(audio), None

    def _segments(self, audio):
        n, at, step = len(audio), 0.0, PIECE_SEC - OVERLAP_SEC
        kept_to = 0.0  # words that start before this are in the piece before
        while n - at * RATE >= MIN_SEC * RATE:
            last = (at + PIECE_SEC) * RATE >= n
            upto = float("inf") if last else at + PIECE_SEC - OVERLAP_SEC / 2
            words = words_from_tokens(self.hear(audio[int(at * RATE):int((at + PIECE_SEC) * RATE)]))
            words = [w._replace(start=w.start + at, end=w.end + at) for w in words]
            yield Segment([w for w in words if kept_to <= w.start < upto])
            if last:
                return
            kept_to = upto
            at += step
