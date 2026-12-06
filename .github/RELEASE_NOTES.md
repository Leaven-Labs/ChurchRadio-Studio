ChurchRadio Studio turns your Sunday service recording into a finished radio broadcast: your intro, the service with the organ prelude and the end trimmed, and songs from your own collection that fit the church year and fill the rest of the hour. Everything runs on your own computer: Windows, Mac and Linux.

## Install

The first start downloads the speech-recognition models once (about 620 MB); after that the app works offline. ffmpeg is included.

- **Windows 10 or 11 (64-bit):** download **ChurchRadio-Studio-Setup.exe** below and run it. Windows may say "Windows protected your PC" because the installer is not code-signed yet: click **More info → Run anyway**.
- **Mac with Apple silicon (M1 or newer), macOS 14 (Sonoma) or newer:** download **ChurchRadio-Studio-macOS.dmg**, open it and drag ChurchRadio Studio onto Applications. The app is not signed with an Apple developer ID yet, so the first time macOS says it can't check it: click **Done**, then **System Settings → Privacy & Security → Open Anyway**.
- **Linux, 64-bit (Ubuntu 22.04 or newer, or similar):** download **ChurchRadio-Studio-Linux-x86_64.tar.gz**, unpack it and run `ChurchRadio-Studio/install.sh`. It installs for you only, no `sudo` needed, and adds the app to your applications menu.

Already installed? Install the new version over the old one: it keeps your settings, songs, history and the speech models.

## What's new in 1.6.1

- **Finding the end of the service is faster.** The app used to listen to the whole of the last 10 minutes of the recording, in 30-second pieces, to find "Go now in peace" and the congregation's answer. It now listens from the end of the recording backwards and stops as soon as it has heard them, so the organ music after the service is often all it hears. It also no longer listens to an unclear piece several times over. The cut it finds is the same as before. How much time this saves depends on your recording and your computer: in our test, hearing the same 10 minutes took 85 seconds instead of 109, and stopping early saves more.
- **How long the search took, in the log.** The log now says how long the app listened for the start and for the end of the service, and how many pieces of the end it needed.
- Small updates to the parts the app is built with (the window toolkit and the speech recogniser), and the church year (Easter, Advent, the song seasons) now comes from the same code ChurchRadio Manager uses. Nothing changes in how the app picks songs.

See the [README](https://github.com/Leaven-Labs/ChurchRadio-Studio#readme) for how to use it. `SHA256SUMS.txt` holds the checksums of the three downloads.
