ChurchRadio Studio turns your Sunday service recording into a finished radio broadcast: your intro, the service with the organ prelude and the end trimmed, and songs from your own collection that fit the church year and fill the rest of the hour. Everything runs on your own computer: Windows, Mac and Linux.

## Install

The first start downloads the speech-recognition models once (about 620 MB); after that the app works offline. ffmpeg is included.

- **Windows 10 or 11 (64-bit):** download **ChurchRadio-Studio-Setup.exe** below and run it. Windows may say "Windows protected your PC" because the installer is not code-signed yet: click **More info → Run anyway**.
- **Mac with Apple silicon (M1 or newer), macOS 14 (Sonoma) or newer:** download **ChurchRadio-Studio-macOS.dmg**, open it and drag ChurchRadio Studio onto Applications. The app is not signed with an Apple developer ID yet, so the first time macOS says it can't check it: click **Done**, then **System Settings → Privacy & Security → Open Anyway**.
- **Linux, 64-bit (Ubuntu 22.04 or newer, or similar):** download **ChurchRadio-Studio-Linux-x86_64.tar.gz**, unpack it and run `ChurchRadio-Studio/install.sh`. It installs for you only, no `sudo` needed, and adds the app to your applications menu.

Already installed? Install the new version over the old one: it keeps your settings, songs, history and the speech models.

## What's new in 1.6.2

- **Finding the start of the service is faster.** After the opening words ("Good morning"), the app used to listen five more minutes in case a clearer "Good morning" followed (chatter during the prelude is sometimes heard as one). Now it stops as soon as it has heard one it is sure of, because a later one would not change the cut. If the first one is unsure, it listens on as before. The cut it finds is the same as before.
- **The words heard at the start are saved.** Each broadcast now saves `start_words.txt` in your settings folder, next to `end_words.txt`: every word the app heard at the start of the recording, with its time and how sure it was. The log also says how far into the recording it listened. If the start search is slow or the cut is wrong, include `start_words.txt` when you ask for help: it shows what the app heard during the prelude.

See the [README](https://github.com/Leaven-Labs/ChurchRadio-Studio#readme) for how to use it. `SHA256SUMS.txt` holds the checksums of the three downloads.
