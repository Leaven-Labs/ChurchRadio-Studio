ChurchRadio Studio turns your Sunday service recording into a finished radio broadcast: your intro, the service with the organ prelude and the end trimmed, and songs from your own collection that fit the church year and fill the rest of the hour. Everything runs on your own computer: Windows, Mac and Linux.

## Install

The first start downloads the speech-recognition models once (about 620 MB); after that the app works offline. ffmpeg is included.

- **Windows 10 or 11 (64-bit):** download **ChurchRadio-Studio-Setup.exe** below and run it. Windows may say "Windows protected your PC" because the installer is not code-signed yet: click **More info → Run anyway**.
- **Mac with Apple silicon (M1 or newer), macOS 14 (Sonoma) or newer:** download **ChurchRadio-Studio-macOS.dmg**, open it and drag ChurchRadio Studio onto Applications. The app is not signed with an Apple developer ID yet, so the first time macOS says it can't check it: click **Done**, then **System Settings → Privacy & Security → Open Anyway**.
- **Linux, 64-bit (Ubuntu 22.04 or newer, or similar):** download **ChurchRadio-Studio-Linux-x86_64.tar.gz**, unpack it and run `ChurchRadio-Studio/install.sh`. It installs for you only, no `sudo` needed, and adds the app to your applications menu.

Already installed? Install the new version over the old one: it keeps your settings, songs, history and the speech models.

## What's new in 1.7.0

- **Finding the end of the service is faster and misses less.** The pastor's last words are now found by *"in peace"* (it was *"Go now in peace"*). Pastors say it in several ways ("Go in peace", "Now go in peace", "So go in peace, serve the Lord"), and the speech recognition sometimes mishears the first word. When the words weren't found, the app listened to the whole last 10 minutes (up to 3½ minutes) and sometimes cut nothing at the end. On five real services, "in peace" found every end in under 30 seconds.
  **If you installed an earlier version:** your settings keep the words you had. If Settings → "The pastor's last words" says *Go now in peace*, change it to *in peace*.
- **Much faster with an NVIDIA graphics card (Windows).** If your PC has an NVIDIA card, the app offers to download NVIDIA's free cuBLAS library once (568 MB). The speech recognition then runs on the card: finding the start and end of the service took 2 to 5 times less time than on the processor. It is kept through updates, taken only from NVIDIA's own package and checked against its checksum. If the card ever fails, the app listens on the processor as before. **Settings → Speech models** turns it off.
- **Listening is faster on most computers.** The speech recognition now uses one thread per processor core instead of every thread but one, which was 7 to 21 % faster on an 8-core PC.
- The log now names the words from your settings when it explains the end cut (it always said "Go now in peace").

See the [README](https://github.com/Leaven-Labs/ChurchRadio-Studio#readme) for how to use it. `SHA256SUMS.txt` holds the checksums of the three downloads.
