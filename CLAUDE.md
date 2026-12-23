# Notes for Claude

## Remind the maintainer: planned for 1.0.6

At the start of any session that works toward the 1.0.6 release, remind the maintainer about this
item. Remove it from this file once it is built.

- **Option C, recording copyright warning (from file tags).** When songs are added, identified or
  imported, read the copyright and year tags of the file (e.g. ID3 `TCOP` "℗ 2015 Some Label", `TDRC`;
  MP4 `cprt`; Vorbis `COPYRIGHT`). `identify.read_tags` already reads tags. Use them only to *warn*
  ("this recording looks copyrighted"), never to confirm public domain: a public-domain hymn in a
  modern recording or arrangement is still protected, and tags are often missing or wrong. Goes with
  the public-domain lookup (option D, an online lookup), which judges the song, not the recording.

## Release plan (decided November 2026)

- **1.1.0 (released): the windows are Qt (PySide6), on the same Python code.** `ui.py` holds the look
  (light and dark), `mainwindow.py` the main window; `--uitest` makes every window once, off screen,
  and the release workflow runs it on the installed program. Tkinter, tkinterdnd2 and sv-ttk are gone.
- **1.1.1 (released): stage 1 of the new look (below).**
- **1.2.0 (released): stages 2 and 3 of the new look (below).**
- **1.3.0: Cancel, the result card, close-ups of the cuts, the date format, no half-written MP3.**
  `.github/RELEASE_NOTES.md` and the workflow's default tag are set for it. To release: merge, then
  run the Release workflow (or push `v1.3.0`).
  - Cancel: `audio.Stopper` / `audio.stoppable` stop the work of the build's thread; every ffmpeg run
    goes through `audio.run_tool` so it can be ended, and the speech loops call `audio.check_stop`.
    `audio.Stopped` is a BaseException on purpose (see its docstring). New ffmpeg calls in the build
    must use `run_tool`, not `subprocess.run`.
  - Date format: `date_format` in config.json, `builder.DATE_FORMATS` / `format_date`. It is used for
    the MP3's file name and title only (not the log, the History page or the recording's file name).
  - Close-ups: `ui.CloseUp`, fed by `audio.loudness_picture` (the outline and 20 numbers a second).
- **The new look (a mockup the maintainer gave, November 2026) was built in three stages.** Stage 1
  (released in 1.1.1): one window with a menu at the left, the Songs table, "The hour" bar and the
  progress list (`builder.build(tell=...)` gives the numbers). Stages 2 and 3 (1.2.0): the card "Where the service is cut" (`audio.loudness_outline`, `ui.Waveform`) with cuts
  that are dragged or nudged; "Play from start cut" / "Play to end cut"; "Check the cuts before the
  MP3 is written" (`review_cuts` in config.json; `builder.find_cuts`, then
  `builder.build(cuts=...)`; `cli.py` still builds in one pass); and the time left while the MP3 is
  written (`audio.join_to_mp3(progress=...)`).
  - Playing uses no Qt sound module, to keep the download small: `player.py` has ffmpeg cut a WAV
    and plays it with winsound (Windows), afplay (Mac) or paplay / pw-play / aplay / ffplay (Linux).
    Not yet heard on a real Windows PC or Mac.
  - Not built: the notes in the mockup's cut labels ("choir kept", the words found), and marks for
    the long silences cut out of the middle.
- **1.4.0: zoom, typed cut times, the end timing in Settings, updates from inside the app.**
  `.github/RELEASE_NOTES.md` and the workflow's default tag are set for it. To release: merge, then
  run the Release workflow (or push `v1.4.0`).
  - Zoom: `ui.Waveform.view` (None = the whole recording), `zoom` / `zoom_to` / `show_part`; drawn from
    the 20-a-second numbers when closer than the outline. Typed times: `ui.parse_clock`,
    `Waveform.place`, `MainWindow.cut_typed`.
  - End timing: `end_after_seconds` and `end_answer_pad` are fields of the Settings page now
    (`end_alt_pad` follows `end_answer_pad` unless config.json gives it its own value).
  - Updates: `updates.py` (no Qt), `mainwindow.UpdateBanner`. The check at the start is ON unless
    `check_updates` is false (the maintainer asked for it, November 2026); it is skipped from source
    and in dev builds (`updates.is_release`). Only this repository's release files are taken, and
    only if they match `SHA256SUMS.txt`: keep the asset names in `updates.ASSETS` and the release
    workflow the same. Windows runs Setup with `/SILENT /RELAUNCH=1` (`installer.iss` starts the app
    again); Linux runs the download's `install.sh`; the Mac only opens the DMG.
  - Not yet tried on a real Windows PC, Mac or installed Linux: the install step (`updates.install`).
    The download, the checksum and the Linux unpack-and-install are covered by tests.
- **1.5.0: the play marker, Play / Pause and the space bar; the close-ups are removed.**
  `.github/RELEASE_NOTES.md` and the workflow's default tag are set for it. To release: merge, then
  run the Release workflow (or push `v1.5.0`).
  - The maintainer asked for the close-ups (`ui.CloseUp`, 1.3.0) to go: they cluttered the window
    and the zoom replaces them. Do not bring them back unasked.
  - `ui.Waveform.playhead` / `sought`: a click or drag beside the cuts puts the play marker (a drag
    no longer moves the zoomed picture). `MainWindow.play_line` plays from it in pieces of
    `LINE_SECONDS` (60 s), one after the other, with the same `player.py` (no Qt sound module);
    `follow_line` moves the marker by the clock. Pause is stop-and-remember. `start_playing` /
    `stop_playing` / `play_count` make sure only the newest piece asked for plays.
  - Known limits: no sound while the marker is dragged (it plays from where it is let go), and a
    short gap about once a minute where the next piece starts. Not yet heard on real hardware.
- **1.5.1: the new icon and the www.leavenlabs.org address, nothing else.** `.github/RELEASE_NOTES.md`
  and the workflow's default tag are set for it. To release: merge, then run the Release workflow (or
  push `v1.5.1`). No Python code is changed. Not yet seen on a real Windows PC or Mac: the icon.
- **1.6.0: ffmpeg from source, even loudness, the cue sheet, remembered cuts and keys (asked for by the
  maintainer, November 2026; all four parts merged).** `.github/RELEASE_NOTES.md` and the workflow's
  default tag are set for it. To release: merge, then run the Release workflow (or push `v1.6.0`).
  1. **ffmpeg built from source for Windows and Linux, as on the Mac.** `tools/build_ffmpeg.sh` builds
     the same pinned ffmpeg and LAME as the Mac job (versions and SHA-256 in the script; the test
     `FfmpegBuild` keeps them equal). Every decoder, demuxer and filter is kept (any recording opens);
     of the encoders and muxers only MP3, WAV, raw s16le and null (the Mac job still has all of them).
     ffmpeg.org is refused from the cloud sessions' network: the script falls back to Ubuntu's copy of
     the same tarball (same SHA-256). Wine does not run in the cloud sessions, so the .exe is only
     tried on the Windows runner (its checks, then the installed app's test broadcast). Linux is built on the Linux job's Ubuntu;
     Windows is cross-built with mingw-w64 in its own Linux job and handed to the Windows job.
     Both are cached by the script's hash. Replaces BtbN's `latest`, which was neither pinned nor
     checked. Built and tested in a cloud session (November 2026): Linux and Windows both build
     (about 4 minutes), the unit tests pass with the Linux build, MKV/MP4 (H.264, AAC, Opus) and
     WMA/FLAC/Ogg/M4A/WAV/MP3 read; the .exe needs only Windows' own DLLs. Size on Windows: BtbN's
     ffmpeg.exe + ffprobe.exe were 268 MB (81 MB packed with xz -9), the new ones 41 MB (7.5 MB), so
     on the first CI run (PR 22) the installer was 92 MB, down from 164 MB, and the Linux download
     about 208 MB, down from 308 MB (Mac 119 MB). BtbN's `latest` was ffmpeg 8.x; the pin is
     7.1.1, as on the Mac (the tests pass on it). Moving all three to 8.x is a later, separate step. Then look at why the
     Linux download is still about 208 MB (Windows 92, Mac 119).
  2. **Even loudness for the whole MP3** (built November 2026). `loudness_lufs` in config.json (-16 unless
     changed; null = off, as before), a list in plain words on the Broadcast part of Settings
     (`setup_wizard.LOUDNESS_LEVELS`: -14, -16, -18, -23 EBU R128, -24 ATSC A/85; a level typed in
     config.json is listed too). Not `loudnorm` (its dynamic mode pumps): each part is measured with
     `ebur128` (`audio.loudness`) and brought to `audio.LOUDNESS_REFERENCE` (-20) by a plain gain, never
     more than +12 / -24 dB (`level_gain`), so the compressor works on all parts alike; then the whole
     is measured once (`audio.measure_joined`, no MP3 written) and `final_db` brings it to the target
     before the limiter (`audio._graph`). The limiter stays when the compressor is off. Songs and the
     intro are measured once and kept in `loudness.json` (key: path, size, time, trim); the service is
     measured every time. The extra pass takes the first 30 % of the MP3 step's progress bar.
  3. **A cue sheet next to the MP3** (built November 2026): `<MP3 name> cue sheet.csv` (utf-8-sig, for
     Excel), one line for the intro, the service and each song: starts at, ends at, length (h:mm:ss in
     the MP3), part, title, file, May broadcast (`catalog.broadcast_label`, shared with the Songs page;
     "Not looked up" if empty), permission, note. `builder.cue_rows` / `write_cue_sheet`; written after
     the MP3, a failure to write it only warns. `cue_sheet` in config.json (on unless turned off; a box
     under "Save the MP3 in" in Settings). The result card has a "Cue sheet" button when the file is
     there. Not done: a CCLI song-number column (the song list has none yet).
  4. **Cuts remembered per recording, and keys for the cuts** (built November 2026).
     - `cuts.json` in the user's folder, key `builder.recording_key` (name, size, time saved; moving the
       file keeps it). `builder.remember_cuts(path, start, end, by)`: `by` "app" from `find_cuts` (with
       `cut_settings`: the Start mode, the end cut and every `start_*` / `end_*` setting), "hand" from
       `MainWindow.cut_moved`. `remembered_cuts`: hand cuts always, app cuts only with the same
       `cut_settings`. Kept `CUTS_KEEP_DAYS` (120). `build(listen_again=...)`, `cli --listen-again`;
       `build` tells "remembered". The window: a note "Cuts from last time (...)" and **Listen
       again** (`MainWindow.memory`, `listen_again`); with "Check the cuts" the window looks the cuts
       up itself (`work`).
     - Keys: `ui.Waveform.chosen` (a click on a cut, or Tab / Shift+Tab; a gold ring while the
       picture has focus), ← / → move it 1 s (Shift: `NUDGE_FAR` 5 s). S / E (`MainWindow.here_keys`,
       QShortcuts like the space bar; a QLineEdit takes the letters first) and the buttons **Start
       cut here** / **End cut here** (`here_btns`) put a cut at the play marker (`cut_here`).
- **1.6.1: the faster end search (below), nothing else for the user** (and the churchyear package,
  dependency updates). `.github/RELEASE_NOTES.md` and the workflow's default tag are set for it. To
  release: merge, then run the Release workflow (or push `v1.6.1`). The usability and feature lists
  further down are held for a later release (the maintainer, December 2026).
- **1.6.2: the faster start search and `start_words.txt` (below), nothing else.**
  `.github/RELEASE_NOTES.md` and the workflow's default tag are set for it. To release: merge, then run
  the Release workflow (or push `v1.6.2`).
- **1.7.0: the end phrase "in peace", one speech thread per physical core, the NVIDIA pack.**
  `.github/RELEASE_NOTES.md` and the workflow's default tag are set for it. To release: merge, then run
  the Release workflow (or push `v1.7.0`).
  - The NVIDIA pack (`gpu.py`, Windows only): cuBLAS 12 from NVIDIA's PyPI wheel (pinned URL, wheel and
    DLL SHA-256), into `C:\ProgramData\ChurchRadio Studio\nvidia` (`CHURCHRADIO_GPU_DIR` for tests).
    `mainwindow.GpuBanner` offers it at the start when `gpu.offer_due` (a card, no pack, `gpu_offer` not
    this version or "never"); asked in the app, not the installer, because updates run Setup silently.
    `prelude._get_model` loads on the card when `prelude._device()` says so (`speech_device` "auto",
    the pack, a card; `builder` calls `set_speech_device` before each search); `gpu.load` tries a second
    of silence first, and any failure means the CPU for the rest of that run (`gpu._failed`). Tried on
    the maintainer's PC from source (download from PyPI, both searches on the card, a broken pack falls
    back); not yet in the installed program.
  - An existing config.json keeps its `end_phrase` (the notes
  tell the user to change it); `prelude.speech_threads` = physical cores (`physical_cores`, no extra
  package), at most `os.cpu_count() - 1`. The log notes name the phrases from the settings.
- **1.8.0: Parakeet as a second speech engine (asked for by the maintainer, December 2026).**
  `.github/RELEASE_NOTES.md` and the workflow's default tag are set for it. To release: first the checks
  at the end of `design/2026-12-22-parakeet-plan.md`, then merge and run the Release workflow (or push
  `v1.8.0`). The design is `design/2026-12-22-parakeet-design.md`.
  - **1.8.0 is released without the Mac version** (the maintainer, December 2026): GitHub had no Mac free.
    Run the Release workflow with "mac" turned off, not by pushing a tag. **In the next release**, put the
    Mac back: the Mac lines in `.github/RELEASE_NOTES.md` (Parakeet on MLX is new on the Mac then), the Mac
    link and the text beside it in `docs/index.html` (`releases/latest/download/`), and the README's
    download table. The Mac build passed on GitHub's macOS 15 and 26; `tools/test_on_mac.sh` tests it on
    your own Mac.
  - `speech_engine` "whisper" (the default; nothing changes for it) or "parakeet"; `speech_device`
    "auto", "cpu" or "nvidia". `parakeet.py` gives a `Listener` with faster-whisper's `transcribe`, so
    the cut rules in `prelude.py` are shared. Processor: onnx-asr, int8. Card: the pack `nvidia-parakeet`
    (`gpu.PARAKEET_PACK`) and the fp16 model. Mac: MLX on macOS 15 or newer, else the processor.
  - The two NVIDIA packs cannot be used in one run: ctranslate2 brings its own `cudnn64_9.dll`
    (CUDA 12), the Parakeet pack has the CUDA 13 one under the same name. So `gpu.must_start_again`: the
    card is refused, with a line in the log, once the other was loaded.
  - The pack's onnxruntime comes first on `sys.path`, before onnxruntime is first imported. **These
    versions move together:** `onnxruntime` in requirements.txt and `onnxruntime-gpu` in
    `gpu.PARAKEET_PACK`, with the CUDA and cuDNN wheels it needs. Dependabot changes only the first.
  - MLX: the audio must be float32 (bfloat16 fails); all work in one thread; and that thread's streams
    are cleared at exit (`parakeet._OneThread`, `_put_away`), or the program ends with an abort and a
    finished `--build` looks failed.
  - Now and then the model gives **no words at all** for 30 s of clear speech (2 of 101 windows of read
    speech; int8 and fp16 alike), and hears them if the piece begins 0.3 s later. So `Listener._words`
    hears a piece with sound but no words once more. Do not take that out.
  - The installed Windows program has no stdout or stderr: a progress bar (tqdm) fails there. CI runs
    `--selftest parakeet` once without a console for this.
  - The processor's files are always fetched too (the fallback of a build without internet). Downloads
    hold a lock per kind of file, not `_model_lock`, so Whisper goes on and Cancel works.
  - PyInstaller: onnx-asr needs its metadata, MLX the hidden import `mlx.__array_api_info`.
  - Measured on 8.6 min of LibriSpeech over organ-like sound, 3 threads, not a real service: Parakeet
    20 s, 96 % of normal and 95 % of quiet words, none made up; Whisper `small.en` 98 s, 94 %, 70 %, 5
    made up. Its sureness is nearly always about 100 %, so the 75 % rule against chatter may do little.
  - **Not yet tried on real hardware:** any NVIDIA card (does fp16 fit in the 4 GB of a GTX 1650
    Super?), any Mac, and real services. `tools/compare_engines.py` shows both engines' cuts on the same
    recordings; run it on the five Sundays below.
- **Measured on real services (December 2026, the maintainer's PC: i7-10700, 8 cores / 16 threads,
  GTX 1650 Super; OBS running; five Sundays; the harness and results were in C:\ChurchRadio-Test).**
  - End phrase: "Go now in peace" missed "Now go in peace" and "So go in peace"; "Go in peace" missed
    "Though now in peace" (how "Now go in peace" was heard once). A miss hears all 24 pieces (160-210 s)
    and twice cut nothing. "in peace" (and "Go in peace" or "Go now in peace" together) found all five
    after 1-3 pieces, 2-29 s. The blessing's "give you peace in the name" does not match.
  - Threads: 8 were 7-21 % faster than 15 on every recording (the same pieces heard).
  - The start search (`base.en`, faster-whisper's default temperature fallback) is not repeatable:
    the same recording took 37 s or 110 s and the cut moved up to 2 s, as random re-decoding over the
    prelude made "Good morning" more or less sure (75 % stops early). **Temperature 0 was tried and is
    not safe there:** 2.4x faster and repeatable, but 3 of 10 runs went wrong: an off-microphone "Good
    morning" 6 s early, a "Go on. Go on." loop that hid the greeting (nothing cut), and loops over the
    organ ("oh, oh, oh") that `choose_start` took for a choir (1.5 min of prelude kept). The fallback
    is what breaks those loops. Keep it until a better start rule is tried.
  - A clue for that rule: on all five Sundays the pastor's microphone opens at about -20 dB right after
    a dip (four had digital silence, -180 dB, for 0.5-4 s); the organ and room chatter sit at -25 to
    -35 dB. "No sure hit: use the surest" picked chatter on 11.01 (5:09 and 5:17, the pastor at 5:22.5).
  - GPU (CUDA, `int8_float16`): the end search 2-5x faster than 8 threads (all 24 pieces: 36 s
    against 168 s), five services in 228 s against 607 s. Only `cublas64_12.dll` and
    `cublasLt64_12.dll` are needed (`nvidia-cublas-cu12==12.8.4.1` with ctranslate2 4.9.1; 541 MB
    download, 750 MB unpacked); the `cudnn64_9.dll` in the ctranslate2 wheel is enough, cuDNN's own
    package (661 MB) was never loaded. ctranslate2 loads cuBLAS with a plain LoadLibrary: its folder
    must be on PATH, `os.add_dll_directory` alone fails. The GPU heard some words differently (11.22: the
    real "and we will" where the CPU heard "Thank you, Mr. President"; end cut 1.3 s later).
- **Speed of the end search (December 2026).** The end is heard from the end backwards and stops once
  "Go now in peace" and all after it are heard (`prelude._hear_in_pieces(enough=...)`, PR 28); the log
  times both searches. Each piece is decoded at temperature 0 only (no re-try at higher temperatures).
  Measured on a made-up 10 min test (LibriSpeech read speech over organ-like sound, every 4th clip
  -21 dB, `small.en` int8, 3 threads): as before 109 s, 92 % of quiet words; temperature 0 only 85 s,
  the same words; `BatchedInferencePipeline` (pieces laid end to end, `clip_timestamps`) 42 s but 72 %
  of quiet words, 50 s and 87 % with `without_timestamps=False`. The maintainer chose temperature 0
  only: the quiet answer decides the cut. Do not batch unasked. Not yet tried on a real recording.
  A GPU (CUDA) would need about 1 GB of NVIDIA libraries; faster-whisper has none for the Mac.
- **Speed of the start search (December 2026).** On the maintainer's first 1.6.1 build the end search
  took under 5 s and the start search over 2.5 min. `prelude.analyse` now stops listening as soon as a
  "Good morning" that `choose_hit` may use is sure enough (`_decided`, checked after each segment,
  before the next part is decoded): `choose_hit` takes the first such hit, so the 5 min heard after it
  (`start_skip_minutes`) changed only the log. The words heard go to `start_words.txt` (as
  `end_words.txt`) and the log says how far it listened. Temperature 0 made no difference to the start
  on the made-up test (22 s for 20 min of organ-like sound and speech), so it is not used there; the
  real prelude is slower to hear, and `start_words.txt` should show why.
- **2.0.0: a port to Rust with Tauri (a web interface) is held for then.** Do not start it unasked.
  The cut rules in `prelude.py` are tuned to faster-whisper's word times and sureness; another
  Whisper engine (whisper.cpp) will need them tuned again against real recordings.
- **The website (`docs/`) and the icon (November 2026).** The site has the look of www.leavenlabs.org
  (Fraunces and Instrument Sans, kept in `docs/fonts` so nothing is loaded from another server; gradient
  panels; ruled lists) in the app's own colours. The icon is a radio set with a cross for its dial;
  `assets/icon.ico` holds a thicker drawing for 40 pixels and smaller. Leaven Labs' address is
  `https://www.leavenlabs.org` (with the `www`).
- **Motion on the three websites (November 2026).** The maintainer chose these from a mockup: the glow
  behind the big screenshot (`.halo`), the band of light on the gradient word (`.gradtext`) and the step
  numbers, the hour that fills once in the hero (this site), the download panel's glows that drift, the
  button's glow that breathes, and the reading line at the top (`.progress`). One script at the end of the
  page gives each `data-scroll` piece `--p` (how far it has gone through the window); with "reduce motion"
  all stays still. Turned down as too much, do not add unasked: gradient rules drawn over lists, and a
  glowing comet round a card's edge.
- **1.5.2: the app in the website's look (below), nothing else.** `.github/RELEASE_NOTES.md` and the
  workflow's default tag are set for it. To release: merge, then run the Release workflow (or push
  `v1.5.2`).
- **1.5.3: the silence settings on the Settings page, nothing else.** `.github/RELEASE_NOTES.md` and the
  workflow's default tag are set for it. `max_silence_seconds` and `silence_level_db` are in the
  "Service words" card (the level is a list in plain words, `setup_wizard.SILENCE_LEVELS`; a level typed
  in config.json is listed too), `trim_song_silence` is a box in the "Songs" card. `song_silence_db` was
  left in config.json on purpose: a song's silence is measured once and kept in songs.csv, so changing
  the level would do nothing for songs already measured.
- **The app in the website's look (November 2026, asked for by the maintainer; released in 1.5.2).**
  All of it is in `ui.py`: the gradient of navy, blue and green with gold (`g1` to `g3`, `spark`), the
  headings in Fraunces (`fraunces.py` carries the font as text, 22 KB, so no file is shipped and the spec
  is unchanged; its license goes into the license file through `tools/third_party_licenses.py`), a glow
  under the main buttons (`ui.primary(button)`, use it for new main buttons) and under the result card
  (`ui.Underglow`), and small animations: a page fades in (`ui.Curtain`), a gold light crosses its title
  (`ui.Title`), the menu's marker slides, The hour fills once behind a gold needle (`ui.HourBar`), and a
  light runs along the top line during a build (`ui.Beam`). The clocks run only while the window is
  shown (`ui.Moving`). `motion` in config.json (a box on the Settings page) turns the animations off.
  The same look is in Stream Scheduler (0.0.7) in its own colours. Not yet seen on a real Windows PC or
  Mac.
- Download size matters to the maintainer. The ffmpeg for Windows and Linux is being made smaller in
  1.6.0 (above).

## Suggested work, not yet scheduled (from the November 2026 code review)

The maintainer asked to hold these for later. Do not start on them unasked; offer the list when
the maintainer asks what to build next. Remove an item once it is built.

### Fixes

- **Public-domain status does not affect what is broadcast.** `catalog.songs_for` ignores
  `catalog.cleared()`. Add a setting "only use songs that are allowed to broadcast", or say in the
  README that the status is only a guide.
- `builder.recent_songs` counts history entries, not weeks: filter by date. Write `history.json`
  atomically, as `save_config` does.
- `audio.trim_service` does not check that the silence-detect pass worked.
- `SECURITY.md` asks for "your Windows version" only.
- The Mac update only opens the DMG. Replacing the app in place (mount, copy over, start again) needs
  a Mac to try it on. Code signing would also let the update be checked by signature, not only by
  the checksum from the same release.
- The fallback end phrases in `prelude.py` ("Serve the Lord", "Go in peace", `END_PHRASE_FALLBACK`)
  cannot be changed in Settings.
- No tests for `setup_wizard`, `add_songs`, `datepicker`; no
  CONTRIBUTING file or issue templates; code signing for Windows and Mac.

### Usability (offered in November 2026, after the new look; not yet asked for)

- Remember the window's size and position.
- Read the service fewer times in one build (the silence cut inside the MP3 step, no temporary WAV).
- Measure new songs in parallel in `catalog.update`.
- The progress bar fills by step; the remaining pop-ups become in-page banners.

### Features

1. Recording copyright warning from file tags (option C above).
2. A notice (email or desktop) when a scheduled run fails or is too long.
3. Outro and station-ID slots (a closing announcement; a short ID between service and songs).
4. Auto-fit when too long: offer a fade-out at the target length.
5. Other languages and liturgies: multilingual speech models, holidays outside the US.
6. Podcast output: chapter marks, cover art, optionally an RSS feed entry.
