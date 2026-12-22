# Parakeet Speech Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the user choose NVIDIA's Parakeet instead of Whisper, on MLX (Mac), an NVIDIA card (Windows) or the processor.

**Architecture:** A new module `parakeet.py` gives models with the same `transcribe()` shape as faster-whisper, so `prelude.py`'s cut rules are unchanged. `gpu.py` learns a second pack (GPU onnxruntime and CUDA 13 libraries) that is put first on `sys.path`. Settings, the offer and remembered cuts learn the choice of engine.

**Tech Stack:** Python 3.12, onnx-asr 0.13.0, onnxruntime 1.32.0, parakeet-mlx 0.8.2, mlx 0.33.0, PySide6, unittest, PyInstaller.

**Spec:** `design/2026-12-22-parakeet-design.md`

## Global Constraints

- `speech_engine` is `"whisper"` (default, also for any unknown value) or `"parakeet"`; `speech_device` is `"auto"` (default), `"cpu"` or `"nvidia"`.
- Nothing changes for a person on Whisper: same models, downloads, cuts and remembered cuts.
- Never import `ctranslate2` or `faster_whisper` on the Parakeet path, nor `mlx` below macOS 15.
- Every download is pinned (revision or exact URL) and checked by SHA-256.
- The installer gains no NVIDIA library.
- Any failure of the card or MLX means the processor for the rest of that run, logged once.
- Text for the user is in plain words, as in the rest of the app; no new dependency beyond onnx-asr, parakeet-mlx and what they need.
- Tests: `python -m unittest discover -s tests -v`, all in `tests/test_core.py`; no network and no real model in the tests.

## Review Focus

1. Parakeet chosen but no internet and no files yet (a scheduled build): a clear error naming the download, not a stack trace (Task 2).
2. The engine is switched in Settings while the app is open: the next search uses the new engine, and the card is not loaded over the other engine's libraries (Tasks 3 and 4).
3. A piece with no words, or shorter than a tenth of a second (the last piece of a recording): no words, no crash (Task 1).
4. A half-finished or changed model file on disk: noticed by its size and downloaded again (Task 2).
5. A PC with an old NVIDIA driver: told to update the driver, not offered a 1.2 GB pack that can't work (Task 4).

---

### Task 1: Parakeet's results in Whisper's shape

**Files:**
- Create: `parakeet.py`
- Test: `tests/test_core.py` (class `Parakeet`)

**Interfaces:**
- Produces:
  - `Word(word: str, start: float, end: float, probability: float)` and `Segment(words: list[Word])` (namedtuples)
  - `words_from_tokens(tokens: list[tuple[str, float, float, float]]) -> list[Word]`; each token is (text, start, end, probability 0..1)
  - `class Listener(hear)` with `transcribe(audio, **options) -> tuple[Iterator[Segment], None]`; `hear(piece: np.ndarray) -> list[token]`, times from the start of the piece
  - constants `PIECE_SEC = 30.0`, `OVERLAP_SEC = 5.0`, `RATE = 16000`, `MIN_SEC = 0.1`

- [ ] **Step 1: Write the failing tests**

```python
class Parakeet(unittest.TestCase):
    def test_tokens_become_words(self):
        w = parakeet.words_from_tokens([(" Good", 1.0, 1.2, 0.9), (" mor", 1.3, 1.4, 0.8),
                                        ("ning", 1.4, 1.6, 0.6), (",", 1.6, 1.6, 0.99)])
        self.assertEqual([(x.word, x.start, x.end, x.probability) for x in w],
                         [("Good", 1.0, 1.2, 0.9), ("morning,", 1.3, 1.6, 0.6)])  # the least sure part counts
        self.assertEqual(parakeet.words_from_tokens([]), [])
        self.assertEqual(parakeet.words_from_tokens([("\u2581Go", 0, 1, 1.0)])[0].word, "Go")

    def test_long_audio_is_heard_piece_by_piece_and_no_word_twice(self):
        calls = []
        def hear(piece):  # one word a second, named by its second in the whole recording
            at = int(piece[0]); calls.append(at)
            return [(f" w{at + i}", float(i), i + 0.5, 1.0) for i in range(len(piece) // 16000)]
        audio = np.repeat(np.arange(70, dtype=np.float32), 16000)
        segs, info = parakeet.Listener(hear).transcribe(audio, language="en", beam_size=5)
        self.assertIsNone(info)
        self.assertEqual(calls, [])           # nothing is heard before it is asked for
        first = next(segs)
        self.assertEqual(calls, [0])          # an early stop hears no more
        words = first.words + [w for s in segs for w in s.words]
        self.assertEqual([w.word for w in words], [f"w{i}" for i in range(70)])
        self.assertEqual(words[40].start, 40.0)

    def test_short_or_wordless_audio(self):
        hear = mock.Mock(return_value=[])
        self.assertEqual(list(parakeet.Listener(hear).transcribe(np.zeros(100, np.float32))[0]), [])
        hear.assert_not_called()
        segs = list(parakeet.Listener(hear).transcribe(np.zeros(16000, np.float32))[0])
        self.assertEqual([w for s in segs for w in s.words], [])
```

- [ ] **Step 2: Run** `python -m unittest tests.test_core.Parakeet -v`. Expected: error, no module `parakeet`.
- [ ] **Step 3: Implement.** A token that starts with a space or `\u2581` starts a word (so does the first token). Between two pieces the border is the middle of the overlap: a word belongs to the earlier piece if its start is before `piece start + PIECE_SEC - OVERLAP_SEC / 2`, else to the later one. The module docstring says what Parakeet is, its license and the measurements in the spec. Import nothing heavy at the top.
- [ ] **Step 4: Run the same command.** Expected: 3 tests pass.
- [ ] **Step 5: Commit** `parakeet.py tests/test_core.py`: "Parakeet: words and pieces in Whisper's shape".

### Task 2: The model files, and the processor

**Files:**
- Modify: `parakeet.py`, `requirements.txt` (rework with the command in its header, with `onnx-asr` added to the list and the header's first lines)
- Test: `tests/test_core.py` (class `Parakeet`)

**Interfaces:**
- Consumes: `Listener`
- Produces:
  - `class ParakeetError(Exception)`
  - `FILES: dict[str, tuple[repo, revision, dict[name, (size, sha256 or None)]]]` with keys `"int8"`, `"fp16"`, `"mlx"`
  - `model_dir(folder: str, kind: str) -> str | None`: the snapshot folder if every file is there in full size
  - `download(folder: str, kind: str, log=None) -> str`
  - `size_mb(kinds: Iterable[str]) -> int`
  - `load_cpu(path: str, threads: int) -> Listener`

Values (`None`: a small file kept in git, compare the size only):

| Kind | Repo and revision | File | Bytes | SHA-256 |
|---|---|---|---|---|
| int8, fp16 | `istupakov/parakeet-tdt-0.6b-v2-onnx` `5493f90c6c3e427f793f61f4529a9d4038c54ca6` | `config.json` | 221 | `eaab520009b972fb278a2ecdadb80661031aac7d14cda8b23b6a89eefe1ddd1c` |
| int8, fp16 | | `nemo128.onnx` | 138778 | `52a876971ab68a567d3654ae5790234601146ca2808381204e00fdc5b99a3c07` |
| int8, fp16 | | `vocab.txt` | 9384 | `ec182b70dd42113aff6c5372c75cac58c952443eb22322f57bbd7f53977d497d` |
| int8 | | `encoder-model.int8.onnx` | 636386400 | `cae99be49f7c3534ca5325aa268a824cea7892041683d52e2827d6797b1da93f` |
| int8 | | `decoder_joint-model.int8.onnx` | 9716793 | `6f7419a468f5d001f29d80ff0fbaf11974232e92de5de69e98ac3b1598a527f4` |
| fp16 | | `encoder-model.fp16.onnx` | 1393389769 | `3068105720c871cf31cf00230311fb545e0382c40f9c626d5308213ca75dd4a0` |
| fp16 | | `decoder_joint-model.fp16.onnx` | 35792060 | `4ded50ac400a360b8a31eee9ea1598799a42ca94475aa997fb58ae41cc502276` |
| mlx | `mlx-community/parakeet-tdt-0.6b-v2` `8ae155301e23d820d82aa60d24817c900e69e487` | `config.json` | 36176 | None |
| mlx | | `model.safetensors` | 2471559904 | `b958c37a6baa6874a279108755c8f2818e27bf647d72d54800a234a421341dfe` |

- [ ] **Step 1: Write the failing tests**
  - `test_model_dir_needs_every_file_in_full`: with `FILES` patched to two tiny files, `model_dir` is None when the folder is empty, None when one file is a byte short, and the snapshot folder when both are whole.
  - `test_download_checks_the_files`: `huggingface_hub.snapshot_download` patched to write the files; with right content `download` returns the folder; with wrong content of the right size it raises `ParakeetError` with "checksum" in the text, and `model_dir` is None after it.
  - `test_download_without_internet_is_said_plainly`: `snapshot_download` raises `OSError("no route")`; `ParakeetError` contains "Could not download Parakeet" and "internet".
  - `test_download_is_pinned`: `snapshot_download` is called with exactly the repo, revision, `cache_dir=folder` and `allow_patterns` equal to the file names.
  - `test_size`: `size_mb(["int8"]) == 646`, `size_mb(["int8", "fp16"]) == 2075` (each shared file counted once).
- [ ] **Step 2: Run** the class. Expected: the new tests fail (missing names).
- [ ] **Step 3: Implement.** The Hugging Face cache layout keeps `prelude._copy_models_across` working. On a bad checksum delete that blob and its snapshot entry. `load_cpu` calls `onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v2", path, quantization="int8", sess_options=..., providers=["CPUExecutionProvider"]).with_timestamps()` with `intra_op_num_threads = threads`. Its results have `tokens`, `timestamps`, `end_timestamps`, `logprobs` (natural log): the probability is `exp(logprob)`.
- [ ] **Step 4: Run the whole suite.** Expected: all pass.
- [ ] **Step 5: Try the real model once** (not a unit test): in the scratch folder, load int8 and hear one LibriSpeech clip. Expected: its words, rising times. Note the result in the commit message.
- [ ] **Step 6: Commit**: "Parakeet: pinned model files, runs on the processor".

### Task 3: Choosing the engine

**Files:**
- Modify: `prelude.py` (`set_speech_device` to `_get_model`), `builder.py` (`find_service_start`, `find_service_end`, `cut_settings`, `build` before the song check), `add_songs.py` (before `identify.heard_words`), `config.json`
- Test: `tests/test_core.py`

**Interfaces:**
- Consumes: `parakeet.model_dir`, `download`, `load_cpu`, `ParakeetError`
- Produces:
  - `prelude.set_speech(cfg: dict) -> None`: reads both settings; replaces the calls of `set_speech_device` in `builder.py` (that function stays, for the device only)
  - `prelude.speech_engine() -> str`
  - `prelude.engine_kinds(cfg: dict) -> list[str]`: the Parakeet files this computer needs, `"int8"` always first (Tasks 4 and 5 add `"fp16"` and `"mlx"`)
  - `prelude.speech_ready(cfg: dict) -> bool` and `prelude.fetch_speech(cfg: dict, log=None) -> None`: are the chosen engine's files here, and get them (used by Settings and the selftest)

- [ ] **Step 1: Write the failing tests**
  - `test_parakeet_is_one_model_for_both_searches`: engine parakeet, `parakeet.load_cpu` patched; `_get_model("", "base.en")` and `_get_model("", "small.en")` are the same object, `load_cpu` called once, and `faster_whisper` set to `None` in `sys.modules` is never needed.
  - `test_switching_the_engine_takes_effect_at_the_next_search`: whisper, parakeet, whisper gives the right object each time.
  - `test_unknown_engine_is_whisper`: `{"speech_engine": "x"}`, `{}` and `{"speech_engine": None}` give `"whisper"`.
  - `test_cut_settings_with_whisper_are_unchanged`: `cut_settings(cfg, "Auto", True)` is byte-for-byte the same without `speech_engine` and with `"whisper"`, and differs with `"parakeet"`; `speech_device` never changes it.
  - `test_find_end_with_parakeet`: `find_end` with a `Listener` whose `hear` gives "go in peace" and "thanks be to God"; the cut is 0.5 s after "God".
- [ ] **Step 2: Run them.** Expected: fail.
- [ ] **Step 3: Implement.** Parakeet is kept in `_models` under the key `"parakeet"`. Log one line: `Model Parakeet: loaded from <path> (runs on the CPU, N threads)`. `count_words` and `identify.heard_words` need no change once the engine is set. The "takes about 30 s" lines in `builder.py` stay for Whisper and leave out the time for Parakeet.
- [ ] **Step 4: Run the whole suite.** Expected: all pass.
- [ ] **Step 5: Commit**: "Choose Whisper or Parakeet (speech_engine)".

### Task 4: The NVIDIA card (Windows)

**Files:**
- Modify: `gpu.py`, `parakeet.py`, `prelude.py`
- Test: `tests/test_core.py` (the class of the existing `gpu` tests, which must pass with at most mechanical changes)

**Interfaces:**
- Produces:
  - `gpu.Pack` (dataclass: `name`, `folder_name`, `wheels: list[Wheel]`, properties `download_mb`, `disk_mb`), `gpu.Wheel` (`url`, `size`, `sha256`, `files: dict[target, inner path]` or `package: str` to unpack a whole package)
  - `gpu.WHISPER_PACK`, `gpu.PARAKEET_PACK`, `gpu.pack_for(cfg) -> Pack`
  - `folder(pack=WHISPER_PACK)`, `installed(pack=...)`, `download(progress, stopped, pack=...)`, `remove(pack=...)`, `ready(cfg)`, `offer_due(cfg, cards=None)`: the existing names, with the pack of the chosen engine
  - `gpu.driver() -> tuple[int, int]`: (cards, CUDA version the driver supports, for example 13010); (0, 0) without `nvcuda.dll`
  - `gpu.load_parakeet(path: str, log=None) -> parakeet.Listener | None`

The six wheels (all under `https://files.pythonhosted.org/packages/`):

| Path and name | Bytes | SHA-256 | Taken from it |
|---|---|---|---|
| `ee/3b/6ce3c2548db5f8f3e639373640fa7f7fcdbcbce7b754971c0b293ab105b5/onnxruntime_gpu-1.32.0-cp312-cp312-win_amd64.whl` | 157765830 | `d8bc5d7668872889d605c1e7253581e021db7dea41a142ad2ab78d6d96f3f289` | the package `onnxruntime`, without `onnxruntime_providers_tensorrt.dll` |
| `37/8c/a1a67a5279c74ee8c81645b7525f20fe9a7470015d5af6c6a0146a9b6977/nvidia_cuda_runtime-13.5.76-py3-none-win_amd64.whl` | 2799982 | `424d690b162ede9cfca058fb9f48a195d34cd67a424040a75fceb467b5caf9c8` | `cudart64_13.dll` |
| `9c/ee/fe8d7ad2c5b1622f468679ac61f2d45e046c93e9c53db5a22e8049ce1a02/nvidia_cuda_nvrtc-13.5.79-py3-none-win_amd64.whl` | 50215425 | `2c0103d6359b7e4cc772545e61cc0e0c7eb2cc5c20065bd6439293f20eea969f` | `nvrtc64_130_0.dll`, `nvrtc-builtins64_135.dll` |
| `29/cc/bcf51cdb1086e551c63af58ec0cd2d2bdf97c1e7319f7f751ef7cd028375/nvidia_cufft-12.5.0.65-py3-none-win_amd64.whl` | 165610015 | `4c14de5c90208d5d50c1e2edaa2be6777d9bc7938974a55add94606c0ce20ef7` | `cufft64_12.dll` |
| `a9/c8/1cffcc871945b15f841dc38b0667cc9c47581e355765f6a334e5718bdf5f/nvidia_cublas-13.11.0.59-py3-none-win_amd64.whl` | 382714188 | `d588500dea1bbb55139862456cfb9d869c984ffd408a28f04351a47f19eec3b0` | `cublas64_13.dll`, `cublasLt64_13.dll` |
| `72/1f/be49a32a69014d8fb1d11542928deb9bb23c187c8164a3b4d091d33986a4/nvidia_cudnn_cu13-9.29.0.40-py3-none-win_amd64.whl` | 408467699 | `62d58751d449331dd064c94935a8c89b39c8812b27c10b793e1c457f7a87b0c5` | all DLLs in `nvidia/cudnn/bin` |

Each wheel's license text is kept as `<package> License.txt`. The CUDA DLLs lie together in `<pack>/bin`, the package in `<pack>/onnxruntime`. The pack's folder is `nvidia-parakeet`, next to `nvidia`.

- [ ] **Step 1: Write the failing tests** (small made-up wheels at `file:` addresses, as the existing tests do)
  - `test_parakeet_pack_downloads_every_wheel`: progress ends at the sum of all sizes; the files lie as above; the TensorRT DLL is not there; no `.part` folder is left.
  - `test_one_bad_wheel_leaves_nothing`: the last wheel's checksum is wrong: `GpuError`, and neither the folder nor `.part` exists.
  - `test_the_packs_do_not_touch_each_other`: `remove(PARAKEET_PACK)` leaves the Whisper pack installed.
  - `test_offer_names_the_chosen_engine`: `pack_for({"speech_engine": "parakeet"}) is PARAKEET_PACK`; `offer_due` is true for it although the Whisper pack is installed.
  - `test_old_driver_is_not_offered_the_parakeet_pack`: `driver` gives (1, 12080): `offer_due` is False, `ready` is False, and the log line contains "update the NVIDIA driver". With (1, 13000) both work.
  - `test_card_not_used_over_the_other_engine`: with `ctranslate2` or `onnxruntime` in `sys.modules`, `load_parakeet` returns None, imports nothing, and logs "start the app again".
  - `test_parakeet_card_fails_then_processor`: `load_parakeet` gives None: `_get_model` uses `load_cpu` with the int8 files, and a second call doesn't try the card.
  - `test_nvidia_setting_says_why`: `speech_device` "nvidia" without the pack logs one line with the reason and uses the processor; "auto" logs nothing about it.
- [ ] **Step 2: Run them.** Expected: fail.
- [ ] **Step 3: Implement.** `driver()` uses `ctypes.WinDLL("nvcuda.dll")`: `cuInit(0)`, `cuDeviceGetCount`, `cuDriverGetVersion`; the Parakeet pack needs 13000 or more. `load_parakeet`: check `sys.modules`; put `<pack>/bin` on PATH and `os.add_dll_directory`; put `<pack>` first on `sys.path`; import onnxruntime and check that its `__file__` is inside the pack; `onnx_asr.load_model(..., quantization="fp16", providers=["CUDAExecutionProvider"])`; raise if the encoder's session doesn't list CUDA first (onnxruntime falls back silently); hear one second of silence; any exception means None and one log line. If it fails after the pack's onnxruntime was imported, that same onnxruntime runs the int8 model on the processor. `engine_kinds` adds `"fp16"` when the pack is installed and the setting allows the card. `_device()` uses `gpu.driver()` for Parakeet.
- [ ] **Step 4: Run the whole suite.** Expected: all pass, the old pack tests too.
- [ ] **Step 5: Check the real wheels**: in the scratch folder run `gpu.download` for `PARAKEET_PACK` (1.17 GB). Expected: every checksum matches; every file in the table is there. Write the unpacked size into `disk_mb`'s comment.
- [ ] **Step 6: Commit**: "Parakeet on an NVIDIA card (Windows): its own pack".

### Task 5: MLX (Mac)

**Files:**
- Modify: `parakeet.py`, `prelude.py`, `requirements.txt` (with `parakeet-mlx; sys_platform == "darwin"`)
- Test: `tests/test_core.py` (class `Parakeet`)

**Interfaces:**
- Produces: `parakeet.mlx_supported() -> bool`; `parakeet.load_mlx(path: str, log=None) -> Listener | None`

- [ ] **Step 1: Write the failing tests**
  - `test_mlx_only_on_macos_15_with_apple_silicon`: `platform.system`, `machine`, `mac_ver` patched: (Darwin, arm64, 15.0) and (Darwin, arm64, 26.1) True; (Darwin, arm64, 14.7), (Darwin, x86_64, 15.0) and (Windows, AMD64, "") False.
  - `test_mlx_words`: a fake `parakeet_mlx` whose tokens have `text`, `start`, `duration`, `end`, `confidence`; the words, times and probabilities come through.
  - `test_mlx_failing_means_the_processor`: `from_pretrained` raises: `load_mlx` is None with one log line, and `_get_model` returns the processor's model.
  - `test_mlx_not_imported_on_14`: with `mlx_supported` False, `_get_model` never touches `parakeet_mlx` (set to `None` in `sys.modules`).
  - `test_kinds_on_a_new_mac`: `engine_kinds` is `["int8", "mlx"]`; with `speech_device` "cpu" it is `["int8"]`.
- [ ] **Step 2: Run them.** Expected: fail.
- [ ] **Step 3: Implement.** Return None if `mlx.core.metal.is_available()` is false (MLX can end the process instead of raising). Load with `parakeet_mlx.from_pretrained(path)`. Do not call its `transcribe` (it looks for ffmpeg on PATH): use `get_logmel(mx.array(piece).astype(mx.bfloat16), model.preprocessor_config)` from `parakeet_mlx.audio`, then `model.generate(mel)[0].tokens`. Hear a second of silence first.
- [ ] **Step 4: Run the whole suite.** Expected: all pass.
- [ ] **Step 5: Commit**: "Parakeet with MLX on the Mac".

### Task 6: Settings and the offer

**Files:**
- Modify: `setup_wizard.py` (`page_models`, `show_models`, `start_download`, `watch_download`, the save), `mainwindow.py` (`GpuBanner`, `check_gpu_offer`, `get_gpu_pack`, `gpu_told`, the uitest lines), `app.py` (`_selftest`)
- Test: `tests/test_core.py`, `--uitest`

**Interfaces:**
- Consumes: `prelude.speech_ready`, `prelude.fetch_speech`, `gpu.pack_for`, `gpu.driver`, `parakeet.size_mb`, `parakeet.mlx_supported`
- Produces: `setup_wizard.ENGINES`, `setup_wizard.DEVICES`, `setup_wizard.models_mb(cfg) -> int`

Exact copy:

```python
ENGINES = (("whisper", "Whisper (the usual)"), ("parakeet", "Parakeet, by NVIDIA (new: faster, less tried)"))
DEVICES = (("auto", "Automatic"), ("cpu", "The processor"), ("nvidia", "The NVIDIA graphics card"))
```

- [ ] **Step 1: Write the failing tests**: `models_mb` is 620 for Whisper; for Parakeet 646 on a plain PC, 2075 with the card's pack, 3118 with MLX. Saving the page writes `speech_engine` and `speech_device`; an existing `"cpu"` is shown as "The processor" and saved unchanged.
- [ ] **Step 2: Run them.** Expected: fail.
- [ ] **Step 3: Implement.** Two lists, "Speech recognition:" and "Run on:" (Windows only; it replaces the box "Use the NVIDIA graphics card"). Changing either updates the size, "already on this PC" and Download at once. Under them one line: for Parakeet, "Your saved cuts are kept. For other recordings the app listens again."; with an old driver, "Your NVIDIA driver is too old for Parakeet. Update the NVIDIA driver to use the card." The banner takes its name and sizes from `pack_for(cfg)`; after saving with Parakeet and a card, the offer is checked again without waiting for the next start. After the Parakeet pack is downloaded the banner says "Start the app again to use the card" if `ctranslate2` or `onnxruntime` is already loaded. `--selftest` checks the engine in config.json; `--selftest parakeet` checks Parakeet whatever the config says, and prints `selftest: Parakeet: runs on <device>`.
- [ ] **Step 4: Run** the suite, then `QT_QPA_PLATFORM=offscreen python app.py --uitest`. Expected: all pass; `uitest: OK`.
- [ ] **Step 5: Look at the page** (screenshot, light and dark) with each engine chosen. Expected: nothing cut off.
- [ ] **Step 6: Commit**: "Settings: Whisper or Parakeet, and where it runs".

### Task 7: The comparison tool

**Files:**
- Create: `tools/compare_engines.py`
- Test: `tests/test_core.py`

**Interfaces:**
- Consumes: `prelude.set_speech`, `builder.find_cuts`
- Produces: `python tools/compare_engines.py RECORDING... [--device auto|cpu|nvidia]`; `compare(paths, device, find=...) -> list[dict]` (file, engine, start, end, seconds, note)

- [ ] **Step 1: Write the failing test** `test_compare_engines`: with a fake `find`, two files give four rows; one file that raises gives a row with the error and the others still run.
- [ ] **Step 2: Run it.** Expected: fail.
- [ ] **Step 3: Implement.** Each engine runs in its own process (they can't share the card). Print a table: file, engine, start cut, end cut, time, and the difference between the engines in seconds. Copy `start_words.txt` and `end_words.txt` to `<recording> <engine> start words.txt` and so on in the current folder. It never writes `cuts.json`.
- [ ] **Step 4: Run the whole suite.** Expected: all pass.
- [ ] **Step 5: Commit**: "tools/compare_engines.py: both engines on the same recordings".

### Task 8: Packaging, CI and documents

**Files:**
- Modify: `ChurchRadio-Studio.spec`, `.github/workflows/release.yml`, `tools/smoke_test.sh`, `tools/third_party_licenses.py`, `README.md`, `SECURITY.md`, `CLAUDE.md`, `.github/RELEASE_NOTES.md`

- [ ] **Step 1: The spec file.** `collect_data_files("onnx_asr")` and its submodules; on the Mac `parakeet_mlx`, and `mlx` with its data and libraries (the `.metallib` file). Leave out `typer` and `parakeet_mlx.cli` if the build then still runs. Keep `LSMinimumSystemVersion` at 14.0.
- [ ] **Step 2: Build on Linux here**, then run `--selftest parakeet` and `--uitest` on the built program. Expected: `selftest: Parakeet: runs on the CPU`, `selftest: OK`, `uitest: OK`. Write down the size before and after.
- [ ] **Step 3: CI.** In all three jobs, after the smoke test, run the installed program with `--selftest parakeet` and require `selftest: OK`. The Mac job accepts MLX or the CPU and prints which. Fail the Windows job if the program folder holds `cublas*`, `cudnn_*` or `onnxruntime_providers_cuda.dll`.
- [ ] **Step 4: Licenses.** Name the Parakeet model: "Parakeet TDT 0.6B v2 by NVIDIA, CC-BY-4.0, converted to ONNX by istupakov and to MLX by mlx-community; downloaded only when chosen".
- [ ] **Step 5: Documents.** README: "How the cuts work" (the two engines, sizes, what is not yet known), the two settings, where the files are, credits. Mend the broken `C:\ProgramData\ChurchRadio Studio\nvidia` lines there and in `CLAUDE.md` (a line break replaced `\n`). Release notes and the workflow's default tag: 1.8.0. `CLAUDE.md`: a 1.8.0 entry with the clash of the two `cudnn64_9.dll`, the pinned versions that must move together, the measurements, and what is not yet tried on real hardware.
- [ ] **Step 6: Run the whole suite and `git diff --check`.** Expected: clean.
- [ ] **Step 7: Commit**: "1.8.0: Parakeet in the installers, CI and documents".

## After the plan: the maintainer's checks before release

1. Windows PC with the NVIDIA card, installed program: choose Parakeet, download the pack, build. Does the fp16 model fit in 4 GB?
2. `tools/compare_engines.py` on the five December Sundays. Watch the chatter on 11.01 and whether a choir before "Good morning" is still kept.
3. A Mac on macOS 15 or newer, and one on 14 if there is one.

If the cuts are worse on real services, Parakeet stays marked as new, or the release waits.
