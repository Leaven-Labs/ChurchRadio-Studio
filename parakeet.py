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
import atexit
import hashlib
import math
import os
import platform
import queue
import threading
from collections import namedtuple
from concurrent.futures import Future

RATE = 16000
PIECE_SEC = 30.0     # long audio is heard in pieces ...
OVERLAP_SEC = 5.0    # ... that overlap, so a word on the border is heard whole
AGAIN_SEC = 0.3      # silence put before a piece that is heard a second time (Listener._words)
MIN_SEC = 0.1        # shorter audio has no word in it (and is too short for the model)

MODEL = "nemo-parakeet-tdt-0.6b-v2"  # onnx-asr's name for it

# What is downloaded: (Hugging Face repository, revision, {file: (bytes, SHA-256 or None)}). The
# SHA-256 of small files is not kept by Hugging Face: only their size is compared where it is None.
_ONNX = ("istupakov/parakeet-tdt-0.6b-v2-onnx", "5493f90c6c3e427f793f61f4529a9d4038c54ca6")
_SHARED = {
    "config.json": (221, "eaab520009b972fb278a2ecdadb80661031aac7d14cda8b23b6a89eefe1ddd1c"),
    "nemo128.onnx": (138778, "52a876971ab68a567d3654ae5790234601146ca2808381204e00fdc5b99a3c07"),
    "vocab.txt": (9384, "ec182b70dd42113aff6c5372c75cac58c952443eb22322f57bbd7f53977d497d"),
}
FILES = {
    "int8": (*_ONNX, {  # for the processor
        **_SHARED,
        "encoder-model.int8.onnx": (
            636386400, "cae99be49f7c3534ca5325aa268a824cea7892041683d52e2827d6797b1da93f"),
        "decoder_joint-model.int8.onnx": (
            9716793, "6f7419a468f5d001f29d80ff0fbaf11974232e92de5de69e98ac3b1598a527f4"),
    }),
    "fp16": (*_ONNX, {  # for an NVIDIA card
        **_SHARED,
        "encoder-model.fp16.onnx": (
            1393389769, "3068105720c871cf31cf00230311fb545e0382c40f9c626d5308213ca75dd4a0"),
        "decoder_joint-model.fp16.onnx": (
            35792060, "4ded50ac400a360b8a31eee9ea1598799a42ca94475aa997fb58ae41cc502276"),
    }),
    "mlx": ("mlx-community/parakeet-tdt-0.6b-v2", "8ae155301e23d820d82aa60d24817c900e69e487", {  # for a Mac
        "config.json": (36176, None),
        "model.safetensors": (
            2471559904, "b958c37a6baa6874a279108755c8f2818e27bf647d72d54800a234a421341dfe"),
    }),
}

Word = namedtuple("Word", "word start end probability")
Segment = namedtuple("Segment", "words")


class ParakeetError(RuntimeError):
    """The model could not be downloaded (the message says why, in plain words)."""


def size_mb(kinds):
    """The download for these kinds in MB (a file that two kinds share counts once)."""
    files = {(FILES[k][0], name): size for k in kinds for name, (size, _sha) in FILES[k][2].items()}
    return round(sum(files.values()) / 1e6)


def _snapshot(folder, kind):
    """Where huggingface_hub puts these files (the same layout as the Whisper models)."""
    repo, revision, _files = FILES[kind]
    return os.path.join(folder, "models--" + repo.replace("/", "--"), "snapshots", revision)


def _bad(path, size):
    return not os.path.isfile(path) or os.path.getsize(path) != size


def model_dir(folder, kind):
    """The folder with this kind of the model under `folder`, or None if a file is missing or not
    whole (the checksum is only looked at after the download)."""
    d = _snapshot(folder, kind)
    return None if any(_bad(os.path.join(d, n), f[0]) for n, f in FILES[kind][2].items()) else d


def _delete(path):
    """Delete a file of the snapshot and the file it links to (else the hub would use that again)."""
    for p in (os.path.realpath(path), path):
        if os.path.lexists(p):
            os.remove(p)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def download(folder, kind, log=None):
    """Download this kind of the model into `folder` and check it. Returns its folder."""
    from huggingface_hub import snapshot_download
    from tqdm.auto import tqdm

    class NoBar(tqdm):  # the installed Windows program has no stderr, and a progress bar fails there
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **{**kwargs, "disable": True})

    repo, revision, files = FILES[kind]
    d = _snapshot(folder, kind)
    if log:
        log(f"Model Parakeet: downloading to {folder} (once, about {size_mb([kind])} MB)")
    for name, (size, _sha) in files.items():
        if _bad(os.path.join(d, name), size):
            _delete(os.path.join(d, name))  # half a file from an earlier try
    try:
        snapshot_download(repo, revision=revision, cache_dir=folder, allow_patterns=list(files),
                          tqdm_class=NoBar)
    except Exception as e:  # noqa: BLE001  the network, the disk: said in plain words
        raise ParakeetError(f"Could not download Parakeet ({e}). Check the internet connection and the "
                            "space on the disk, or choose Whisper in Settings.") from e
    if model_dir(folder, kind) is None:  # without internet the hub gives what is on the disk, if anything
        raise ParakeetError("Could not download Parakeet: some files are missing. Check the internet "
                            "connection, or choose Whisper in Settings.")
    for name, (_size, sha) in files.items():
        if sha and _sha256(os.path.join(d, name)) != sha:
            _delete(os.path.join(d, name))
            raise ParakeetError(f"Parakeet's {name} does not match its checksum (it is broken or was "
                                "changed): not used. Try again later.")
    return d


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

    def _words(self, piece):
        """The words of one piece. Now and then the model gives nothing at all for 30 s of clear speech
        (2 of 101 windows of read speech), and hears it all when it begins a little later: so a piece with
        sound but no words is heard once more, after a little silence."""
        words = words_from_tokens(self.hear(piece))
        if words or not piece.any():
            return words
        import numpy as np
        quiet = np.zeros(int(AGAIN_SEC * RATE), dtype=piece.dtype)
        return [w._replace(start=max(0.0, w.start - AGAIN_SEC), end=max(0.0, w.end - AGAIN_SEC))
                for w in words_from_tokens(self.hear(np.concatenate([quiet, piece])))]

    def _segments(self, audio):
        n, at, step = len(audio), 0.0, PIECE_SEC - OVERLAP_SEC
        kept_to = 0.0  # words that start before this are in the piece before
        while n - at * RATE >= MIN_SEC * RATE:
            last = (at + PIECE_SEC) * RATE >= n
            upto = float("inf") if last else at + PIECE_SEC - OVERLAP_SEC / 2
            words = self._words(audio[int(at * RATE):int((at + PIECE_SEC) * RATE)])
            words = [w._replace(start=w.start + at, end=w.end + at) for w in words]
            yield Segment([w for w in words if kept_to <= w.start < upto])
            if last:
                return
            kept_to = upto
            at += step


def _onnx_model(path, quantization, options, providers):
    import onnx_asr
    return onnx_asr.load_model(MODEL, path, quantization=quantization, sess_options=options,
                               providers=providers).with_timestamps()


def _onnx_listener(model):

    def hear(piece):
        r = model.recognize(piece, sample_rate=RATE)
        return [(t, a, b, math.exp(p)) for t, a, b, p in
                zip(r.tokens or (), r.timestamps or (), r.end_timestamps or (), r.logprobs or ())]

    return Listener(hear)


def load_cpu(path, threads):
    """Parakeet on the processor, from the "int8" files at `path`."""
    import onnxruntime
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = threads
    return _onnx_listener(_onnx_model(path, "int8", options, ["CPUExecutionProvider"]))


def _try(listener):
    """Hear one second of silence: that loads all the libraries and runs the whole model once."""
    import numpy as np
    listener.hear(np.zeros(RATE, dtype=np.float32))
    return listener


def load_cuda(path):
    """Parakeet on an NVIDIA card, from the "fp16" files at `path`. Raises if the card does not work.
    Only for gpu.load_parakeet, which makes the pack's onnxruntime the one that is used."""
    import onnxruntime
    model = _onnx_model(path, "fp16", onnxruntime.SessionOptions(), ["CUDAExecutionProvider"])
    used = model.asr._encoder.get_providers()
    if used[0] != "CUDAExecutionProvider":  # onnxruntime uses the processor without a word
        raise ParakeetError(f"onnxruntime chose {used[0]}")
    return _try(_onnx_listener(model))


_mlx_failed = []  # why MLX failed in this run of the app (then it is not tried again)


def mlx_supported():
    """True on a Mac that MLX runs on: Apple silicon, macOS 15 or newer (its packages need that; the
    app itself also runs on 14)."""
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        return False
    try:
        return int(platform.mac_ver()[0].split(".")[0]) >= 15
    except ValueError:
        return False


class _OneThread:
    """Runs everything it is given in one thread. Not a ThreadPoolExecutor: that is closed already when
    the atexit functions run, and MLX must be put away then, in the thread that used it."""

    def __init__(self):
        self.todo = queue.SimpleQueue()
        threading.Thread(target=self._work, daemon=True, name="mlx").start()

    def _work(self):
        while True:
            done, func, args = self.todo.get()
            try:
                done.set_result(func(*args))
            except BaseException as e:  # noqa: BLE001  handed to the thread that asked
                done.set_exception(e)

    def run(self, func, *args, timeout=None):
        done = Future()
        self.todo.put((done, func, args))
        return done.result(timeout)


def _put_away(worker, mx):
    """At the end of the program: without this, MLX ends it with an abort (seen with mlx 0.33.0)."""
    try:
        worker.run(mx.clear_streams, timeout=10)
    except Exception:  # noqa: BLE001  the program ends anyway
        pass


def load_mlx(path, log=None):
    """Parakeet with MLX on the Mac's graphics processor, from the "mlx" files at `path`, tried on a
    second of silence, or None if anything fails: the caller then uses the processor. Logged once.

    All of it runs in one thread of its own: MLX ties its work to the thread that began it, and the
    app listens in a new thread for each build."""
    try:
        import mlx.core as mx
        if not mx.metal.is_available():  # asked first: without Metal, MLX may end the program
            raise ParakeetError("this Mac's graphics processor is not available")
        import parakeet_mlx
        from parakeet_mlx.audio import get_logmel
        worker = _OneThread()
        atexit.register(_put_away, worker, mx)
        model = worker.run(parakeet_mlx.from_pretrained, path)

        def listen(piece):  # not model.transcribe: it reads a file, with an ffmpeg it looks for on PATH
            mel = get_logmel(mx.array(piece), model.preprocessor_config)
            return [(t.text, t.start, t.end, t.confidence) for t in model.generate(mel)[0].tokens]

        return _try(Listener(lambda piece: worker.run(listen, piece)))
    except Exception as e:  # noqa: BLE001  any failure of MLX: the processor is used
        _mlx_failed.append(str(e))
        if log:
            log(f"MLX could not be used ({e}); the speech recognition runs on the CPU.")
        return None
