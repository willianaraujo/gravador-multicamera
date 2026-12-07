<p align="center">
  <img src="assets/icon.png" width="120" alt="Gravador Multicâmera">
</p>

<h1 align="center">Gravador Multicâmera <sub>(Multi-Camera Recorder)</sub></h1>

<p align="center">
  <a href="README.md">🇧🇷 Português</a> · <b>🇺🇸 English</b>
</p>

<p align="center">
  Record up to <b>4 USB cameras at once</b>, each to its own file, all <b>in sync</b> with a single microphone, on an everyday laptop, without stutters or dropped frames.
</p>

<p align="center">
  <img alt="Windows 10/11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows">
  <img alt="MIT License" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="100% vibe coded" src="https://img.shields.io/badge/100%25-vibe%20coded-ff69b4">
</p>

> The program's interface is in Brazilian Portuguese; the installer is available in Portuguese and English. A quick glossary is at the end of this page.

---

> [!IMPORTANT]
> **This project is 100% _vibe coded_.** Not a single line of code was typed by a human programmer. The program, the installer, the build scripts and this documentation were all written by artificial intelligence (**Claude, by Anthropic**) in a conversation with the author. The human's job was to describe the problem, test every version on the real hardware and report what worked and what didn't. The code has not been reviewed line by line. Use it at your own risk, and contributions are very welcome.

---

## Contents

- [Why this program exists](#why-this-program-exists)
- [The solution we arrived at](#the-solution-we-arrived-at)
- [Measured results](#measured-results)
- [Features](#features)
- [Installation](#installation)
- [How to use it](#how-to-use-it)
- [Hardware and disk tips](#hardware-and-disk-tips)
- [For developers](#for-developers)
- [Linux / .deb package: help wanted](#linux--deb-package-help-wanted)
- [License](#license)
- [Interface glossary](#interface-glossary)

---

## Why this program exists

The goal was simple: record videos with **three cameras** (two EMEET SmartCam C960 Ultra plus the laptop's built-in webcam), **each camera to a separate 1080p file**, all with the audio from a **wireless microphone**, so the footage could later be edited by cutting between angles.

The only computer available was an ordinary laptop: an **Intel Core i5-8365U** (a low-power, 15 W processor) with **integrated Intel UHD 620** graphics.

The first attempt used **OBS Studio** with the *Source Record* plugin, which records each source to its own file. Even after a lot of tuning, the recordings came out with the **picture freezing for seconds at a time**. The OBS log told the story: **90% to 97% of the frames were being dropped** due to overload, and in some configurations the plugin even **crashed OBS**.

The bottleneck wasn't the cameras or the disk. It was **the path the video took inside OBS**. For every camera, OBS:

1. **decodes** the MJPEG stream the camera sends, on the CPU;
2. **composites the scene** on the GPU at the canvas frame rate;
3. **re-encodes** each camera separately;
4. and still records a **fourth file** with the main scene.

That is far too much simultaneous work for a laptop CPU.

## The solution we arrived at

Instead of trying to "fix" OBS, we built a small program that uses **FFmpeg** to talk to the cameras directly and does no unnecessary work. Four ideas solve the whole problem:

### 1. Leave already-compressed video alone ("Original" mode)
USB cameras already deliver video **compressed as MJPEG**. In Original mode the program simply **copies** that stream to disk, with no decoding and no re-encoding. The CPU sits almost idle. The trade-off is file size: the files are large.

### 2. Compress on the GPU, not the CPU ("H.264 Intel QSV" modes)
For smaller files, the program uses **Intel Quick Sync Video (QSV)**, dedicated video hardware found in Intel processors with integrated graphics. There are two modes:
- **"CPU decodes, GPU compresses"**: the CPU decodes the MJPEG and the GPU encodes it to H.264;
- **"everything on the GPU" (the lightest)**: the Intel GPU **both decodes the MJPEG and encodes the H.264**, and the frames never even pass through main memory. The CPU just coordinates.

### 3. Frame-accurate sync between cameras and audio
FFmpeg opens the devices **one at a time**, and each camera takes 1 to 2 seconds to start. In the first version this left the **audio several seconds out of sync**. The fix:
- the **microphone is opened last** and becomes the **reference clock** (`-isync`);
- everything captured **before all devices are ready is discarded** (`-ss 0`);
- the screen shows **PREPARANDO…** ("getting ready…") and only then **● GRAVANDO** ("recording").

Result: **every file starts at exactly the same instant**.

### 4. Telling identical cameras apart
Both EMEET cameras show up in Windows **with the same name**. The program distinguishes them by their USB port path (shown as an "ID"), **remembers which camera goes in which slot** and **shows a live preview** so you can confirm. If you move a camera to another port, it warns you.

## Measured results

i5-8365U + UHD 620 laptop, recording 2 cameras at 1080p 60 fps plus 1 webcam at 720p 30 fps simultaneously, for 1 minute:

| Mode | Average CPU usage | Size (3 cameras, 1 min) | Dropped frames |
|---|---|---|---|
| OBS Studio + Source Record | overloaded | — | **90–97%** |
| **Original** (MJPEG copy) | very low | 2.4 GB | none |
| **H.264 QSV**, CPU decodes | 68% (peaks of 90%) | 488 MB | none |
| **H.264 QSV, everything on the GPU** | **18%** (peaks of 35%) | 482 MB | none |

## Features

- 🎥 **Up to 4 cameras** at once, each recorded to its own file under a name you choose (e.g. `Frontal - parte 001.mkv`).
- 🔊 **The same microphone's audio** in every video, as a **separate MP3**, or both.
- ⏱️ **Automatic sync** between cameras and audio, with a **GETTING READY → RECORDING** stage.
- ⚙️ **Three recording modes**: Original (MJPEG), H.264 QSV, and H.264 QSV "everything on the GPU".
- 📁 **One folder per recording**, named with date and time, plus a `sessao.json` with the session details.
- ✂️ **Automatic file splitting** every *X minutes* or *X MB*. The program learns how much data your cameras actually produce.
- 🖼️ **Live preview** of every camera, before and during recording.
- 🎚️ **Image adjustments** (brightness, contrast, saturation, white balance, exposure, focus…) with sliders, plus the camera driver's **full settings panel**.
- 💾 **Environments**: save every camera's adjustments under a name (e.g. "Office – morning") and re-apply them with one click.
- 🗜️ **Compress a session** to MP4 (H.264) after recording, optionally automatically. Originals are deleted only after the program has verified the MP4.
- 📊 **Monitoring**: free disk space, hours remaining, each file's size in real time, a "no data" warning per camera, and CPU usage.
- 🧾 **Detailed log** at `%APPDATA%\GravadorMulticamera\gravador.log` for troubleshooting.

## Installation

1. Download the **`GravadorMulticamera-Setup-x.y.z.exe`** installer from the [`distribuicao/`](distribuicao/) folder ("distribution") or from the [**Releases**](https://github.com/willianaraujo/gravador-multicamera/releases/latest) page.
2. Run it and follow the steps. The installer:
   - installs the program to **`C:\Program Files\Gravador Multicamera`**;
   - bundles **FFmpeg** (the "codecs") in the `ffmpeg\` subfolder, in the **latest stable version** available at build time;
   - creates Start-menu shortcuts and, if you want, a desktop shortcut;
   - can be removed from *Settings → Apps* like any other program.

**Requirements**
- Windows 10 or 11, 64-bit.
- For the **H.264 Intel QSV** modes: an Intel processor with integrated graphics (6th generation or newer) and an **up-to-date Intel graphics driver**. Without them, use Original mode, which works on any computer.

> Windows may show a "Windows protected your PC" warning because the installer isn't signed with a paid code-signing certificate. Click **More info → Run anyway**.

## How to use it

1. **Close OBS, Teams, Zoom and anything else** that uses the cameras. A camera can only be open in one program at a time.
2. In each slot (Câmera 1 to 4), tick **Usar** ("use"), type a **name** (it becomes the file name), pick the **camera** by looking at the preview, and choose **resolution/FPS**.
3. Choose the **microphone** (*Microfone*) and the destination folder (*Salvar em*).
4. Choose the recording mode (*Gravar como*):
   - **Original**: the CPU barely works, but the files are huge;
   - **QSV "tudo na placa"** (everything on the GPU): files about 5× smaller, with low CPU usage (if your computer supports it).
5. Click **INICIAR GRAVAÇÃO** (start recording). Wait until **PREPARANDO…** turns into **● GRAVANDO**, and only then start talking.
6. Click **PARAR GRAVAÇÃO** (stop recording). The files are in the session folder.

**Editing tip:** with the audio inside every video, editors such as DaVinci Resolve, Premiere or CapCut can **sync the cameras automatically from the audio waveform**.

## Hardware and disk tips

- **Video is written to disk in real time**; the file grows while you record.
- **Write rate** with 2 × 1080p cameras + 1 × 720p webcam:
  - Original mode: ~21 MB/s at 30 fps, ~37 MB/s at 60 fps;
  - QSV mode: ~8 MB/s.
- **A USB 3.0 external hard drive (even a 7200 rpm spinning one)** handles this comfortably, since it writes at 100–150 MB/s. Format it as **NTFS or exFAT**: FAT32 can't hold files over 4 GB, and the program warns you if it detects that case.
- Plug the cameras into **different USB ports** and avoid hubs. Too many cameras on the same USB controller may run out of bandwidth.
- **30 fps** produces half the data of 60 fps and is usually plenty for talking-head video.

## For developers

### Layout

```
src/gravador_multicamera.py         The program (Python 3 + Tkinter, single file)
installer/gravador-multicamera.iss  Installer (Inno Setup 6)
installer/fetch_ffmpeg.ps1          Downloads the latest stable FFmpeg (BtbN/FFmpeg-Builds)
installer/build_windows.ps1         Builds everything locally (exe + installer)
.github/workflows/build-windows.yml Automated build on GitHub Actions
distribuicao/                       Ready-to-use installer for end users
packaging/linux/                    Room for Linux packaging (.deb) — contributions welcome!
```

### Run from source (Windows)

```powershell
pip install -r requirements.txt
# put FFmpeg on your PATH or in src\ffmpeg\bin\
python src\gravador_multicamera.py
```

### Build the executable and the installer

```powershell
winget install JRSoftware.InnoSetup
powershell -ExecutionPolicy Bypass -File installer\build_windows.ps1
# output: out\GravadorMulticamera-Setup-<version>.exe
```

Or let **GitHub Actions** do it: every push is built and checked. A `vX.Y.Z` tag, or running the workflow manually, publishes a Release and refreshes the `distribuicao/` folder.

### Why isn't FFmpeg a Git submodule?
A submodule would bring in FFmpeg's **source code**, which would then have to be compiled together with dozens of libraries. What the installer actually needs are **ready-made binaries**, and those are published as release *assets* by the [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds) project. So `fetch_ffmpeg.ps1` **queries the GitHub API on every build and downloads the latest stable version**. In practice it has the same effect as an always-up-to-date submodule, but with binaries. The build also checks that the downloaded FFmpeg has everything the program needs (`dshow`, `h264_qsv`, `mjpeg_qsv`, `libmp3lame`, `-isync`) and fails if anything is missing.

### Test mode without cameras
Set `GRAVADOR_FAKE=1` to use simulated cameras and a simulated microphone (FFmpeg test patterns). It even works on Linux and is handy for working on the UI without any hardware.

## Linux / .deb package: help wanted

Right now the program is **Windows-only**: capture uses DirectShow (`dshow`) and the image adjustments use Windows COM interfaces. An **Ubuntu/Debian** version would be very welcome:

1. **Fork** the repository.
2. Implement capture through **V4L2** (`-f v4l2`), audio through **PulseAudio/ALSA**, image controls through `v4l2-ctl`, and **`.deb`** packaging under `packaging/linux/`.
3. Open a **Pull Request**. The maintainer will review and approve it.

See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`packaging/linux/README.md`](packaging/linux/README.md).

## License

- **Gravador Multicâmera** is released under the **MIT** license (see [`LICENSE`](LICENSE)).
- The installer bundles **FFmpeg**, a separate program distributed under the **GPL v3**, built by the BtbN/FFmpeg-Builds project. Source code: <https://github.com/FFmpeg/FFmpeg>. Details in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Interface glossary

| Portuguese | English |
|---|---|
| Iniciar / Parar gravação | Start / Stop recording |
| Preparando… / Gravando | Getting ready… / Recording |
| Usar · Nome · Câmera | Use · Name · Camera |
| Resolução · FPS | Resolution · FPS |
| Microfone · Salvar em | Microphone · Save to |
| Dividir arquivos (a cada X minutos / X MB) | Split files (every X minutes / X MB) |
| Gravar como | Record as |
| Áudio: junto em cada vídeo / arquivo MP3 separado / os dois | Audio: inside each video / separate MP3 file / both |
| Ajustar imagem · Painel do Windows | Adjust image · Windows (driver) panel |
| Ambiente · Salvar ambiente | Environment · Save environment |
| Compactar sessão (MP4) | Compress session (MP4) |
| Atualizar câmeras | Refresh cameras |
| Processador | CPU |

---

<p align="center"><sub>Made with 🤖 <b>100% vibe coding</b>: written by Claude (Anthropic), tested and directed by a human.</sub></p>
