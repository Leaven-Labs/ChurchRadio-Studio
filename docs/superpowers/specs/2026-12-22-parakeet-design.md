# Parakeet as a second speech engine: design

Approved by the maintainer on 2026-12-22 (in chat), with the NVIDIA card in the first version.

## Why

Finding the start and end of the service is the slow part of a build, and the congregation's quiet
answer, which decides the end cut, is the part Whisper hears worst. That is our reading of the request;
the maintainer asked for "an option to use NVIDIA's Parakeet model", with MLX on the Mac and an NVIDIA
card or the processor on Windows.

One throwaway test (2026-12-22, a cloud machine, 3 threads, 8.6 min of LibriSpeech over an organ-like
sound, every fourth clip 21 dB quieter, 30 s pieces that overlap 5 s):

| | Parakeet v2 int8 | Whisper `small.en` int8 |
|---|---|---|
| Time | 19.6 s | 98.3 s |
| Normal / quiet words heard | 95.9 % / 95.4 % | 94.0 % / 70.4 % |
| Words made up over 2 min of organ sound | 0 | 5 |
| Word start against Whisper's | +0.08 s median, -0.08 to +0.38 (5th to 95th percentile) | |
| Word end against Whisper's | +0.10 s median, -0.06 to +0.86 | |

Not tried: a real service, an NVIDIA card, MLX.

## Goals

- Settings → Speech models: "Speech recognition" (Whisper, the default, or Parakeet) and, on Windows,
  "Run on" (Automatic, Processor, NVIDIA card).
- Parakeet runs on: Windows, the NVIDIA card or the processor; Mac, MLX on macOS 15 or newer, else the
  processor; Linux, the processor.
- Parakeet is used wherever Whisper is: the start, the end, songs without words, naming songs.
- Its files are downloaded only when it is chosen. If the card or MLX fails, the processor is used.
- A tool that runs both engines over real recordings and prints the cuts side by side.

## Non-goals

- Making Parakeet the default, or removing Whisper.
- Other languages (Parakeet v3). NVIDIA cards on Linux. Intel Macs.
- New cut rules. If the comparison shows they are needed, that is separate work.

## What would make this a failure

- Anything changes for a person who stays on Whisper: their cuts, remembered cuts or downloads.
- A scheduled build fails because a card, MLX or the internet is missing.
- The installer grows by the NVIDIA libraries.

## Constraints

- Download size matters. Only `onnx-asr` (0.3 MB) is added on Windows and Linux; the Mac also gets MLX
  (about 48 MB). onnxruntime 1.32.0 is already in the app.
- MLX 0.33.0 has wheels for macOS 15 and newer; the app supports 14. MLX must not be imported on 14.
- Everything downloaded is pinned to a version or revision and checked by SHA-256.
- The model is CC-BY-4.0: NVIDIA is credited in the README and the license file.

| Download | Size | When |
|---|---|---|
| Parakeet for the processor (int8 ONNX) | 646 MB | always with Parakeet (it is the fallback) |
| Parakeet for the card (fp16 ONNX) | 1,429 MB | when it runs on an NVIDIA card |
| Parakeet for MLX | 2,472 MB | on macOS 15 or newer |
| NVIDIA libraries (six wheels) | 1,168 MB | when it runs on an NVIDIA card |

## Approaches

1. **onnx-asr on Windows and Linux, parakeet-mlx on the Mac (chosen).** Both give word times and how
   sure they are. onnx-asr is pure Python on the onnxruntime the app already has.
2. sherpa-onnx everywhere: one library, but a second native engine, and no MLX.
3. NVIDIA's NeMo: the original, but it needs PyTorch, several GB. Ruled out by size.

For the card:

1. **A pack in its own folder with the GPU build of onnxruntime (chosen).** The folder goes first on
   `sys.path` before onnxruntime is first imported, so it takes the place of the bundled one. Tried on
   Linux with a small PyInstaller program: the module in the folder won.
2. DirectML (25 MB, any card): its newest build is onnxruntime 1.24.4, and it isn't the NVIDIA option
   that was asked for. Worth remembering if the pack proves too large.
3. Shipping the GPU build in the installer: 158 MB more for everyone. Ruled out by size.

## How it behaves

- **The seam.** `prelude._get_model` returns something with `transcribe(audio, **options)` that gives
  segments with words (word, start, end, probability). Parakeet gets a class with the same shape, so
  the search and cut rules stay as they are.
- **Long audio** is heard in 30 s pieces that overlap 5 s, one at a time, so the start search still
  stops early and Cancel still works.
- **How sure a word is:** the lowest probability of its parts. Parakeet is nearly always sure (median
  1.0 in the test), so `start_min_sure` (75 %) may no longer tell chatter from the pastor. Left as it
  is until the comparison on real services.
- **Remembered cuts** depend on the engine: after a switch the app listens again. Cuts remembered with
  Whisper before this version stay valid; cuts made by hand always do.
- **Run on.** `speech_device`: `auto` (the card if its pack is there), `cpu`, or `nvidia` (as auto, but
  the log says why if the card is not used). It applies to both engines. `auto` and `cpu` keep their
  meaning.
- **The two engines must not share the card in one run of the app.** Importing ctranslate2 on Windows
  loads its own `cudnn64_9.dll` (CUDA 12); Parakeet's pack has one of the same name for CUDA 13. And
  onnxruntime can't be swapped once imported. So Parakeet uses the card only if neither ctranslate2 nor
  onnxruntime was loaded before; otherwise the processor, and the log says to start the app again.
- **The card is looked for without ctranslate2**, through the driver's `nvcuda.dll`. The pack needs
  CUDA 13: a driver older than that is told to the person, and the processor is used.
- **The offer** of the pack names the pack of the chosen engine, with its size.

## Left to the builder

Layout inside the Speech models card, wording of log lines not given in the plan, test helpers.

## Must be checked on real hardware (cannot be done in a cloud session)

- Windows with an NVIDIA card (the GTX 1650 Super has 4 GB: does the fp16 model fit?), installed program.
- A Mac on macOS 15 or newer (MLX), and on 14 (the processor).
- The five Sundays of December 2026, with `tools/compare_engines.py`.
