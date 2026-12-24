# YouTube Downloader

A small Windows desktop app that saves a video or its audio from a link, built on [yt-dlp](https://github.com/yt-dlp/yt-dlp).

![Checking a video, choosing a resolution, then switching to MP3](docs/demo.gif)

## Features

- Accepts standard, Shorts, `youtu.be` and finished live-video links, and rejects links from other sites.
- **Check video** shows the title, length and available resolutions before you download.
- Saves video with audio, original audio, or MP3 at 320 kbps.
- Shows progress, speed and time remaining.
- **Cancel** stops the download and any conversion. Partial files can resume later.

## Run it

Requires Python 3.11 or later with Tkinter, and [Node.js](https://nodejs.org/) for full YouTube support in yt-dlp.

```powershell
git clone https://github.com/s-omarelnabawy-collab/youtube-downloader.git
cd youtube-downloader
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

After setup, double-click **Start Downloader.vbs** to open the app without a console window. FFmpeg comes with `imageio-ffmpeg`, so it needs no separate install.

If YouTube changes and downloads stop working, update yt-dlp:

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade "yt-dlp[default]"
```

## How it works

The window and the download run in separate processes. The worker writes progress events to a temporary JSON Lines file, and the window reads them. This keeps the window responsive and lets **Cancel** stop FFmpeg along with the download.

A chosen resolution is a maximum: the app takes the best stream at or below it. Separate video and audio streams are merged into MKV without re-encoding.

## Build a desktop version

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller pillow
.\.venv\Scripts\python.exe build_desktop.py --output dist --work build
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest test_app
```

The tests cover link validation and format selection. They do not download anything.

## Use

Download only content you own or have permission to save. The app does not read browser sign-ins, so private, paid, DRM-protected and sign-in-only videos may not work.
