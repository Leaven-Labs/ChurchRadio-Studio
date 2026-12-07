"""The NVIDIA speed-up pack: lets the speech recognition run on an NVIDIA graphics card (CUDA).

    if gpu.offer_due(cfg): ...               # an NVIDIA card is here and the pack is not: ask once
    gpu.download(progress, stopped)          # NVIDIA's cuBLAS, checked, into folder()
    model = gpu.load(path, log)              # a WhisperModel on the card, or None (then the CPU)

Windows only (faster-whisper has no CUDA on the Mac; on Linux the libraries would have to be found
before the program starts). ctranslate2's Windows wheel carries cudnn64_9.dll; it needs cuBLAS 12
besides. Measured in December 2026 (CLAUDE.md): only cublas64_12.dll and cublasLt64_12.dll are
loaded, cuDNN's own sub-libraries are not, and the end search was 2 to 5 times faster than on the
CPU (a GTX 1650 Super against 8 cores).

The two DLLs come from NVIDIA's own package on PyPI (nvidia-cublas-cu12, the version below), taken
only from that exact address and used only if the download and each DLL match the SHA-256 written
here (as updates.py checks the app's own downloads). They go to a folder per PC next to the speech
models (C:\\ProgramData\\ChurchRadio Studio\\nvidia), so an update or a reinstall keeps them.
Change the version only together with ctranslate2 (requirements.txt): its CUDA must match.

If the card, its driver or the pack fails, the speech recognition runs on the CPU as before.
"""
import hashlib
import os
import shutil
import sys
import zipfile

import paths

PACKAGE = "nvidia-cublas-cu12 12.8.4.1"
WHEEL = "nvidia_cublas_cu12-12.8.4.1-py3-none-win_amd64.whl"
URL = ("https://files.pythonhosted.org/packages/70/61/7d7b3c70186fb651d0fbd35b01dbfc8e755f69fd58f817f3d0f642"
       "df20c3/" + WHEEL)
WHEEL_SHA256 = "47e9b82132fa8d2b4944e708049229601448aaad7e6f296f630f2d1a32de35af"
WHEEL_BYTES = 567544208
# name in the folder: (path inside the wheel, size, SHA-256)
FILES = {
    "cublas64_12.dll": ("nvidia/cublas/bin/cublas64_12.dll", 113716224,
                        "9513540e4ec4c51ee9e7304138c2cc255c29a8c181f9e80c38efa25738becd99"),
    "cublasLt64_12.dll": ("nvidia/cublas/bin/cublasLt64_12.dll", 674667520,
                          "b199d1ff892a81b7fd3d57ba1781549609b41500b36008fef326038393ad46c7"),
}
LICENSE = ("nvidia_cublas_cu12-12.8.4.1.dist-info/License.txt", "NVIDIA License.txt")
DOWNLOAD_MB = round(WHEEL_BYTES / 1e6)                          # what the offer says (568 MB)
DISK_MB = round(sum(f[1] for f in FILES.values()) / 1e6)        # 788 MB
COMPUTE_TYPE = "int8_float16"  # the int8 models, worked out in float16 on the card


class GpuError(Exception):
    """The pack could not be downloaded or put in place (the message says why, in plain words)."""


def supported():
    """True on a system the pack is made for (64-bit Windows)."""
    return sys.platform == "win32" and sys.maxsize > 2 ** 32


def folder():
    """Where the pack lives: next to the speech models, one per PC (CHURCHRADIO_GPU_DIR for tests)."""
    d = (os.environ.get("CHURCHRADIO_GPU_DIR") or "").strip()
    if d:
        return d
    import prelude
    return os.path.join(os.path.dirname(prelude.fixed_models_dir()), "nvidia")


def card_count():
    """How many CUDA devices ctranslate2 can use (0 without an NVIDIA card or its driver)."""
    if not supported():
        return 0
    try:
        import ctranslate2
        return int(ctranslate2.get_cuda_device_count())
    except Exception:  # noqa: BLE001  no driver, an old driver, or no ctranslate2: no card for us
        return 0


def installed():
    """True if both DLLs are in folder() with their full size (the checksum is checked once, when
    they are put there: reading 788 MB at each start would be slow)."""
    return all(os.path.getsize(p) == size if os.path.isfile(p) else False
               for p, size in ((os.path.join(folder(), n), f[1]) for n, f in FILES.items()))


def wanted(cfg):
    """True if the settings let the speech recognition use the card ("speech_device": "auto")."""
    return str(cfg.get("speech_device", "auto")).lower() != "cpu"


def offer_due(cfg, cards=None):
    """True if the pack is to be offered now: an NVIDIA card is here, the pack is not, and the
    person has not answered this offer in this version of the app (`gpu_offer` in config.json:
    the version it was last answered in, or "never")."""
    if not supported() or installed() or not wanted(cfg):
        return False
    answered = str(cfg.get("gpu_offer", ""))
    if answered == "never" or answered == paths.version():
        return False
    return (card_count() if cards is None else cards) > 0


def remove():
    """Delete the pack (the speech recognition then runs on the CPU)."""
    shutil.rmtree(folder(), ignore_errors=True)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def download(progress=None, stopped=None, url=URL):
    """Download NVIDIA's package, check it, and put the two DLLs (and NVIDIA's license) into folder().
    progress(bytes so far, bytes in all); stopped() true ends it (updates.Cancelled). Nothing is
    left half-done: the files are checked in a temporary folder, then moved in."""
    import updates  # the same internet code as the app's own updates (proxy, trusted sites)
    if url != URL and not url.startswith("file:"):
        raise GpuError("The pack is only taken from NVIDIA's package on PyPI.")
    target = folder()
    work = target + ".part"
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    wheel = os.path.join(work, WHEEL)
    digest, got = hashlib.sha256(), 0
    try:
        with updates._open(url, "application/octet-stream") as resp, open(wheel, "wb") as fh:
            while True:
                if stopped and stopped():
                    raise updates.Cancelled()
                block = resp.read(1024 * 1024)
                if not block:
                    break
                got += len(block)
                if got > WHEEL_BYTES:
                    raise GpuError("The download is larger than NVIDIA's package: not used.")
                fh.write(block)
                digest.update(block)
                if progress:
                    progress(got, WHEEL_BYTES)
        if digest.hexdigest() != WHEEL_SHA256:
            raise GpuError("The download does not match its checksum (it is broken or was changed): not used. "
                           "Try again later.")
        with zipfile.ZipFile(wheel) as z:
            for name, (inner, size, sha) in FILES.items():
                if z.getinfo(inner).file_size != size:
                    raise GpuError(f"{name} in NVIDIA's package is not the expected one: not used.")
                with z.open(inner) as src, open(os.path.join(work, name), "wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                if _sha256(os.path.join(work, name)) != sha:
                    raise GpuError(f"{name} does not match its checksum: not used.")
            try:
                with z.open(LICENSE[0]) as src, open(os.path.join(work, LICENSE[1]), "wb") as dst:
                    shutil.copyfileobj(src, dst)
            except KeyError:
                pass  # only the license text is missing
        os.remove(wheel)
        shutil.rmtree(target, ignore_errors=True)
        os.replace(work, target)
    except updates.Cancelled:
        shutil.rmtree(work, ignore_errors=True)
        raise
    except GpuError:
        shutil.rmtree(work, ignore_errors=True)
        raise
    except Exception as e:  # noqa: BLE001  the network, the disk, a broken zip: said in plain words
        shutil.rmtree(work, ignore_errors=True)
        import urllib.error
        if isinstance(e, urllib.error.URLError):
            raise GpuError(f"Could not reach the download ({getattr(e, 'reason', e)}). "
                           "Check the internet connection.") from e
        raise GpuError(f"The download failed: {e}") from e
    return target


def _activate():
    """Let ctranslate2 find the DLLs. It loads cuBLAS with a plain LoadLibrary, which looks in PATH
    (os.add_dll_directory alone was not enough when it was tried)."""
    d = folder()
    if d not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    try:
        os.add_dll_directory(d)
    except (AttributeError, OSError):
        pass


_failed = []  # the reason the card failed in this run of the app (then it is not tried again)


def ready(cfg):
    """True if the next model should be loaded on the card."""
    return supported() and wanted(cfg) and not _failed and installed() and card_count() > 0


def load(path, log=None):
    """A WhisperModel for the model files at `path` on the NVIDIA card, tried on a second of
    silence (that loads cuBLAS and runs the whole model once), or None if anything fails: the
    caller then loads it on the CPU. The reason is logged once."""
    try:
        _activate()
        import numpy as np
        from faster_whisper import WhisperModel
        model = WhisperModel(path, device="cuda", compute_type=COMPUTE_TYPE)
        segs, _info = model.transcribe(np.zeros(16000, dtype=np.float32), language="en", beam_size=1,
                                       temperature=0.0, word_timestamps=True)
        list(segs)
        return model
    except Exception as e:  # noqa: BLE001  any failure of the card: the CPU is used
        _failed.append(str(e))
        if log:
            log(f"The NVIDIA card could not be used ({e}); the speech recognition runs on the CPU.")
        return None
