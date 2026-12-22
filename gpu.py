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
Change the versions only together with ctranslate2 and onnxruntime (requirements.txt): the CUDA must match.

Parakeet (parakeet.py) needs a pack of its own, PARAKEET_PACK: onnxruntime's build for NVIDIA cards
and CUDA 13 (so a newer driver). Its folder goes first on sys.path before onnxruntime is imported, so
it takes the place of the onnxruntime in the program. It cannot be used in the same run of the app
after Whisper or the program's own onnxruntime: ctranslate2 loads its own cudnn64_9.dll (CUDA 12)
when it is imported, and Parakeet's pack has another file of that name.

If the card, its driver or the pack fails, the speech recognition runs on the CPU as before.
"""
import dataclasses
import hashlib
import json
import os
import shutil
import sys
import zipfile

import paths

PYPI = "https://files.pythonhosted.org/packages/"  # the only place a pack comes from
COMPUTE_TYPE = "int8_float16"  # Whisper's int8 models, worked out in float16 on the card
MANIFEST = "pack.json"         # in a pack's folder: what was put there


@dataclasses.dataclass
class Wheel:
    """One package from PyPI and what is taken from it."""
    url: str
    size: int
    sha256: str
    files: dict = dataclasses.field(default_factory=dict)  # name in the folder: (path inside, size or None, SHA-256 or None)
    package: str = ""       # this whole folder of the wheel too, ...
    leave_out: tuple = ()   # ... but not the files with these names
    license: tuple = ()     # (path inside, name in the folder)


@dataclasses.dataclass
class Pack:
    name: str               # as the person reads it
    folder_name: str
    offer_key: str          # in config.json: when the offer was last answered
    disk_mb: int
    wheels: list
    cuda: int = 0           # the driver must support this CUDA version (13000 = 13.0)

    @property
    def download_mb(self):
        return round(sum(w.size for w in self.wheels) / 1e6)


WHISPER_PACK = Pack("NVIDIA's cuBLAS", "nvidia", "gpu_offer", 788, [Wheel(
    PYPI + "70/61/7d7b3c70186fb651d0fbd35b01dbfc8e755f69fd58f817f3d0f642df20c3/"
    "nvidia_cublas_cu12-12.8.4.1-py3-none-win_amd64.whl",
    567544208, "47e9b82132fa8d2b4944e708049229601448aaad7e6f296f630f2d1a32de35af",
    {"cublas64_12.dll": ("nvidia/cublas/bin/cublas64_12.dll", 113716224,
                         "9513540e4ec4c51ee9e7304138c2cc255c29a8c181f9e80c38efa25738becd99"),
     "cublasLt64_12.dll": ("nvidia/cublas/bin/cublasLt64_12.dll", 674667520,
                           "b199d1ff892a81b7fd3d57ba1781549609b41500b36008fef326038393ad46c7")},
    license=("nvidia_cublas_cu12-12.8.4.1.dist-info/License.txt", "NVIDIA License.txt"))])


def _nvidia(address, name, version, size, sha256, inner, dlls):
    """One of NVIDIA's packages for Parakeet: its DLLs go to bin, its license next to it."""
    return Wheel(f"{PYPI}{address}/{name}-{version}-py3-none-win_amd64.whl", size, sha256,
                 {"bin/" + d: (inner + d, None, None) for d in dlls},
                 license=(f"{name}-{version}.dist-info/licenses/LICENSE", f"{name} License.txt"))


_CU13 = "nvidia/cu13/bin/x86_64/"
PARAKEET_PACK = Pack("NVIDIA's libraries for Parakeet", "nvidia-parakeet", "gpu_offer_parakeet", 1704, [
    Wheel(PYPI + "ee/3b/6ce3c2548db5f8f3e639373640fa7f7fcdbcbce7b754971c0b293ab105b5/"
          "onnxruntime_gpu-1.32.0-cp312-cp312-win_amd64.whl",
          157765830, "d8bc5d7668872889d605c1e7253581e021db7dea41a142ad2ab78d6d96f3f289",
          package="onnxruntime", leave_out=("onnxruntime_providers_tensorrt.dll",)),
    _nvidia("37/8c/a1a67a5279c74ee8c81645b7525f20fe9a7470015d5af6c6a0146a9b6977",
            "nvidia_cuda_runtime", "13.5.76", 2799982,
            "424d690b162ede9cfca058fb9f48a195d34cd67a424040a75fceb467b5caf9c8", _CU13, ["cudart64_13.dll"]),
    _nvidia("9c/ee/fe8d7ad2c5b1622f468679ac61f2d45e046c93e9c53db5a22e8049ce1a02",
            "nvidia_cuda_nvrtc", "13.5.79", 50215425,
            "2c0103d6359b7e4cc772545e61cc0e0c7eb2cc5c20065bd6439293f20eea969f", _CU13,
            ["nvrtc64_130_0.dll", "nvrtc-builtins64_135.dll"]),
    _nvidia("29/cc/bcf51cdb1086e551c63af58ec0cd2d2bdf97c1e7319f7f751ef7cd028375",
            "nvidia_cufft", "12.5.0.65", 165610015,
            "4c14de5c90208d5d50c1e2edaa2be6777d9bc7938974a55add94606c0ce20ef7", _CU13, ["cufft64_12.dll"]),
    _nvidia("a9/c8/1cffcc871945b15f841dc38b0667cc9c47581e355765f6a334e5718bdf5f",
            "nvidia_cublas", "13.11.0.59", 382714188,
            "d588500dea1bbb55139862456cfb9d869c984ffd408a28f04351a47f19eec3b0", _CU13,
            ["cublas64_13.dll", "cublasLt64_13.dll"]),
    _nvidia("72/1f/be49a32a69014d8fb1d11542928deb9bb23c187c8164a3b4d091d33986a4",
            "nvidia_cudnn_cu13", "9.29.0.40", 408467699,
            "62d58751d449331dd064c94935a8c89b39c8812b27c10b793e1c457f7a87b0c5", "nvidia/cudnn/bin/",
            ["cudnn64_9.dll", "cudnn_adv64_9.dll", "cudnn_cnn64_9.dll", "cudnn_engines_precompiled64_9.dll",
             "cudnn_engines_runtime_compiled64_9.dll", "cudnn_engines_tensor_ir64_9.dll", "cudnn_ext64_9.dll",
             "cudnn_graph64_9.dll", "cudnn_heuristic64_9.dll", "cudnn_ops64_9.dll"]),
], cuda=13000)


class GpuError(Exception):
    """The pack could not be downloaded or put in place (the message says why, in plain words)."""


def supported():
    """True on a system the packs are made for (64-bit Windows)."""
    return sys.platform == "win32" and sys.maxsize > 2 ** 32


def pack_for(cfg):
    """The pack of the speech engine these settings choose."""
    import prelude
    return PARAKEET_PACK if prelude.engine_of(cfg) == "parakeet" else WHISPER_PACK


def folder(pack=None):
    """Where a pack lives: next to the speech models, one per PC (CHURCHRADIO_GPU_DIR for tests: the
    folder of Whisper's pack, the other one is next to it)."""
    pack = pack or WHISPER_PACK
    d = (os.environ.get("CHURCHRADIO_GPU_DIR") or "").strip()
    if d:
        return os.path.join(os.path.dirname(d), pack.folder_name) if pack is not WHISPER_PACK else d
    import prelude
    return os.path.join(os.path.dirname(prelude.fixed_models_dir()), pack.folder_name)


def driver():
    """(NVIDIA cards, the CUDA version their driver supports, for example 13010), asked of the driver
    itself; (0, 0) without one."""
    if not supported():
        return 0, 0
    try:
        import ctypes
        cuda, cards, version = ctypes.WinDLL("nvcuda.dll"), ctypes.c_int(0), ctypes.c_int(0)
        if cuda.cuInit(0) or cuda.cuDeviceGetCount(ctypes.byref(cards)) \
                or cuda.cuDriverGetVersion(ctypes.byref(version)):
            return 0, 0
        return cards.value, version.value
    except (OSError, AttributeError):
        return 0, 0


def card_count():
    """How many CUDA devices ctranslate2 can use (0 without an NVIDIA card or its driver)."""
    if not supported():
        return 0
    try:
        import ctranslate2
        return int(ctranslate2.get_cuda_device_count())
    except Exception:  # noqa: BLE001  no driver, an old driver, or no ctranslate2: no card for us
        return 0


def _versions(pack):
    return [w.sha256 for w in pack.wheels]


def installed(pack=None):
    """True if every file of the pack is in its folder with its full size (the checksums are checked
    once, when they are put there: reading over 700 MB at each start would be slow)."""
    pack = pack or WHISPER_PACK
    d = folder(pack)
    sizes = {n: f[1] for w in pack.wheels for n, f in w.files.items()}
    if None in sizes.values() or any(w.package for w in pack.wheels):
        try:
            with open(os.path.join(d, MANIFEST), encoding="utf-8") as fh:
                there = json.load(fh)
            if there["wheels"] != _versions(pack):
                return False  # made for another version of the app
            sizes = there["files"]
        except (OSError, ValueError, KeyError, TypeError):
            return False
    return all(os.path.isfile(p) and os.path.getsize(p) == size
               for p, size in ((os.path.join(d, n), size) for n, size in sizes.items()))


def wanted(cfg):
    """True if the settings let the speech recognition use the card ("speech_device" not "cpu")."""
    return str(cfg.get("speech_device", "auto")).lower() != "cpu"


def driver_too_old(cfg):
    """True if there is a card, but its driver is too old for the chosen engine's pack."""
    pack = pack_for(cfg)
    if not pack.cuda:
        return False
    cards, version = driver()
    return cards > 0 and version < pack.cuda


def _cards(pack):
    """The cards this pack can use. Not through ctranslate2 for Parakeet (see the top of the file)."""
    if not pack.cuda:
        return card_count()
    cards, version = driver()
    return cards if version >= pack.cuda else 0


def offer_due(cfg, cards=None):
    """True if the chosen engine's pack is to be offered now: a card that can use it is here, the pack
    is not, and the person has not answered this offer in this version of the app (`gpu_offer` or
    `gpu_offer_parakeet` in config.json: the version it was last answered in, or "never")."""
    pack = pack_for(cfg)
    if not supported() or installed(pack) or not wanted(cfg):
        return False
    answered = str(cfg.get(pack.offer_key, ""))
    if answered == "never" or answered == paths.version():
        return False
    return (_cards(pack) if cards is None else cards) > 0


def remove(pack=None):
    """Delete a pack (the speech recognition then runs on the CPU)."""
    shutil.rmtree(folder(pack), ignore_errors=True)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _get(wheel, path, told, stopped):
    """Download one wheel to path and check it. told(bytes of it so far)."""
    import updates  # the same internet code as the app's own updates (proxy, trusted sites)
    digest, got = hashlib.sha256(), 0
    with updates._open(wheel.url, "application/octet-stream") as resp, open(path, "wb") as fh:
        while True:
            if stopped and stopped():
                raise updates.Cancelled()
            block = resp.read(1024 * 1024)
            if not block:
                break
            got += len(block)
            if got > wheel.size:
                raise GpuError("The download is larger than NVIDIA's package: not used.")
            fh.write(block)
            digest.update(block)
            told(got)
    if digest.hexdigest() != wheel.sha256:
        raise GpuError("The download does not match its checksum (it is broken or was changed): not used. "
                       "Try again later.")


def _unpack(wheel, path, work):
    """Take the files of one wheel (checked already) into work. Returns {name: size}."""
    put = {}
    with zipfile.ZipFile(path) as z:
        def take(inner, name):
            target = os.path.join(work, *name.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(inner) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            put[name] = z.getinfo(inner).file_size
            return target

        for name, (inner, size, sha) in wheel.files.items():
            if size is not None and z.getinfo(inner).file_size != size:
                raise GpuError(f"{name} in NVIDIA's package is not the expected one: not used.")
            if sha is not None and _sha256(take(inner, name)) != sha:
                raise GpuError(f"{name} does not match its checksum: not used.")
            if sha is None:
                take(inner, name)
        for info in z.infolist() if wheel.package else ():
            parts = info.filename.split("/")
            if parts[0] == wheel.package and not info.is_dir() and parts[-1] not in wheel.leave_out:
                take(info.filename, info.filename)
        if wheel.license:
            try:
                take(*wheel.license)
            except KeyError:
                pass  # only the license text is missing
    return put


def download(progress=None, stopped=None, pack=None):
    """Download a pack's packages, check them, and put their DLLs (and licenses) into its folder.
    progress(bytes so far, bytes in all); stopped() true ends it (updates.Cancelled). Nothing is
    left half-done: the files are checked in a temporary folder, then moved in."""
    import updates
    pack = pack or WHISPER_PACK
    if not all(w.url.startswith((PYPI, "file:")) for w in pack.wheels):
        raise GpuError("The pack is only taken from the packages on PyPI.")
    target = folder(pack)
    work = target + ".part"
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    total, before, put = sum(w.size for w in pack.wheels), 0, {}
    try:
        for wheel in pack.wheels:
            path = os.path.join(work, "download.whl")
            _get(wheel, path, lambda got, before=before: progress and progress(before + got, total), stopped)
            put.update(_unpack(wheel, path, work))
            os.remove(path)
            before += wheel.size
        if pack is not WHISPER_PACK:
            with open(os.path.join(work, MANIFEST), "w", encoding="utf-8") as fh:
                json.dump({"wheels": _versions(pack), "files": put}, fh, indent=1)
        shutil.rmtree(target, ignore_errors=True)
        os.replace(work, target)
    except (updates.Cancelled, GpuError):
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


def _activate(d):
    """Let the libraries find the DLLs in d. ctranslate2 loads cuBLAS with a plain LoadLibrary, which
    looks in PATH (os.add_dll_directory alone was not enough when it was tried)."""
    if d not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    try:
        os.add_dll_directory(d)
    except (AttributeError, OSError):
        pass


AGAIN = "another speech engine was used before: start the app again to use the card"
_failed = {}  # folder name of a pack: why the card failed in this run of the app (it is not tried again)


def why_not(cfg):
    """Why the chosen engine does not run on the card, in plain words ("" if it can)."""
    pack = pack_for(cfg)
    if not supported():
        return "this works on Windows only"
    if not wanted(cfg):
        return "Settings say to use the processor"
    if pack.folder_name in _failed:
        return _failed[pack.folder_name]
    if driver_too_old(cfg):
        return "its driver is too old for this: update the NVIDIA driver"
    if not installed(pack):
        return f"{pack.name}: not downloaded yet"
    if not _cards(pack):
        return "no NVIDIA card was found"
    return ""


def ready(cfg):
    """True if the next model should be loaded on the card."""
    return not why_not(cfg)


def must_start_again(pack):
    """True if Parakeet's pack cannot be used in this run of the app: Whisper or the program's own
    onnxruntime was loaded before (see the top of the file)."""
    return pack is PARAKEET_PACK and ("ctranslate2" in sys.modules or "onnxruntime" in sys.modules)


def _fail(pack, why, log):
    _failed[pack.folder_name] = why
    if log:
        log(f"The NVIDIA card could not be used ({why}); the speech recognition runs on the CPU.")


def load(path, log=None):
    """A WhisperModel for the model files at `path` on the NVIDIA card, tried on a second of
    silence (that loads cuBLAS and runs the whole model once), or None if anything fails: the
    caller then loads it on the CPU. The reason is logged once."""
    ort = getattr(sys.modules.get("onnxruntime"), "__file__", None) or ""
    if ort.startswith(folder(PARAKEET_PACK) + os.sep):
        _fail(WHISPER_PACK, AGAIN, log)
        return None
    try:
        _activate(folder(WHISPER_PACK))
        import numpy as np
        from faster_whisper import WhisperModel
        model = WhisperModel(path, device="cuda", compute_type=COMPUTE_TYPE)
        segs, _info = model.transcribe(np.zeros(16000, dtype=np.float32), language="en", beam_size=1,
                                       temperature=0.0, word_timestamps=True)
        list(segs)
        return model
    except Exception as e:  # noqa: BLE001  any failure of the card: the CPU is used
        _fail(WHISPER_PACK, str(e), log)
        return None


def load_parakeet(path, log=None):
    """Parakeet's "fp16" files at `path` on the NVIDIA card (a parakeet.Listener), tried on a second
    of silence, or None if anything fails: the caller then uses the processor. Logged once."""
    pack = PARAKEET_PACK
    if must_start_again(pack):
        _fail(pack, AGAIN, log)
        return None
    d = folder(pack)
    sys.path.insert(0, d)
    try:
        _activate(os.path.join(d, "bin"))
        try:
            import onnxruntime
        except Exception:
            for name in [n for n in sys.modules if n.split(".")[0] == "onnxruntime"]:
                del sys.modules[name]  # so that the program's own one can be imported for the CPU
            raise
        if not os.path.abspath(onnxruntime.__file__).startswith(os.path.abspath(d)):
            raise GpuError("the program's own onnxruntime was loaded")
        onnxruntime.preload_dlls(directory=os.path.join(d, "bin"))
        import parakeet
        return parakeet.load_cuda(path)
    except Exception as e:  # noqa: BLE001  any failure of the card: the CPU is used
        _fail(pack, str(e), log)
        return None
    finally:
        if sys.path[0] == d:  # what was imported stays; nothing else is to come from there
            del sys.path[0]
