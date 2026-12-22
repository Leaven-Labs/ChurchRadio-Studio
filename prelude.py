"""Find where a spoken phrase (default "Good morning") starts, to cut the prelude before it.

Uses faster-whisper speech recognition on the start of the file. The models live in a
fixed folder per PC (``C:\\ProgramData\\ChurchRadio Studio\\models`` on Windows);
``models_folder`` in config.json overrides that. On first run the models are downloaded
once (about 620 MB) and then loaded offline with no network call.
"""
import collections
import contextlib
import glob
import os
import platform
import re
import shutil
import subprocess
import threading
from difflib import SequenceMatcher

import numpy as np

from audio import check_stop

SEARCH_MINUTES = 30   # only the start of the file is searched
PAD_SEC = 0.3         # keep a little audio before the first word
MODEL_NAME = "base.en"
RATE = 16000

# Choir detection (organ prelude -> short pause -> choir song -> "Good morning")
FRAME_SEC = 0.1        # level is measured in 100 ms frames
GAP_MIN_SEC = 1.0      # a pause must be at least this long
GAP_DROP_DB = 25.0     # a pause is this much quieter than the loud parts (or below -45 dB)
SONG_MIN_SEC = 20.0    # a part shorter than this is a transition, not a song or prelude
SONG_MIN_WORDS = 8     # a sung part has at least this many recognised words ...
SONG_MIN_RATE = 4.0    # ... and at least this many words per minute
WORD_MIN_PROB = 0.4    # ignore words the recogniser is not sure of (music noise)
SPREAD_SEC = 10.0      # sung words must be spread over the part: it is split in 10 s windows ...
SONG_MIN_WINDOWS = 3   # ... and at least this many windows have words ...
SONG_MIN_COVER = 0.25  # ... and at least this part of the windows (talk near the microphone is one short burst)
HITS_AFTER_SEC = 120.0  # after the first "Good morning", later ones this close are only written to the log
START_MIN_SURE = 0.75   # a "Good morning" the recogniser is less sure of is chatter, not the pastor ...
START_SKIP_SEC = 300.0  # ... so a surer one up to this long after the first one is used instead
LOOKBACK_SEC = 15 * 60  # only look this far back from "Good morning"

MODES = ("Auto", "Organ start", "Keep start")

# Service end: the pastor's dismissal ("Go in peace", end_phrase) and the congregation answers
# "Thanks be to God": the cut is right after that answer. If the answer is not heard, the cut is
# after "and we will" if it is heard right after the dismissal, else end_after_seconds after
# the dismissal. Only when the dismissal is not heard at all does the old rule apply.
# "in peace", not "Go now in peace": the pastor says it in several ways ("Go now in peace", "Now go
# in peace", "So go in peace", "Go in peace, serve the Lord") and the recogniser mishears the first
# word ("Though now in peace"). On five real services (December 2026) "Go now in peace" missed two and
# "Go in peace" one, so the end search heard all of the last 10 min (up to 3.5 min) and on two of them
# cut nothing; "in peace" found every end after 1 to 3 pieces. An earlier "in peace" (the blessing,
# the prayers) does no harm: the search goes backwards and the last one is used.
END_PHRASE = "in peace"
END_ANSWER_PHRASE = "Thanks be to God"  # the congregation's answer: the real end of the service
END_ANSWER_WINDOW = 20.0  # the answer counts only if it starts this long after "Go now in peace"
END_ANSWER_PAD = 0.5      # keep a little audio after the answer
END_AFTER_SEC = 5.0        # if "and we will" is not heard, cut this long after "Go now in peace"
END_ALT_PHRASE = "and we will"   # the congregation's answer, cut right after these words
END_ALT_WINDOW = 20.0     # "and we will" counts only if it starts this long after the dismissal
END_ALT_PAD = 0.5         # keep a little audio after "and we will"
END_PHRASE_FALLBACK = "Thanks be to God"  # old rule, only when "Go now in peace" is not heard
END_SEARCH_MINUTES = 10  # only the end of the file is searched
END_MODEL_NAME = "small.en"  # more exact than base.en (hears the quiet answer), about 480 MB
END_PAD_SEC = 1.0        # keep a little audio after the last word
DISMISSAL_PHRASE = "Serve the Lord"  # the pastor: "Go in peace. Serve the Lord."
DISMISSAL_OTHER = "Go in peace"
ANSWER_OTHER = ("Thank you God", "Peace be to God")  # how the recogniser sometimes hears the answer
ANSWER_SEC = 4.0         # if the answer is not heard, cut this long after the dismissal
ANSWER_WAIT_SEC = 10.0   # the answer starts at most this long after the dismissal
GOES_ON_SEC = 1.5        # more words this soon after "Serve the Lord": it is not the dismissal ...
PEACE_BEFORE_SEC = 15.0  # ... unless "Go in peace" is this short time before it (the blessing follows at once)
END_PIECE_SEC = 30.0     # the end is heard in short pieces: in one long pass the recogniser skips quiet parts
END_OVERLAP_SEC = 5.0    # pieces overlap, so a phrase on the border is heard whole
MATCH_MIN = 0.85         # how close the heard words must be to the phrase (1.0 = exact)

_models = {}
_logged_models = set()
_model_lock = threading.Lock()
_download_locks = collections.defaultdict(threading.Lock)  # one for each kind of Parakeet's files


def _norm(word):
    return re.sub(r"[^a-z0-9]", "", word.lower())


def match_phrase(words, phrase):
    """words: iterable of (text, start_sec). Returns start of the first match, or None.

    Matching ignores case, spaces and punctuation, so "Good morning," and
    "Goodmorning" both match "good morning".
    """
    target = "".join(_norm(w) for w in phrase.split())
    if not target:
        return None
    window = []
    for text, start in words:
        t = _norm(text)
        if not t:
            continue
        window = (window + [(t, start)])[-len(target):]
        joined = ""
        for t_i, s_i in reversed(window):
            joined = t_i + joined
            if joined == target:
                return s_i
            if len(joined) >= len(target):
                break
    return None


def cut_point(found, pad=PAD_SEC):
    return None if found is None else max(0.0, found - pad)


def phrase_matches(words, phrase, min_ratio=MATCH_MIN):
    """words: iterable of (text, start_sec, end_sec). Returns every match as (start, end).

    Case, spaces and punctuation are ignored. Small errors of the speech recogniser
    are allowed ("Thank be to God", "Thanks to God"): the heard words must be at
    least min_ratio alike to the phrase. end is the end of the last word of the match.
    """
    target = "".join(_norm(w) for w in phrase.split())
    if not target:
        return []
    words = [(t, s, e) for t, s, e in ((_norm(w[0]), w[1], w[2]) for w in words) if t]
    n = len(phrase.split())

    def best_at(i):
        """(ratio, number of words) of the best match that starts at word i, or None."""
        best = None
        for k in range(max(1, n - 2), n + 3):
            if i + k > len(words):
                break
            heard = "".join(w[0] for w in words[i:i + k])
            if len(heard) < 0.8 * len(target):  # a part of the phrase ("Thanks be to") is not a match
                continue
            r = SequenceMatcher(None, heard, target).ratio()
            if r >= min_ratio and (best is None or r >= best[0]):
                best = (r, k)
        return best

    found, i = [], 0
    while i < len(words):
        best = best_at(i)
        nxt = best_at(i + 1) if best else None
        if best and not (nxt and nxt[0] > best[0]):  # a better match starts at the next word
            found.append((words[i][1], words[i + best[1] - 1][2]))
            i += best[1]
        else:
            i += 1
    return found


def snappy_cut(cut, words):
    """Move a cut point so it does not fall in the middle of a word: to the end of that word."""
    return next((w[2] for w in words if w[1] <= cut < w[2]), cut)


def choose_end(dismissal, words=(), alt=(), after=END_AFTER_SEC, alt_window=END_ALT_WINDOW,
               alt_pad=END_ALT_PAD, thanks=(), peace=(), answer=(), answer_window=END_ANSWER_WINDOW,
               answer_pad=END_ANSWER_PAD, phrase=END_PHRASE, answer_phrase=END_ANSWER_PHRASE,
               alt_phrase=END_ALT_PHRASE):
    """(cut point or None, note).

    phrase, answer_phrase, alt_phrase: the words searched for, only to name them in the note.

    dismissal: the "Go now in peace" matches as (start, end) (the last one is used).
    words: all words heard as (text, start, end).
    answer: the "Thanks be to God" matches as (start, end). The first one that starts within
    answer_window after "Go now in peace" is the end of the service: cut answer_pad after it.
    alt: the "and we will" matches as (start, end), used when the answer is not heard.
    after: cut this long after "Go now in peace" ends when "and we will" is not heard.
    alt_window: "and we will" counts only if it starts within this long after the dismissal.
    alt_pad: keep this much audio after "and we will".
    thanks / peace: only used by the fallback (the old rule), when "Go now in peace" is not heard.

    Rule: the end is the congregation's "Thanks be to God" right after "Go now in peace". If it
    is not heard: right after "and we will" if that is heard shortly after "Go now in peace", else
    `after` seconds after "Go now in peace" ends. Only when "Go now in peace" is not heard at all
    does the old rule run (the last "Thanks be to God", or the last "Serve the Lord").
    """
    d = dismissal[-1] if dismissal else None
    if d is not None:
        t = next((m for m in answer if d[1] - 0.5 <= m[0] <= d[1] + answer_window), None)
        if t:
            cut = snappy_cut(t[1] + answer_pad, words)
            return cut, f'"{answer_phrase}" right after "{phrase}" ({_fmt(d[1])}), cut right after it'
        a = next((m for m in alt if d[1] - 0.5 <= m[0] <= d[1] + alt_window), None)
        if a:
            cut = snappy_cut(a[1] + alt_pad, words)   # never cut in the middle of a word
            return cut, (f'"{answer_phrase}" not heard; "{alt_phrase}" right after "{phrase}" '
                         f'({_fmt(d[1])}), cut right after it')
        cut = d[1] + after
        cut = snappy_cut(cut, words)
        return cut, f'"{answer_phrase}" not heard; cut {after:g} s after "{phrase}" ({_fmt(d[1])})'
    return _choose_end_old(thanks, dismissal, words=words, peace=peace)


def _choose_end_old(thanks, dismissal, words=(), peace=()):
    """Old rule (fallback): the end is the last "Thanks be to God", or after the last "Serve the Lord".

    A "Thanks be to God" after a reading is not used: only the last one, after the dismissal.
    If the answer is too quiet it is not heard: then the cut is ANSWER_SEC after the pastor's
    "Serve the Lord", but only if the pastor stops there (no more talk at once).
    """
    d = dismissal[-1] if dismissal else None
    if d is None:
        return (thanks[-1][1], f'the last "{END_PHRASE_FALLBACK}"') if thanks else (None, "")
    t = next((m for m in thanks if d[1] - 0.5 <= m[0] <= d[1] + ANSWER_WAIT_SEC), None)
    if t:
        return t[1], f'the answer to "{DISMISSAL_PHRASE}" ({_fmt(d[1])})'
    nxt = next((w[1] for w in words if w[2] > d[1] and w[1] >= d[1] - 0.05 and _norm(w[0])), None)
    if nxt is not None and nxt - d[1] < GOES_ON_SEC:
        if any(d[0] - PEACE_BEFORE_SEC <= p[0] < d[0] for p in peace):
            cut = d[1] + ANSWER_SEC
            cut = snappy_cut(cut, words)
            return cut, f'"Go in peace, {DISMISSAL_PHRASE}" at {_fmt(d[1])}, no answer, so cut {ANSWER_SEC:g} s after it'
        return None, (f'"{DISMISSAL_PHRASE}" at {_fmt(d[1])} is not the dismissal (the talk goes on) '
                      f'and "{END_PHRASE_FALLBACK}" is not heard after it')
    return d[1] + ANSWER_SEC, f'not heard after "{DISMISSAL_PHRASE}" ({_fmt(d[1])}), so cut {ANSWER_SEC:g} s after it'


def _fmt(sec):
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def end_point(found, total, pad=0.0):
    """Where the kept audio ends: never after the file end.

    pad: the new rules cut right at the chosen word ("Go now in peace" + the seconds, or
    "and we will" + the small pad) so pad is 0. The old fallback keeps END_PAD_SEC (1 s).
    """
    return total if found is None else min(total, found + pad)


def frame_levels(audio, frame=int(RATE * FRAME_SEC)):
    """dBFS level of each frame of float mono audio."""
    n = len(audio) // frame
    if n == 0:
        return np.zeros(0)
    rms = np.sqrt(np.mean(audio[:n * frame].reshape(n, frame) ** 2, axis=1))
    return 20 * np.log10(np.maximum(rms, 1e-6))


def find_gaps(levels, end_sec, frame_sec=FRAME_SEC):
    """Pauses (start_sec, end_sec) before end_sec, at least GAP_MIN_SEC long."""
    stop = min(len(levels), int(end_sec / frame_sec))
    lv = levels[:stop]
    if not len(lv):
        return []
    loud = np.percentile(lv, 90)
    quiet = lv < max(-45.0, loud - GAP_DROP_DB)
    gaps, run = [], None
    for i, q in enumerate(np.append(quiet, False)):
        if q and run is None:
            run = i
        elif not q and run is not None:
            if (i - run) * frame_sec >= GAP_MIN_SEC:
                gaps.append((run * frame_sec, i * frame_sec))
            run = None
    return gaps


def is_sung(a, b, times):
    """True if the word times in part a..b look like a song: many words, spread over the part."""
    times = [t for t in times if a <= t < b]
    dur = b - a
    if len(times) < SONG_MIN_WORDS or len(times) / (dur / 60) < SONG_MIN_RATE:
        return False
    windows = len({int((t - a) // SPREAD_SEC) for t in times})
    return windows >= SONG_MIN_WINDOWS and windows >= SONG_MIN_COVER * dur / SPREAD_SEC


def choose_start(gm, gaps, words):
    """Where the kept audio starts, and a note for the log.

    gm: time of "Good morning". gaps: pauses before it. words: (text, start, prob)
    heard before it. The audio between pauses is split into parts. Going back from
    "Good morning", sung parts (many words, spread over the part) and short
    transitions are kept. The first long part that is not sung is the organ
    prelude: the cut is at its end.
    """
    cut = cut_point(gm)
    gaps = [g for g in gaps if gm - LOOKBACK_SEC <= g[0] and g[1] <= gm]
    times = [w[1] for w in words if _norm(w[0]) and w[2] >= WORD_MIN_PROB]
    edges = [max(0.0, gm - LOOKBACK_SEC)] + [g[1] for g in gaps]
    stops = [g[0] for g in gaps] + [gm]
    keep_from = None
    for a, b in reversed(list(zip(edges, stops))):
        if b - a < SONG_MIN_SEC:
            continue
        if is_sung(a, b, times):
            keep_from = a
            continue
        break
    if keep_from is None:
        return cut, "No choir found before it."
    start = max(0.0, keep_from - PAD_SEC)
    return start, "Choir (sung words) found before it. Keeping the song."


def fixed_models_dir():
    """The one model folder per PC, shared by every app version and copy of the .exe.

    On Windows: ``C:\\ProgramData\\ChurchRadio Studio\\models``.
    On a Mac: ``/Users/Shared/ChurchRadio Studio/models`` (every account on the Mac can use it).
    On Linux: ``~/.cache/churchradio-studio/models`` ($XDG_CACHE_HOME if set). Created on first use.
    """
    from paths import APP_NAME, APP_SLUG
    system = platform.system()
    if system == "Windows":
        return os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), APP_NAME, "models")
    if system == "Darwin":
        return os.path.join("/Users/Shared", APP_NAME, "models")
    cache = (os.environ.get("XDG_CACHE_HOME") or "").strip() or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(cache, APP_SLUG, "models")


def _app_base_dir():
    from paths import program_dir
    return program_dir()


def _copy_models_across(src_root, fixed):
    """Copy model folders from ``src_root`` that ``fixed`` does not have yet. Never deletes or
    overwrites anything. Only sub-directories are copied: a plain file would raise in copytree,
    and a model always arrives as a folder (the faster-whisper cache layout)."""
    if not (os.path.isdir(src_root) and os.access(src_root, os.R_OK)):
        return
    for entry in sorted(os.listdir(src_root)):
        src = os.path.join(src_root, entry)
        if os.path.isdir(src) and not os.path.exists(os.path.join(fixed, entry)):
            shutil.copytree(src, os.path.join(fixed, entry))


def _models_dir(models_folder=""):
    """Where the models are read from: always the fixed per-PC folder.

    ``models_folder`` from config.json and a ``models`` folder next to the app are one-time
    sources: any model they hold that the fixed folder does not is copied across (no
    download). The source is never changed or deleted, and a model already in the fixed
    folder is never overwritten. If the copy fails, a usable ``models_folder`` is used as is.
    """
    fixed = fixed_models_dir()
    os.makedirs(fixed, exist_ok=True)
    try:
        if models_folder and os.path.abspath(models_folder) != os.path.abspath(fixed):
            _copy_models_across(models_folder, fixed)
        _copy_models_across(os.path.join(_app_base_dir(), "models"), fixed)
    except OSError:
        if models_folder and os.path.isdir(models_folder):
            return models_folder
        raise
    return fixed


def _model_path(folder, name):
    """Path of a model already downloaded under ``folder`` (a faster-whisper cache), or None.

    faster-whisper (via huggingface_hub) downloads into ``<root>/models--<org>--faster-whisper-<name>/``
    and keeps the usable files in ``.../snapshots/<hash>/`` (holding ``model.bin`` + ``config.json``).
    Return that snapshot dir, or fall back to a plain ``<folder>/<name>`` layout if it is used.
    """
    pattern = "faster-whisper-" + name
    if os.path.isdir(os.path.join(folder, name)) and os.path.isfile(os.path.join(folder, name, "model.bin")):
        return os.path.join(folder, name)
    for dirpath, _dirnames, filenames in os.walk(folder):
        if pattern in dirpath and "model.bin" in filenames:
            return dirpath
    return None


def _model_ready(folder, name):
    """True if ``folder`` already holds a usable copy of the model (no download needed)."""
    return _model_path(folder, name) is not None


def physical_cores():
    """The number of physical CPU cores, or None if it cannot be told (then the caller guesses).

    Windows: GetLogicalProcessorInformationEx; Mac: sysctl hw.physicalcpu; Linux: the distinct
    (package, core) pairs under /sys/devices/system/cpu. No extra package is needed.
    """
    try:
        system = platform.system()
        if system == "Windows":
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            size = wintypes.DWORD(0)
            k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))  # 0 = RelationProcessorCore
            buf = ctypes.create_string_buffer(size.value)
            if not size.value or not k32.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(size)):
                return None
            n, off = 0, 0
            while off < size.value:  # each entry: Relationship (DWORD), Size (DWORD), ...
                n += 1
                off += int.from_bytes(buf.raw[off + 4:off + 8], "little")
            return n or None
        if system == "Darwin":
            out = subprocess.run(["sysctl", "-n", "hw.physicalcpu"], capture_output=True, text=True, timeout=5)
            return int(out.stdout.strip()) or None
        cores = set()
        for cpu in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/topology"):
            with open(os.path.join(cpu, "physical_package_id")) as p, open(os.path.join(cpu, "core_id")) as c:
                cores.add((p.read().strip(), c.read().strip()))
        return len(cores) or None
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None


def speech_threads():
    """CPU threads for the speech models: one per physical core, at most all threads but one.

    Measured on an 8-core, 16-thread PC (December 2026, five real services, OBS running):
    8 threads were 7 to 21 % faster than 15 every time (the two threads of one core share it,
    and more threads only wait on each other). The "all but one" cap keeps a thread free for
    the window on a PC whose cores have one thread each (as before).
    """
    logical = os.cpu_count() or 4
    return max(1, min(physical_cores() or logical, logical - 1))


_said = set()  # why the card is not used: each reason is logged once
_speech_device = ["auto", None]  # the setting ("auto" or "cpu") and what it chose ("cuda", "mlx", "cpu" or None)
_model_on = {}                     # model name -> "cuda" or "cpu"


ENGINES = ("whisper", "parakeet")
_engine = [ENGINES[0]]


def set_speech(cfg):
    """Take the speech recognition's settings from config.json: speech_engine ("whisper", the default,
    or "parakeet") and speech_device. Called before each search, so a change in Settings counts at once."""
    _engine[0] = engine_of(cfg)
    set_speech_device(cfg.get("speech_device", "auto"))


def engine_of(cfg):
    """The engine these settings choose ("whisper" if the value is missing or unknown)."""
    name = str(cfg.get("speech_engine") or "").strip().lower()
    return name if name in ENGINES else ENGINES[0]


def speech_engine():
    """The engine the next model asked for belongs to."""
    return _engine[0]


def set_speech_device(setting="auto"):
    """speech_device from config.json: "auto" uses the NVIDIA card when the speed-up pack is there
    (gpu.py), "cpu" never does. Also call it after the pack is downloaded: the choice is made again
    at the next model asked for."""
    _speech_device[:] = [str(setting or "auto").lower(), None]


def _mlx_wanted(cfg):
    """True if Parakeet is to run with MLX (a Mac with macOS 15 or newer, and it has not failed)."""
    if engine_of(cfg) != "parakeet" or str(cfg.get("speech_device", "auto")).lower() == "cpu":
        return False
    import parakeet
    return parakeet.mlx_supported() and not parakeet._mlx_failed


def _device():
    if _speech_device[1] is None:
        import gpu
        cfg = {"speech_engine": speech_engine(), "speech_device": _speech_device[0]}
        _speech_device[1] = "mlx" if _mlx_wanted(cfg) else "cuda" if gpu.ready(cfg) else "cpu"
    return _speech_device[1]


def engine_kinds(cfg):
    """The kinds of Parakeet's files (parakeet.FILES) this computer needs. The processor's always:
    it is what runs if anything else fails, also without internet."""
    import gpu
    card = gpu.supported() and gpu.wanted(cfg) and gpu.installed(gpu.PARAKEET_PACK)
    return ["int8"] + (["fp16"] if card else []) + (["mlx"] if _mlx_wanted(cfg) else [])


def speech_ready(cfg):
    """True if the chosen engine's models are on this computer (nothing to download)."""
    folder = _models_dir(cfg.get("models_folder", ""))
    if engine_of(cfg) == "parakeet":
        import parakeet
        return all(parakeet.model_dir(folder, kind) for kind in engine_kinds(cfg))
    return all(_model_ready(folder, name) for name in (MODEL_NAME, END_MODEL_NAME))


def fetch_speech(cfg, log=None):
    """Download what speech_ready misses. For Parakeet a build with Whisper can go on meanwhile."""
    if engine_of(cfg) == "parakeet":
        folder = _models_dir(cfg.get("models_folder", ""))
        for kind in engine_kinds(cfg):
            _parakeet_files(folder, kind, log)
        return
    set_speech(cfg)
    for name in (MODEL_NAME, END_MODEL_NAME):
        _get_model(cfg.get("models_folder", ""), name, log=log)


@contextlib.contextmanager
def _holding(lock):
    """with lock, but Cancel ends the wait for it: another thread may be downloading for minutes."""
    while not lock.acquire(timeout=0.3):
        check_stop()
    try:
        yield
    finally:
        lock.release()


def _parakeet_files(folder, kind, log=None):
    """The folder with this kind of Parakeet's files, downloaded if they are not here."""
    import parakeet
    with _holding(_download_locks[kind]):
        return parakeet.model_dir(folder, kind) or parakeet.download(folder, kind, log=log)


def _parakeet_on(device, folder, log):
    """(Parakeet on this device, its files), or (None, None) if it does not work there: "cuda" and
    "mlx" are tried, "cpu" must work (its files are downloaded if they are not here)."""
    import parakeet
    if device == "cpu":
        path = _parakeet_files(folder, "int8", log)
        return parakeet.load_cpu(path, speech_threads()), path
    import gpu
    if device == "cuda" and gpu.must_start_again(gpu.PARAKEET_PACK):
        return gpu.load_parakeet(None, log), None  # refused, with the reason: no download for nothing
    kind = "fp16" if device == "cuda" else "mlx"
    try:
        path = _parakeet_files(folder, kind, log)
    except parakeet.ParakeetError as e:
        if log:
            log(f"{e} The speech recognition runs on the CPU.")
        return None, None
    if device == "mlx":
        return parakeet.load_mlx(path, log), path
    return gpu.load_parakeet(path, log), path


def _get_parakeet(models_folder="", log=None):
    """Parakeet, ready to listen: one model for every search. Downloaded on first use. On the NVIDIA
    card or the CPU, as _get_model does."""
    import parakeet
    key = "parakeet"
    with _holding(_model_lock):
        want = _device()
        if want == "cpu" and _speech_device[0] == "nvidia":
            _say_why_no_card(log)
        if key in _models and _model_on.get(key, want) == want:
            return _models[key]
        folder = _models_dir(models_folder)
        model, path = _parakeet_on(want, folder, log)
        if model is None:  # until the settings are taken again (set_speech), or for good (gpu._failed)
            want = _speech_device[1] = "cpu"
            if key in _models and _model_on[key] == want:
                return _models[key]
            model, path = _parakeet_on(want, folder, log)
        _models[key], _model_on[key] = model, want
        if log:
            on = {"cuda": "the NVIDIA card", "mlx": "the Mac's graphics processor",
                  "cpu": f"the CPU, {speech_threads()} threads"}[want]
            log(f"Model Parakeet: loaded from {path} (runs on {on})")
        if want != "cpu":  # the processor's files too: a later build may need them, without internet
            try:
                _parakeet_files(folder, "int8", log)
            except parakeet.ParakeetError as e:
                if log:
                    log(f"The files for the processor, used if the other way fails, are not here yet: {e}")
    return model


def _say_why_no_card(log):
    """speech_device "nvidia": say once why the card is not used."""
    import gpu
    why = gpu.why_not({"speech_engine": speech_engine(), "speech_device": _speech_device[0]})
    if why and log and why not in _said and why not in gpu._failed.values():  # a failure is logged already
        _said.add(why)
        log(f"The NVIDIA card is not used: {why}. The speech recognition runs on the CPU.")


def _get_model(models_folder="", name=MODEL_NAME, log=None):
    """Load a model, downloading only on first run. With Parakeet chosen (set_speech) it is that one,
    whatever the name; the rest of this is about the Whisper models.

    If the model files are already in the folder it is loaded straight from disk
    (no network); otherwise it is downloaded once to the fixed per-PC folder.
    On the NVIDIA card when set_speech_device allows it and the card works (gpu.load tries it),
    else on the CPU with speech_threads() threads.
    ``log`` receives one line per model: where it was loaded from and what it runs on, or
    "downloading to <path> (first run only)".
    """
    if speech_engine() == "parakeet":
        return _get_parakeet(models_folder, log)
    folder = _models_dir(models_folder)
    path = _model_path(folder, name)  # existing model (no download) or None
    # Loaded again only if the device it is on is no longer the one chosen (the pack was downloaded,
    # the setting changed, the card failed). A model put into _models from outside is kept as it is.
    if name not in _models or (name in _model_on and _model_on[name] != (_device() if path else "cpu")):
        with _holding(_model_lock):
            want = _device() if path else "cpu"  # a model being downloaded is loaded on the CPU
            if want == "cpu" and _speech_device[0] == "nvidia":
                _say_why_no_card(log)
            if name not in _models or (name in _model_on and _model_on[name] != want):
                try:
                    from faster_whisper import WhisperModel
                except ImportError:
                    raise RuntimeError("Speech recognition is not installed. Run: pip install faster-whisper")
                model = None
                if want == "cuda":
                    import gpu
                    model = gpu.load(path, log)
                    if model is None:  # the card failed: the CPU from now on (gpu remembers why)
                        _speech_device[1] = "cpu"
                threads = speech_threads()
                if model is not None:
                    _model_on[name] = "cuda"
                elif path:
                    model = WhisperModel(path, device="cpu", compute_type="int8", cpu_threads=threads)
                    _model_on[name] = "cpu"
                else:
                    model = WhisperModel(name, device="cpu", compute_type="int8",
                                         cpu_threads=threads, download_root=folder)
                    _model_on[name] = "cpu"
                _models[name] = model
                _logged_models.discard(name)
    if log and name not in _logged_models:  # one line per model, not one per piece of audio
        _logged_models.add(name)
        on = {"cuda": " (runs on the NVIDIA card)",
              "cpu": f" (runs on the CPU, {speech_threads()} threads)"}.get(_model_on.get(name), "")
        if path:
            log(f"Model {name}: loaded from {path}{on}")
        else:
            log(f"Model {name}: downloading to {folder} (first run only)")
    return _models[name]


def find_start(src, phrase="Good morning", mode="Auto", search_minutes=SEARCH_MINUTES, models_folder="", log=None,
               min_sure=START_MIN_SURE, skip_sec=START_SKIP_SEC, words_file=None):
    """(gm_sec or None, start_sec, note). start_sec is where the kept audio begins.

    words_file: if given, the words heard are written there (to check a wrong or slow search).
    """
    if mode == "Keep start":
        return None, 0.0, "Keep start: nothing cut at the start."
    gm, audio, words = analyse(src, phrase, search_minutes, models_folder, log=log,
                               min_sure=min_sure, skip_sec=skip_sec, words_file=words_file)
    if gm is None:
        return None, 0.0, ""
    if mode == "Organ start":
        return gm, cut_point(gm), "Organ start: no choir check."
    return (gm,) + choose_start(gm, find_gaps(frame_levels(audio), gm), words)


def _read_audio(src, start=0.0, length=None, louder=False):
    """Mono 16 kHz float audio of src from start (s), length s or to the end.

    louder: make quiet speech (the congregation far from the microphone) as loud as the rest.
    """
    from audio import find_tool, run_tool
    seek = ["-ss", f"{start:.3f}"] if start > 0 else []
    span = ["-t", f"{length:.3f}"] if length else []
    r = run_tool([find_tool("ffmpeg"), "-v", "error", "-nostdin"] + seek + span +
                 ["-i", src, "-map", "0:a:0", "-vn"] + (["-af", "dynaudnorm=f=200:g=11"] if louder else []) +
                 ["-f", "s16le", "-ar", str(RATE), "-ac", "1", "-"], text=False)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("Could not read audio for the phrase search.")
    return np.frombuffer(r.stdout, "<i2").astype(np.float32) / 32768.0


def _transcribe(audio, models_folder="", name=MODEL_NAME, log=None, **extra):
    # No VAD filter: it drops speech over organ music. No conditioning: avoids loops in music.
    opts = dict(language="en", vad_filter=False, word_timestamps=True,
                condition_on_previous_text=False, beam_size=1)
    opts.update(extra)
    return _get_model(models_folder, name, log=log).transcribe(audio, **opts)[0]


def choose_hit(hits, min_sure=START_MIN_SURE, skip_sec=START_SKIP_SEC):
    """Which "Good morning" is the pastor's. hits: (start, end, sure) in time order.

    Chatter near the microphone during the prelude is sometimes heard as "Good morning",
    but the recogniser is much less sure of it than of the pastor at the microphone
    (11/1/2026: chatter 50 %, the pastor 95 %). So the first hit that is at least min_sure
    is used, looking at most skip_sec past the first hit (a later "Good morning", for
    example at the children's sermon, is never used). If no hit there is sure enough,
    the surest one there is used. Returns the chosen hit, or None.
    """
    if not hits:
        return None
    near = [h for h in hits if h[0] <= hits[0][0] + skip_sec]
    return next((h for h in near if h[2] >= min_sure), None) or max(near, key=lambda h: h[2])


def _hits(heard, phrase):
    """Every exact "Good morning" in heard (text, start, prob, end) as (start, end, sure)."""
    out = []
    for a, b in phrase_matches([(w[0], w[1], w[3]) for w in heard], phrase, min_ratio=1.0):
        inside = [w for w in heard if a <= w[1] <= b]
        out.append((a, b, sum(w[2] for w in inside) / len(inside) if inside else 0.0))
    return out


def analyse(src, phrase, search_minutes=SEARCH_MINUTES, models_folder="", log=None,
            min_sure=START_MIN_SURE, skip_sec=START_SKIP_SEC, words_file=None):
    """(phrase time or None, audio, words heard before it as (text, start, prob))."""
    audio = _read_audio(src, 0.0, search_minutes * 60)
    segs = _transcribe(audio, models_folder, log=log)

    heard = []
    state = {"gm": None}
    listen = max(skip_sec, HITS_AFTER_SEC)

    def words():
        for s in segs:
            check_stop()
            for w in s.words or []:
                heard.append((w.word, w.start, w.probability, w.end))
                if state["gm"] is not None and w.start > state["gm"] + listen:
                    return
                yield w.word, w.start
            if state["gm"] is not None and _decided(_hits(heard, phrase), min_sure, skip_sec):
                return  # checked before the next part of the recording is heard

    # Find the first "Good morning", then keep listening a while: a surer one soon after it
    # is the pastor's, and the first was chatter (see choose_hit). Listening stops as soon as
    # one is sure enough: choose_hit takes the first of those, so later ones change nothing.
    stream = words()
    first = match_phrase(stream, phrase)
    state["gm"] = first
    if first is not None:
        for _ in stream:
            pass
    upto = heard[-1][3] if first is not None and heard else len(audio) / RATE
    _write_words(words_file, heard, upto)
    if log:
        log(f"Listened to the first {_fmt(upto)} of the recording.")
    if first is None:
        return None, audio, [w[:3] for w in heard]
    hits = _hits(heard, phrase)
    chosen = choose_hit(hits, min_sure, skip_sec)
    gm = chosen[0] if chosen else first
    if log:
        _log_hits(heard, phrase, hits, chosen, min_sure, log)
    return gm, audio, [w[:3] for w in heard if w[1] < gm]


def _decided(hits, min_sure=START_MIN_SURE, skip_sec=START_SKIP_SEC):
    """True if choose_hit's answer cannot change with more hits: one it may use is sure enough."""
    return any(h[2] >= min_sure for h in hits if h[0] <= hits[0][0] + skip_sec)


def _write_words(words_file, heard, upto):
    """Write the words heard at the start (text, start, sure, end), up to upto (s), to words_file."""
    if not words_file:
        return
    try:
        with open(words_file, "w", encoding="utf-8") as f:
            f.write(f"Words heard from 0:00 to {_fmt(upto)}:\n")
            f.writelines(f"{_fmt(w[1])}  {w[0].strip()}  (sure {w[2]:.0%})\n" for w in heard)
    except OSError:
        pass


def _log_hits(heard, phrase, hits, chosen, min_sure, log):
    """One log line per "Good morning" heard (time, sureness, the words around it, used or not)."""
    for k, h in enumerate(hits, 1):
        a, b, prob = h
        before = " ".join(w[0].strip() for w in heard if a - 8 <= w[1] < a)
        after = " ".join(w[0].strip() for w in heard if b <= w[1] <= b + 8)
        if h == chosen:
            tag = "USED"
        elif chosen and a < chosen[0]:
            tag = f"skipped, less than {min_sure:.0%} sure" if prob < min_sure else "skipped"
        else:
            tag = "not used"
        log(f'"{phrase}" heard #{k} at {_fmt(a)} (sure {prob:.0%}, {tag}): ...{before} [{phrase}] {after}...')
    if chosen and chosen[2] < min_sure:
        log(f'No "{phrase}" was {min_sure:.0%} sure; used the surest one.')


WORDS_PIECE_SEC = 30.0          # to find songs with no words, listen to 30 s ...
WORDS_AT = (0.25, 0.5, 0.75)    # ... at these points of the song (an intro has no words)


def count_words(src, duration, models_folder="", log=None):
    """How many words the recogniser is sure of in a song (few or none = instrumental)."""
    if duration <= WORDS_PIECE_SEC * len(WORDS_AT):
        spans = [(0.0, None)]
    else:
        spans = [(duration * f - WORDS_PIECE_SEC / 2, WORDS_PIECE_SEC) for f in WORDS_AT]
    n = 0
    for start, length in spans:
        for s in _transcribe(_read_audio(src, start, length), models_folder, log=log):
            check_stop()
            n += sum(1 for w in s.words or [] if _norm(w.word) and w.probability >= WORD_MIN_PROB)
    return n


def _piece_starts(n):
    """Where each END_PIECE_SEC piece of n samples starts (s); the pieces overlap END_OVERLAP_SEC."""
    starts, step, a = [], END_PIECE_SEC - END_OVERLAP_SEC, 0.0
    while a * RATE < n:
        starts.append(a)
        if (a + END_PIECE_SEC) * RATE >= n:
            break
        a += step
    return starts


def _join_pieces(heard, offset):
    """Words (text, start, end, sure) from the pieces heard, as {piece start: (last, words)}.

    Each word is kept from the piece where it is not in the overlap at the end
    (the next piece hears it with more context).
    """
    words, step = [], END_PIECE_SEC - END_OVERLAP_SEC
    for a in sorted(heard):
        last, piece = heard[a]
        for text, start, end, sure in piece:
            if words and a + start < words[-1][1] - offset + 0.05:
                continue  # already kept from the piece before
            if not last and start >= step:
                continue  # the next piece keeps it
            words.append((text, offset + a + start, offset + a + end, sure))
    return words


def _hear_in_pieces(audio, offset, models_folder="", log=None, enough=None):
    """Words (text, start, end, sure) of audio, heard in short overlapping pieces.

    The pieces are heard from the end backwards. enough(words, heard_from): after each piece,
    with the words heard so far and the time (s) the first of them was heard from; True stops
    the search (the earlier pieces are not heard). Without it every piece is heard. The words
    of the pieces heard are the same as if all were heard, except near heard_from.
    """
    starts = _piece_starts(len(audio))
    heard = {}
    for i in reversed(range(len(starts))):
        a = starts[i]
        piece = audio[int(a * RATE):int((a + END_PIECE_SEC) * RATE)]
        # temperature 0 only: no re-try at higher temperatures when a piece looks unsure (music).
        # On a test (December 2026) it heard the same words, 22 % faster. Batching the pieces
        # (BatchedInferencePipeline) was 2.2x faster but heard fewer quiet words (87 % against
        # 92 %): the congregation's quiet answer decides the cut, so it is not used.
        segs = _transcribe(piece, models_folder, END_MODEL_NAME, log=log,
                           no_speech_threshold=None, beam_size=5, temperature=0.0)
        got = []
        for s in segs:
            check_stop()
            got.extend((w.word, w.start, w.end, w.probability) for w in s.words or [])
        heard[a] = (i == len(starts) - 1, got)
        if enough and i > 0 and enough(_join_pieces(heard, offset), offset + a):
            if log:
                log(f"Heard {len(heard)} of {len(starts)} pieces of {END_PIECE_SEC:g} s "
                    f"(from {_fmt(offset + a)}); the rest is not needed.")
            break
    return _join_pieces(heard, offset)


def find_end(src, total, phrase=END_PHRASE, after=0.0, search_minutes=END_SEARCH_MINUTES, models_folder="",
              words_file=None, end_after=END_AFTER_SEC, alt_phrase=END_ALT_PHRASE,
              alt_window=END_ALT_WINDOW, alt_pad=END_ALT_PAD, answer_phrase=END_ANSWER_PHRASE,
              answer_window=END_ANSWER_WINDOW, answer_pad=END_ANSWER_PAD, log=None):
    """(phrase end or None, end_sec, note). Searches the last search_minutes of the file.

    The end is the congregation's answer to "Go now in peace": right after "Thanks be to God"
    (answer_phrase) if it is heard within answer_window after it; else right after "and we will"
    if it is heard shortly after, else end_after seconds after "Go now in peace". Only when
    "Go now in peace" is not heard does the old "Thanks be to God" rule apply (fallback).
    total: length of the file (s). after: never look before this time (the service start).
    words_file: if given, the words heard are written there (to check a wrong cut).
    If nothing is found, end_sec is total (nothing cut at the end).
    """
    if not phrase.strip() or not total:
        return None, total, ""
    offset = max(0.0, after, total - search_minutes * 60)
    if offset >= total:
        return None, total, ""
    # Quiet parts are not skipped (no_speech_threshold=None): the answer is quiet and short.
    # No hotwords: with them the recogniser "hears" the phrases in the music after the service.
    # Heard from the end backwards: once "Go now in peace" is heard (the last one is the one
    # used) with all that follows it, the earlier pieces would change nothing. A match is
    # trusted only END_OVERLAP_SEC past where the hearing began (a word cut there is heard whole).
    heard_from = [offset]

    def enough(words, start):
        if any(m[0] >= start + END_OVERLAP_SEC for m in phrase_matches(words, phrase)):
            heard_from[0] = start
            return True
        return False

    words = _hear_in_pieces(_read_audio(src, offset, total - offset, louder=True), offset,
                            models_folder, log=log, enough=enough)
    if words_file:
        try:
            with open(words_file, "w", encoding="utf-8") as f:
                f.write(f"Words heard from {_fmt(heard_from[0])} to the end ({_fmt(total)}):\n")
                f.writelines(f"{_fmt(w[1])}  {w[0].strip()}  (sure {w[3]:.0%})\n" for w in words)
        except OSError:
            pass
    dismissal = sorted(phrase_matches(words, phrase))
    alt = sorted(phrase_matches(words, alt_phrase)) if alt_phrase.strip() else []
    answers = ((answer_phrase,) + ANSWER_OTHER) if answer_phrase.strip() else ()
    answer = sorted(m for p in answers for m in phrase_matches(words, p))
    if dismissal and log:
        _log_answers(words, dismissal[-1], answer, answer_window, log, phrase, answer_phrase)
    if dismissal:
        # The cut is right at the chosen words ("Thanks be to God" or "and we will" + the small
        # pad, or the dismissal + the seconds). No extra pad -- "5 s" means 5 s after.
        found, note = choose_end(dismissal, words, alt, after=end_after, alt_window=alt_window,
                                 alt_pad=alt_pad, answer=answer, answer_window=answer_window,
                                 answer_pad=answer_pad, phrase=phrase, answer_phrase=answer_phrase,
                                 alt_phrase=alt_phrase)
        pad = 0.0
    else:
        # The dismissal not heard: fall back to the old "Thanks be to God" rule (1 s pad).
        thanks = sorted(m for p in (END_PHRASE_FALLBACK,) + ANSWER_OTHER for m in phrase_matches(words, p))
        peace = phrase_matches(words, DISMISSAL_OTHER)
        serve = sorted(phrase_matches(words, DISMISSAL_PHRASE) + peace)
        found, note = _choose_end_old(thanks, serve, words, peace)
        if found is not None:
            note = f'no "{phrase}" heard, old rule: ' + note
        pad = END_PAD_SEC
    if found is None:
        return None, total, note
    return found, end_point(found, total, pad), note


def _log_answers(words, d, answer, window, log, phrase=END_PHRASE, answer_phrase=END_ANSWER_PHRASE):
    """One log line per "Thanks be to God" heard soon after the dismissal, with how sure
    the recogniser was of it (for checking a wrong cut; the cut does not depend on it)."""
    for a, b in answer:
        if d[1] - 0.5 <= a <= d[1] + window:
            inside = [w for w in words if a <= w[1] <= b and len(w) > 3]
            sure = sum(w[3] for w in inside) / len(inside) if inside else 0.0
            log(f'"{answer_phrase}" heard at {_fmt(a)}, {a - d[1]:.1f} s after "{phrase}" '
                f'(sure {sure:.0%}): ' + " ".join(w[0].strip() for w in words if a <= w[1] <= b))
