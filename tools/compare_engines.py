"""Whisper and Parakeet on the same recordings: where does each cut the service, and how fast?

    python tools/compare_engines.py "C:\\OBS Recordings\\service 11.01.2026.mkv" ... [--device auto|cpu|nvidia]

Uses the settings of the app (config.json), but changes none of its files: no cuts are remembered. The
words each engine heard go to the current folder ("<recording> <engine> start words.txt" and "... end
words.txt"). Each search runs in a process of its own: the two engines cannot share the NVIDIA card.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import builder  # noqa: E402

ENGINES = ("whisper", "parakeet")
MARK = "RESULT "  # before the one line a single run gives back


def one(path, engine, device, words_to):
    """Find the cuts of one recording with one engine. Returns {"start", "end", "seconds", "note"}."""
    cfg = {**builder.load_config(), "speech_engine": engine, "speech_device": device}
    lines = []
    was = os.environ.get("CHURCHRADIO_DATA_DIR")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["CHURCHRADIO_DATA_DIR"] = tmp  # start_words.txt and end_words.txt go there
        try:
            began = time.monotonic()
            start = builder.find_service_start(path, cfg, cfg.get("service_start", "Auto"), log=lines.append)
            end = builder.find_service_end(path, cfg, start, log=lines.append)
            seconds = time.monotonic() - began
        finally:
            if was is None:
                del os.environ["CHURCHRADIO_DATA_DIR"]
            else:
                os.environ["CHURCHRADIO_DATA_DIR"] = was
        name = os.path.splitext(os.path.basename(path))[0]
        for part in ("start", "end"):
            words = os.path.join(tmp, part + "_words.txt")
            if os.path.exists(words):
                shutil.copyfile(words, os.path.join(words_to, f"{name} {engine} {part} words.txt"))
    return {"start": start, "end": end, "seconds": seconds, "note": "\n".join(lines)}


def in_a_process(path, engine, device):
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--one", engine, "--device", device, path],
                       capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    for line in r.stdout.splitlines():
        if line.startswith(MARK):
            return json.loads(line[len(MARK):])
    raise RuntimeError((r.stderr.strip().splitlines() or [f"it ended with code {r.returncode}"])[-1])


def compare(paths, device="auto", find=in_a_process):
    """One row per recording and engine; a search that fails is a row that says why."""
    rows = []
    for path in paths:
        for engine in ENGINES:
            try:
                found = find(path, engine, device)
            except Exception as e:  # noqa: BLE001
                found = {"start": None, "end": None, "seconds": None, "note": f"failed: {e}"}
            rows.append({"file": os.path.basename(path), "engine": engine, **found})
    return rows


def clock(sec):
    if sec is None:
        return "-"
    sec = round(sec, 1)
    h, m = int(sec // 3600), int(sec % 3600 // 60)
    return (f"{h}:{m:02d}" if h else str(m)) + f":{sec % 60:04.1f}"


def table(rows):
    """The rows as text; Parakeet's rows say how far its cuts are from Whisper's, in seconds."""
    out = [("Recording", "Engine", "Start cut", "End cut", "Took", "Start diff", "End diff")]
    whisper = {r["file"]: r for r in rows if r["engine"] == "whisper"}
    for r in rows:
        w = whisper.get(r["file"], {}) if r["engine"] != "whisper" else {}
        diff = [f"{r[k] - w[k]:+.1f}" if r[k] is not None and w.get(k) is not None else "" for k in ("start", "end")]
        took = "failed" if r["seconds"] is None else f"{r['seconds']:.0f} s"
        out.append((r["file"], r["engine"], clock(r["start"]), clock(r["end"]), took, *diff))
    widths = [max(len(row[i]) for row in out) for i in range(len(out[0]))]
    return "\n".join("  ".join(c.ljust(n) for c, n in zip(row, widths)).rstrip() for row in out)


def main():
    p = argparse.ArgumentParser(description="Compare the cuts of Whisper and Parakeet.")
    p.add_argument("recordings", nargs="+")
    p.add_argument("--device", choices=("auto", "cpu", "nvidia"), default="auto")
    p.add_argument("--one", choices=ENGINES, help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.one:
        print(MARK + json.dumps(one(a.recordings[0], a.one, a.device, os.getcwd())))
        return
    rows = compare(a.recordings, a.device)
    for r in rows:
        print(f"== {r['file']}, {r['engine']}\n{r['note']}\n")
    print(table(rows))


if __name__ == "__main__":
    main()
