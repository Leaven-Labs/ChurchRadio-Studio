ChurchRadio Studio turns your Sunday service recording into a finished radio broadcast: your intro, the service with the organ prelude and the end trimmed, and songs from your own collection that fit the church year and fill the rest of the hour. Everything runs on your own computer: Windows, Mac and Linux.

## Install

The first start downloads the speech-recognition models once (about 620 MB); after that the app works offline. ffmpeg is included.

- **Windows 10 or 11 (64-bit):** download **ChurchRadio-Studio-Setup.exe** below and run it. Windows may say "Windows protected your PC" because the installer is not code-signed yet: click **More info → Run anyway**.
- **Mac:** there is no Mac version of 1.8.0. Keep 1.7.0, or [download 1.7.0](https://github.com/Leaven-Labs/ChurchRadio-Studio/releases/download/v1.7.0/ChurchRadio-Studio-macOS.dmg) (Apple silicon, macOS 14 or newer). The next release is planned with a Mac version again.
- **Linux, 64-bit (Ubuntu 22.04 or newer, or similar):** download **ChurchRadio-Studio-Linux-x86_64.tar.gz**, unpack it and run `ChurchRadio-Studio/install.sh`. It installs for you only, no `sudo` needed, and adds the app to your applications menu.

Already installed? Install the new version over the old one: it keeps your settings, songs, history and the speech models.

## What's new in 1.8.0

- **On a Mac: this version is for Windows and Linux only.** Keep the version you have; it goes on working.
- **A second speech recognition to choose: Parakeet, by NVIDIA.** Under **Settings → Speech models** you can now choose Whisper (as before) or Parakeet. In one test on a processor, with read speech over an organ-like sound, Parakeet took a fifth of the time and heard more of the quiet words. That was not a real service, so check its cuts the first few times. Whisper stays the usual one: if you change nothing, nothing changes.
- **Parakeet runs on what your computer has:** the processor (646 MB to download once), or an NVIDIA card on Windows (3.2 GB, with a current NVIDIA driver). If the card can't be used, the app listens on the processor.
- **Run on (Windows):** choose the NVIDIA card or the processor, for either speech recognition.

See the [README](https://github.com/Leaven-Labs/ChurchRadio-Studio#readme) for how to use it. `SHA256SUMS.txt` holds the checksums of the downloads.
