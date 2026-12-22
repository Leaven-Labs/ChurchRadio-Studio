"""ChurchRadio Studio: starts the window (mainwindow.py), where a service recording is dropped to
make the broadcast MP3.

With --build it makes the broadcast with no window instead (cli.py), for Task Scheduler.
--selftest loads the speech models (--selftest parakeet: Parakeet) and --uitest makes every window
once (for the release build)."""
import multiprocessing
import sys

import audio
import builder
import cli
import paths
import prelude


def _selftest_parakeet(cfg):
    """Download Parakeet if it is not here, hear a second of silence with it, and say what it ran on."""
    import numpy as np
    print(f"selftest: model Parakeet: {'PRESENT' if prelude.speech_ready(cfg) else 'MISSING'} before load")
    try:
        prelude.fetch_speech(cfg)
        prelude.set_speech(cfg)
        model = prelude._get_model(cfg.get("models_folder", ""), log=lambda line: print(f"selftest: {line}"))
        list(model.transcribe(np.zeros(16000, dtype=np.float32))[0])
        on = {"cuda": "the NVIDIA card", "mlx": "MLX", "cpu": "the CPU"}[prelude._model_on["parakeet"]]
        print(f"selftest: Parakeet: runs on {on}")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"selftest: model Parakeet: FAILED to load ({e})")
        return False


def _selftest(argv):
    """--selftest: only load the speech models (base.en + small.en) and exit. No window. With Parakeet
    chosen in the settings, or as "--selftest parakeet", that is loaded instead.

    For each model it prints the on-disk state *before* loading (the smoke test asserts on this)
    and then whether it loaded:
      "model base.en: PRESENT before load"   -> "model base.en: loaded from <path>"
      "model base.en: MISSING before load"   -> "model base.en: downloaded to <path> (first run only)"
    """
    try:
        cfg = builder.load_config()
    except (OSError, ValueError):
        cfg = {}
    if "parakeet" in argv:
        cfg = {**cfg, "speech_engine": "parakeet"}
    models_folder = cfg.get("models_folder", "")

    root = prelude._models_dir(models_folder)
    print(f"selftest: {paths.APP_NAME} version {paths.version()}")
    print(f"selftest: program dir = {paths.program_dir()}")
    print(f"selftest: data dir = {builder.data_dir()}")
    try:
        print(f"selftest: ffmpeg = {audio.find_tool('ffmpeg')}")
        print(f"selftest: ffprobe = {audio.find_tool('ffprobe')}")
    except RuntimeError as e:
        print(f"selftest: ffmpeg NOT FOUND ({e})")
    print(f"selftest: models folder = {root}")
    ok = True
    names = (prelude.MODEL_NAME, prelude.END_MODEL_NAME)
    if prelude.engine_of(cfg) == "parakeet":
        ok, names = _selftest_parakeet(cfg), ()
    for name in names:
        # Check the on-disk state BEFORE loading: this is what the smoke test asserts on.
        before = prelude._model_ready(root, name)
        print(f"selftest: model {name}: {'PRESENT' if before else 'MISSING'} before load")
        try:
            prelude._get_model(models_folder, name)
            # Now it loaded. Report the true outcome (the before-check already proved
            # whether it had to download). For "loaded from" print the real model
            # directory (_model_path found it, e.g. the faster-whisper snapshot folder),
            # not a guessed <root>/<name> that may not exist.
            if before:
                real = prelude._model_path(root, name)
                print(f"selftest: model {name}: loaded from {real if real else root}")
            else:
                print(f"selftest: model {name}: downloaded to {root} (first run only)")
        except Exception as e:  # noqa: BLE001
            ok = False
            print(f"selftest: model {name}: FAILED to load ({e})")
    print("selftest: OK" if ok else "selftest: FAILED")
    sys.exit(0 if ok else 1)


def main():
    # Python starts helper processes by running this program again (on macOS, the "resource
    # tracker" when the speech models are downloaded). In the packaged app, freeze_support() makes
    # such a run do the helper's job and exit. Without it the helper opened a second app window,
    # took its arguments for a recording to build, and hung.
    multiprocessing.freeze_support()
    builder.ensure_user_files()
    if cli.build_args(sys.argv[1:]):  # --build: no window, for Task Scheduler
        sys.exit(cli.main(sys.argv[1:]))
    if "--selftest" in sys.argv:
        _selftest(sys.argv)
        return
    # The window parts (Qt) are loaded only now: --build and --selftest run without them, also on
    # a computer with no screen.
    import mainwindow
    if "--uitest" in sys.argv:
        try:
            mainwindow.uitest()
        except Exception as e:  # noqa: BLE001
            print(f"uitest: FAILED ({type(e).__name__}: {e})")
            sys.exit(1)
        return
    sys.exit(mainwindow.run(sys.argv))


if __name__ == "__main__":
    main()
