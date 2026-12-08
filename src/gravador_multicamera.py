#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gravador Multicamera
https://github.com/willianaraujo/gravador-multicamera

Grava ate 4 cameras USB ao mesmo tempo, cada uma em seu proprio arquivo,
todas sincronizadas com o audio do mesmo microfone.

Modos de gravacao:
  - Original: o MJPEG que a camera entrega e copiado direto para o disco
    (quase nao usa processador; arquivos grandes).
  - H.264 Intel QSV: compressao em tempo real na placa de video Intel; no modo
    "tudo na placa" a decodificacao do MJPEG tambem acontece na GPU.

Projeto 100% "vibe coding": todo o codigo foi escrito por IA (Claude, da
Anthropic) a partir de conversas e testes em hardware real.

Requisitos (Windows 10/11 64 bits): FFmpeg com dshow/QSV, Python 3.10+,
pacotes "pillow" e "comtypes" (o instalador ja traz tudo).
Licenca: MIT. Veja LICENSE e THIRD_PARTY_NOTICES.md.
"""

import datetime
import glob
import hashlib
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

try:
    from PIL import Image, ImageTk
    HAVE_PIL = True
except Exception:  # pragma: no cover
    HAVE_PIL = False

APP_NAME = "Gravador Multicâmera"
APP_VERSION = "1.0.2"
MAX_CAMS = 4
IS_WIN = os.name == "nt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WIN else 0
# Modo de teste sem cameras (desenvolvimento): GRAVADOR_FAKE=1
FAKE = os.environ.get("GRAVADOR_FAKE") == "1"

PREVIEW_W, PREVIEW_H = 640, 360


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / "GravadorMulticamera"
    d.mkdir(parents=True, exist_ok=True)
    return d


_LOG_LOCK = threading.Lock()


def force_kill(proc):
    """Encerra o FFmpeg (e filhos) sem travar a janela: roda em segundo plano."""
    def _k():
        try:
            if IS_WIN:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=15)
            proc.kill()
        except Exception:
            pass
    threading.Thread(target=_k, daemon=True).start()


def run_with_timeout(fn, timeout):
    """Roda fn() numa thread; devolve (terminou, resultado_ou_erro). Se o disco travar, a janela não trava."""
    box = {}

    def _r():
        try:
            box["ok"] = fn()
        except Exception as e:  # noqa
            box["err"] = e
    t = threading.Thread(target=_r, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        return False, None
    if "err" in box:
        raise box["err"]
    return True, box.get("ok")


def file_log(msg: str):
    """Grava em %APPDATA%\\GravadorMulticamera\\gravador.log (para diagnostico)."""
    try:
        p = config_dir() / "gravador.log"
        with _LOG_LOCK:
            if p.exists() and p.stat().st_size > 5_000_000:
                p.replace(p.with_suffix(".old.log"))
            with open(p, "a", encoding="utf-8") as f:
                f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")
    except Exception:
        pass


def filesystem_of(path: Path) -> str:
    """Tipo do sistema de arquivos (NTFS, exFAT, FAT32...) - so Windows."""
    if not IS_WIN:
        return ""
    try:
        import ctypes
        drive = os.path.splitdrive(str(path.resolve()))[0] + "\\"
        buf = ctypes.create_unicode_buffer(64)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(drive), None, 0, None, None,
                                                          None, buf, 64)
        return buf.value if ok else ""
    except Exception:
        return ""


class CpuMeter:
    """Uso total do processador (%), sem bibliotecas extras."""

    def __init__(self):
        self.last = self._read()

    def _read(self):
        try:
            if IS_WIN:
                import ctypes
                from ctypes import wintypes
                i, k, u = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
                ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u))
                f = lambda t: (t.dwHighDateTime << 32) | t.dwLowDateTime  # noqa: E731
                idle, kern, user = f(i), f(k), f(u)
                return idle, kern + user  # kernel inclui idle
            with open("/proc/stat") as fh:
                v = [int(x) for x in fh.readline().split()[1:]]
            return v[3] + v[4], sum(v)
        except Exception:
            return None

    def percent(self):
        cur = self._read()
        if not cur or not self.last:
            self.last = cur
            return None
        di, dt = cur[0] - self.last[0], cur[1] - self.last[1]
        self.last = cur
        return max(0.0, min(100.0, 100.0 * (1 - di / dt))) if dt > 0 else None


def videos_dir() -> Path:
    home = Path.home()
    for name in ("Videos", "Vídeos"):
        if (home / name).is_dir():
            return home / name
    return home


def safe_name(text: str) -> str:
    """Nome seguro para arquivo (sem caracteres proibidos no Windows nem %)."""
    text = re.sub(r'[<>:"/\\|?*%\x00-\x1f]', "", text or "").strip().rstrip(".")
    return text or "Camera"


def short_id(alt: str) -> str:
    return hashlib.md5((alt or "").lower().encode("utf-8")).hexdigest()[:4].upper()


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} TB"


def fmt_time(secs: float) -> str:
    secs = int(max(0, secs))
    return f"{secs // 3600:02d}:{(secs % 3600) // 60:02d}:{secs % 60:02d}"


def run_capture(cmd, timeout=20) -> str:
    """Executa um comando e devolve stdout+stderr como texto."""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, timeout=timeout,
                           creationflags=NO_WINDOW)
        return p.stdout.decode("utf-8", errors="replace")
    except subprocess.TimeoutExpired as e:
        return (e.stdout or b"").decode("utf-8", errors="replace")
    except Exception as e:  # pragma: no cover
        return f"ERRO: {e}"


# ---------------------------------------------------------------------------
# FFmpeg: localizar, listar dispositivos e modos
# ---------------------------------------------------------------------------

def find_ffmpeg():
    exe = "ffmpeg.exe" if IS_WIN else "ffmpeg"
    here = Path(__file__).resolve().parent
    cands = []
    if getattr(sys, "frozen", False):  # executavel gerado pelo PyInstaller
        app_dir = Path(sys.executable).resolve().parent
        cands += [app_dir / "ffmpeg" / "bin" / exe, app_dir / exe]
    cands += [here / "ffmpeg" / "bin" / exe, here / exe, here.parent / "ffmpeg" / "bin" / exe]
    w = shutil.which("ffmpeg")
    if w:
        cands.append(Path(w))
    if IS_WIN:
        la = os.environ.get("LOCALAPPDATA", "")
        cands.append(Path(la) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe")
        cands += [Path(p) for p in glob.glob(os.path.join(
            la, "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "*", "bin", "ffmpeg.exe"))]
        cands += [Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
                  Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "ffmpeg" / "bin" / "ffmpeg.exe"]
    for c in cands:
        try:
            if c and c.exists():
                return str(c)
        except OSError:
            pass
    return None


def find_ffprobe(ffmpeg):
    if not ffmpeg:
        return None
    p = Path(ffmpeg)
    cand = p.with_name("ffprobe.exe" if IS_WIN else "ffprobe")
    if cand.exists():
        return str(cand)
    w = shutil.which("ffprobe")
    return w


def detect_caps(ffmpeg):
    caps = {"wallclock": False, "atomic": False, "qsv": False, "isync": False}
    full = run_capture([ffmpeg, "-hide_banner", "-h", "full"], timeout=30)
    caps["isync"] = "-isync" in full
    enc_list = run_capture([ffmpeg, "-hide_banner", "-encoders"])
    caps["mp3"] = "libmp3lame" in enc_list
    caps["qsv"] = "h264_qsv" in enc_list
    caps["mjpeg_qsv"] = "mjpeg_qsv" in run_capture([ffmpeg, "-hide_banner", "-decoders"])
    if FAKE:
        caps["atomic"] = "atomic_writing" in run_capture([ffmpeg, "-hide_banner", "-h", "muxer=image2"])
        return caps
    h = run_capture([ffmpeg, "-hide_banner", "-h", "demuxer=dshow"])
    caps["wallclock"] = "use_video_device_timestamps" in h
    m = run_capture([ffmpeg, "-hide_banner", "-h", "muxer=image2"])
    caps["atomic"] = "atomic_writing" in m
    return caps


_DEV_RE = re.compile(r'"(.+?)"\s*\((video|audio|none|video, audio|audio, video)\)\s*$')
_ALT_RE = re.compile(r'Alternative name\s+"(.+?)"')
_OLD_RE = re.compile(r'\]\s+"(.+)"\s*$')


def parse_device_list(text):
    """Interpreta a saida de 'ffmpeg -list_devices true -f dshow -i dummy'."""
    videos, audios = [], []
    section = None
    last = []  # dispositivos que aguardam o "Alternative name"
    for line in text.splitlines():
        if "DirectShow video devices" in line:
            section = "video"
            continue
        if "DirectShow audio devices" in line:
            section = "audio"
            continue
        m = _ALT_RE.search(line)
        if m:
            for d in last:
                d["alt"] = m.group(1)
            last = []
            continue
        m = _DEV_RE.search(line)
        if m:
            name, kind = m.group(1), m.group(2)
        else:
            m2 = _OLD_RE.search(line)
            if not (m2 and section):
                continue
            name, kind = m2.group(1), section
        last = []
        if "video" in kind:
            d = {"name": name, "alt": name, "kind": "video"}
            videos.append(d)
            last.append(d)
        if "audio" in kind:
            d = {"name": name, "alt": name, "kind": "audio"}
            audios.append(d)
            last.append(d)
    return videos, audios


_OPT_RE = re.compile(r'(vcodec|pixel_format)=(\S+)\s+min s=(\d+)x(\d+) fps=([\d.]+)\s+max s=(\d+)x(\d+) fps=([\d.]+)')


def parse_video_modes(text):
    modes = {}
    for m in _OPT_RE.finditer(text):
        kind, codec = m.group(1), m.group(2)
        w, h = int(m.group(6)), int(m.group(7))
        fmin, fmax = float(m.group(5)), float(m.group(8))
        c = codec if kind == "vcodec" else "raw:" + codec
        key = f"{c}|{w}x{h}"
        old = modes.get(key)
        if old:
            fmin, fmax = min(fmin, old["fmin"]), max(fmax, old["fmax"])
        modes[key] = {"key": key, "codec": c, "w": w, "h": h, "fmin": fmin, "fmax": fmax}

    def score(md):
        return (md["codec"] == "mjpeg", md["codec"] == "h264", md["w"] * md["h"])
    return sorted(modes.values(), key=score, reverse=True)


def list_devices(ffmpeg):
    if FAKE:
        v = [{"name": "EMEET SmartCam C960 Ultra", "alt": r"@device_pnp_\\?\usb#vid_328f&pid_00f1&mi_00#7&5beae7d&0&0000#{fake}\global", "kind": "video"},
             {"name": "Integrated Webcam", "alt": r"@device_pnp_\\?\usb#vid_0bda&pid_585b&mi_00#6&15e7ef6a&0&0000#{fake}\global", "kind": "video"},
             {"name": "EMEET SmartCam C960 Ultra", "alt": r"@device_pnp_\\?\usb#vid_328f&pid_00f1&mi_00#7&2d6aab48&0&0000#{fake}\global", "kind": "video"}]
        a = [{"name": "Microfone (Wireless microphone)", "alt": "@device_cm_{fake}\\wave_{AAAA}", "kind": "audio"},
             {"name": "Microfone (Realtek(R) Audio)", "alt": "@device_cm_{fake}\\wave_{BBBB}", "kind": "audio"}]
        return v, a
    out = run_capture([ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"])
    file_log("list_devices:\n" + out)
    return parse_device_list(out)


def list_video_modes(ffmpeg, alt):
    if FAKE:
        if "0bda" in alt:
            return parse_video_modes("vcodec=mjpeg  min s=1280x720 fps=30 max s=1280x720 fps=30\n"
                                     "vcodec=mjpeg  min s=640x360 fps=30 max s=640x360 fps=30\n")
        return parse_video_modes("vcodec=mjpeg  min s=1920x1080 fps=5 max s=1920x1080 fps=60\n"
                                 "vcodec=mjpeg  min s=1280x720 fps=5 max s=1280x720 fps=60\n"
                                 "vcodec=mjpeg  min s=640x360 fps=5 max s=640x360 fps=60\n"
                                 "pixel_format=yuyv422  min s=640x480 fps=5 max s=640x480 fps=30\n")
    out = run_capture([ffmpeg, "-hide_banner", "-f", "dshow", "-list_options", "true",
                       "-i", f"video={alt}"], timeout=20)
    return parse_video_modes(out)


def default_mode(modes):
    for md in modes:
        if md["codec"] == "mjpeg" and (md["w"], md["h"]) == (1920, 1080):
            return md
    mj = [m for m in modes if m["codec"] == "mjpeg" and m["w"] <= 1920]
    if mj:
        return max(mj, key=lambda m: m["w"] * m["h"])
    return modes[0] if modes else None


def preview_mode(modes, rec):
    """Modo leve para a pre-visualizacao: MJPEG, mesma proporcao, largura >= 640."""
    if not rec:
        return None
    ar = rec["w"] / rec["h"]
    cands = [m for m in modes if m["codec"] == rec["codec"] and abs(m["w"] / m["h"] - ar) < 0.02
             and m["w"] >= 640]
    if cands:
        return min(cands, key=lambda m: m["w"] * m["h"])
    return rec


def pick_fps(md, wanted=30):
    """Escolhe um FPS que a camera realmente aceita."""
    if not md:
        return wanted
    if md["fmin"] - 0.01 <= wanted <= md["fmax"] + 0.01:
        return wanted
    f = md["fmin"] if wanted < md["fmin"] else md["fmax"]
    return int(round(f))


def fps_choices(md):
    if not md:
        return ["30"]
    out = []
    for f in (60, 50, 30, 25, 24, 20, 15):
        if md["fmin"] - 0.01 <= f <= md["fmax"] + 0.01:
            out.append(str(f))
    return out or [f"{md['fmax']:g}"]


def mode_label(md):
    codec = md["codec"]
    c = "MJPEG" if codec == "mjpeg" else ("H.264" if codec == "h264" else codec.replace("raw:", "").upper() + " (sem compressão)")
    return f"{md['w']}x{md['h']} · {c}"


def estimate_mbps(md, fps, enc="original"):
    if not md:
        return 50.0
    px = md["w"] * md["h"] * float(fps)
    if enc != "original":
        return max(2.0, px * 0.12 / 1e6)
    if md["codec"] == "h264":
        return max(2.0, px * 0.12 / 1e6)
    return max(5.0, px * 1.0 / 1e6)  # MJPEG ~1 bit por pixel


def moniker_name(alt):
    """Converte o 'Alternative name' do FFmpeg no nome do moniker do DirectShow."""
    for a, b in (("@device_pnp_", "@device:pnp:"), ("@device_cm_", "@device:cm:"),
                 ("@device_sw_", "@device:sw:")):
        if alt.startswith(a):
            return b + alt[len(a):]
    return alt


# ---------------------------------------------------------------------------
# Comandos do FFmpeg
# ---------------------------------------------------------------------------

ENC_MODES = [
    ("original", "Original MJPEG — sem compressão (menor uso do processador, arquivo grande)"),
    ("qsv", "H.264 Intel QSV — processador decodifica, placa comprime"),
    ("qsv_gpu", "H.264 Intel QSV — tudo na placa de vídeo (experimental, o mais leve)"),
]


def video_input_args(cam, caps, fps, md, rtbuf="256M", enc="original"):
    if FAKE:
        return ["-f", "lavfi", "-i",
                f"testsrc2=size={md['w']}x{md['h']}:rate={fps},realtime"]
    a = ["-f", "dshow", "-rtbufsize", rtbuf]
    if caps.get("wallclock"):
        a += ["-use_video_device_timestamps", "0"]
    a += ["-video_size", f"{md['w']}x{md['h']}", "-framerate", str(fps)]
    codec = md["codec"]
    if codec.startswith("raw:"):
        a += ["-pixel_format", codec[4:]]
    elif codec == "mjpeg" and enc == "qsv_gpu":
        # decodificacao do MJPEG na propria placa Intel, quadros ficam na memoria de video
        a += ["-hwaccel", "qsv", "-hwaccel_output_format", "qsv", "-c:v", "mjpeg_qsv"]
    else:
        a += ["-vcodec", codec]
    a += ["-i", f"video={cam['alt']}"]
    return a


def audio_input_args(audio_alt):
    if FAKE:
        return ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000,arealtime"]
    return ["-f", "dshow", "-audio_buffer_size", "50",
            "-i", f"audio={audio_alt}"]


def video_codec_args(md, enc="original", fps=30):
    gop = ["-g", str(int(fps) * 2)]
    if enc in ("qsv", "qsv_gpu"):
        if FAKE:  # sem placa Intel no ambiente de teste
            return ["-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23"] + gop
        vf = "vpp_qsv=format=nv12" if (enc == "qsv_gpu" and md["codec"] == "mjpeg") else "format=nv12"
        return ["-vf", vf, "-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "25"] + gop
    if not FAKE and md["codec"] in ("mjpeg", "h264"):
        return ["-c:v", "copy"]
    return ["-c:v", "mjpeg", "-q:v", "3"]


def build_record_cmd(ffmpeg, cams, audio_alt, session_dir, caps, preview_dir=None, audio_mode="video",
                     enc="original"):
    """cams: lista de dicts {label, alt, md, fps, split_secs}
    audio_mode: "video" (audio em cada video), "mp3" (arquivo separado), "both".

    Sincronia: o FFmpeg abre as entradas uma de cada vez (cada camera leva ~1-2 s).
    O microfone e aberto por ultimo e serve de referencia de tempo (-isync): todas
    as cameras sao alinhadas ao relogio dele e "-ss 0" descarta o que foi captado
    antes de tudo estar pronto. Assim todos os arquivos comecam no mesmo instante.
    """
    cmd = [ffmpeg, "-hide_banner", "-y", "-loglevel", "warning", "-stats"]
    ref = len(cams) if audio_alt else len(cams) - 1  # ultima entrada aberta
    use_sync = caps.get("isync") and len(cams) + (1 if audio_alt else 0) > 1
    def cenc(c):  # camera que a placa nao decodifica bem: processador decodifica, placa comprime
        return "qsv" if (enc == "qsv_gpu" and c.get("cpu_decode")) else enc
    for i, c in enumerate(cams):
        a = video_input_args(c, caps, c["fps"], c["md"], enc=cenc(c))
        if use_sync and i != ref:
            a = a[:-2] + ["-isync", str(ref)] + a[-2:]
        cmd += a
    a_idx = None
    if audio_alt:
        a_idx = len(cams)
        cmd += audio_input_args(audio_alt)
    sync_out = ["-ss", "0"] if use_sync else []
    audio_in_video = a_idx is not None and audio_mode in ("video", "both")
    for i, c in enumerate(cams):
        cmd += ["-map", f"{i}:v:0"]
        if audio_in_video:
            cmd += ["-map", f"{a_idx}:a:0"]
        cmd += video_codec_args(c["md"], cenc(c), c["fps"])
        if audio_in_video:
            cmd += ["-c:a", "aac", "-b:a", "192k"]
        cmd += sync_out
        base = str(Path(session_dir) / safe_name(c["label"]))
        if c.get("split_secs"):
            cmd += ["-f", "segment", "-segment_time", str(int(c["split_secs"])),
                    "-segment_start_number", "1", "-reset_timestamps", "1",
                    "-segment_format", "matroska", f"{base} - parte %03d.mkv"]
        else:
            cmd += ["-f", "matroska", f"{base}.mkv"]
    if a_idx is not None and audio_mode in ("mp3", "both"):
        cmd += ["-map", f"{a_idx}:a:0"]
        if caps.get("mp3", True):
            cmd += ["-c:a", "libmp3lame", "-b:a", "192k"] + sync_out + [str(Path(session_dir) / "Audio.mp3")]
        else:
            cmd += ["-c:a", "aac", "-b:a", "192k"] + sync_out + [str(Path(session_dir) / "Audio.m4a")]
    if preview_dir:
        for i, c in enumerate(cams):
            md = c["md"]
            if cenc(c) == "qsv_gpu" and md["codec"] == "mjpeg" and not FAKE:
                # quadros estao na memoria da placa: pega so 2 por segundo e baixa para a memoria
                # principal (sem criar superficies novas na GPU, que alguns drivers recusam)
                vf = (f"fps=2,hwdownload,format=pix_fmts=nv12|yuyv422|p010le,"
                      f"scale={PREVIEW_W}:-2,format=yuvj420p")
            else:
                vf = f"fps=2,scale={PREVIEW_W}:-2"
            cmd += ["-map", f"{i}:v:0", "-vf", vf, "-q:v", "7"] + sync_out
            cmd += ["-f", "image2", "-update", "1"]
            if caps.get("atomic"):
                cmd += ["-atomic_writing", "1"]
            cmd += [str(Path(preview_dir) / f"cam{i}.jpg")]
    return cmd


def build_preview_cmd(ffmpeg, cam, caps, md, fps, plain=False):
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error"]
    if plain and not FAKE:  # sem impor resolucao/fps: o que a camera quiser
        cmd += ["-f", "dshow", "-rtbufsize", "64M", "-i", f"video={cam['alt']}"]
    else:
        cmd += video_input_args(cam, caps, fps, md, rtbuf="64M")
    cmd += ["-an", "-vf", f"fps=12,scale={PREVIEW_W}:-2", "-q:v", "6", "-f", "mjpeg", "pipe:1"]
    return cmd


# ---------------------------------------------------------------------------
# Pre-visualizacao (processo FFmpeg que entrega JPEGs pequenos)
# ---------------------------------------------------------------------------

class PreviewStream:
    def __init__(self, cmd, on_error):
        self.cmd = cmd
        self.on_error = on_error
        self.latest = None
        self.seq = 0
        self.proc = None
        self.stopped = False
        self.err_tail = []
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        try:
            self.proc = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        except Exception as e:
            self.on_error(str(e))
            return
        if self.stopped:  # stop() chamado antes do processo existir
            self._kill()
            return
        threading.Thread(target=self._read_err, daemon=True).start()
        buf = b""
        out = self.proc.stdout
        while not self.stopped:
            chunk = out.read1(65536) if hasattr(out, "read1") else out.read(65536)
            if not chunk:
                break
            buf += chunk
            while True:
                s = buf.find(b"\xff\xd8")
                if s < 0:
                    buf = b""
                    break
                e = buf.find(b"\xff\xd9", s + 2)
                if e < 0:
                    buf = buf[s:]
                    break
                self.latest = buf[s:e + 2]
                self.seq += 1
                buf = buf[e + 2:]
            if len(buf) > 8_000_000:
                buf = b""
        code = self.proc.wait()
        if not self.stopped and code != 0:
            time.sleep(0.2)
            self.on_error(" | ".join(self.err_tail[-4:]) or f"código {code}")

    def _read_err(self):
        for line in iter(self.proc.stderr.readline, b""):
            t = line.decode("utf-8", errors="replace").strip()
            if t:
                self.err_tail.append(t)
                self.err_tail = self.err_tail[-10:]

    def _kill(self):
        p = self.proc
        if p and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass

    def stop(self, wait=False):
        self.stopped = True
        self._kill()
        if wait:
            self.thread.join(timeout=6)
            self._kill()


# ---------------------------------------------------------------------------
# Ajustes de imagem (DirectShow: IAMVideoProcAmp / IAMCameraControl)
# ---------------------------------------------------------------------------

PROC_AMP = [(0, "Brilho"), (1, "Contraste"), (2, "Matiz"), (3, "Saturação"), (4, "Nitidez"),
            (5, "Gama"), (7, "Balanço de branco"), (8, "Compensação de contraluz"), (9, "Ganho")]
CAM_CTRL = [(4, "Exposição"), (6, "Foco"), (3, "Zoom"), (0, "Pan"), (1, "Tilt"), (2, "Rotação"), (5, "Íris")]
FLAG_AUTO, FLAG_MANUAL = 1, 2

_dshow = None


def _load_dshow():
    """Carrega as interfaces COM do DirectShow (somente Windows)."""
    global _dshow
    if _dshow is not None:
        return _dshow
    if not IS_WIN:
        _dshow = False
        return _dshow
    try:
        import ctypes
        from ctypes import POINTER, byref, c_long, c_ulong, c_void_p, c_int, HRESULT, Structure
        import comtypes
        from comtypes import GUID, IUnknown, COMMETHOD

        class IBindCtx(IUnknown):
            _iid_ = GUID("{0000000e-0000-0000-C000-000000000046}")
            _methods_ = []

        class IMoniker(IUnknown):
            _iid_ = GUID("{0000000f-0000-0000-C000-000000000046}")
            _methods_ = [
                COMMETHOD([], HRESULT, "GetClassID", (["in"], c_void_p, "pClassID")),
                COMMETHOD([], HRESULT, "IsDirty"),
                COMMETHOD([], HRESULT, "Load", (["in"], c_void_p, "pStm")),
                COMMETHOD([], HRESULT, "Save", (["in"], c_void_p, "pStm"), (["in"], c_int, "fClearDirty")),
                COMMETHOD([], HRESULT, "GetSizeMax", (["in"], c_void_p, "pcbSize")),
                COMMETHOD([], HRESULT, "BindToObject",
                          (["in"], POINTER(IBindCtx), "pbc"),
                          (["in"], c_void_p, "pmkToLeft"),
                          (["in"], POINTER(GUID), "riidResult"),
                          (["out"], POINTER(POINTER(IUnknown)), "ppvResult")),
            ]

        def _amp_methods():
            return [
                COMMETHOD([], HRESULT, "GetRange", (["in"], c_long, "Property"),
                          (["out"], POINTER(c_long), "pMin"), (["out"], POINTER(c_long), "pMax"),
                          (["out"], POINTER(c_long), "pSteppingDelta"), (["out"], POINTER(c_long), "pDefault"),
                          (["out"], POINTER(c_long), "pCapsFlags")),
                COMMETHOD([], HRESULT, "Set", (["in"], c_long, "Property"), (["in"], c_long, "lValue"),
                          (["in"], c_long, "Flags")),
                COMMETHOD([], HRESULT, "Get", (["in"], c_long, "Property"),
                          (["out"], POINTER(c_long), "lValue"), (["out"], POINTER(c_long), "Flags")),
            ]

        class IAMVideoProcAmp(IUnknown):
            _iid_ = GUID("{C6E13360-30AC-11d0-A18C-00A0C9118956}")
            _methods_ = _amp_methods()

        class IAMCameraControl(IUnknown):
            _iid_ = GUID("{C6E13370-30AC-11d0-A18C-00A0C9118956}")
            _methods_ = _amp_methods()

        class CAUUID(Structure):
            _fields_ = [("cElems", c_ulong), ("pElems", POINTER(GUID))]

        class ISpecifyPropertyPages(IUnknown):
            _iid_ = GUID("{B196B28B-BAB4-101A-B69C-00AA00341D07}")
            _methods_ = [COMMETHOD([], HRESULT, "GetPages", (["in"], POINTER(CAUUID), "pPages"))]

        ole32 = ctypes.oledll.ole32
        oleaut32 = ctypes.oledll.oleaut32
        IID_IBaseFilter = GUID("{56a86895-0ad4-11ce-b03a-0020af0ba770}")

        def bind_filter(alt):
            pbc = POINTER(IBindCtx)()
            ole32.CreateBindCtx(0, byref(pbc))
            eaten = c_ulong()
            mk = POINTER(IMoniker)()
            ole32.MkParseDisplayName(pbc, ctypes.c_wchar_p(moniker_name(alt)), byref(eaten), byref(mk))
            return mk.BindToObject(pbc, None, IID_IBaseFilter)

        def _show_page(alt, caption):
            flt = bind_filter(alt)
            spp = flt.QueryInterface(ISpecifyPropertyPages)
            ca = CAUUID()
            spp.GetPages(byref(ca))
            arr = (POINTER(IUnknown) * 1)(flt)
            try:
                oleaut32.OleCreatePropertyFrame(None, 0, 0, ctypes.c_wchar_p(caption), 1, arr,
                                                ca.cElems, ca.pElems, 0, 0, None)
            finally:
                if ca.pElems:
                    ctypes.windll.ole32.CoTaskMemFree(ca.pElems)

        def property_page(alt, caption):
            comtypes.CoInitialize()
            try:
                _show_page(alt, caption)  # objetos COM liberados ao sair desta funcao
            except Exception as e:
                print("Painel do Windows falhou:", e)
            finally:
                comtypes.CoUninitialize()

        _dshow = {"bind_filter": bind_filter, "IAMVideoProcAmp": IAMVideoProcAmp,
                  "IAMCameraControl": IAMCameraControl, "property_page": property_page}
    except Exception as e:  # pragma: no cover
        print("DirectShow indisponível:", e)
        _dshow = False
    return _dshow


class CameraControls:
    """Le e altera brilho, contraste, exposicao etc. direto no driver da camera."""

    def __init__(self, alt):
        self.alt = alt
        self.amp = None
        self.cam = None
        self.ok = False
        self.error = ""
        self._fake = {}
        if FAKE:
            self.ok = True
            self._fake = {"pa:0": [0, FLAG_MANUAL], "pa:1": [32, FLAG_MANUAL], "pa:3": [64, FLAG_MANUAL],
                          "pa:7": [4600, FLAG_AUTO], "cc:4": [-6, FLAG_AUTO], "cc:6": [0, FLAG_AUTO]}
            return
        ds = _load_dshow()
        if not ds:
            self.error = "Ajustes indisponíveis (instale o pacote 'comtypes')."
            return
        try:
            flt = ds["bind_filter"](alt)
            try:
                self.amp = flt.QueryInterface(ds["IAMVideoProcAmp"])
            except Exception:
                self.amp = None
            try:
                self.cam = flt.QueryInterface(ds["IAMCameraControl"])
            except Exception:
                self.cam = None
            self.ok = bool(self.amp or self.cam)
            if not self.ok:
                self.error = "Esta câmera não expõe ajustes pelo Windows."
        except Exception as e:
            self.error = f"Não foi possível acessar os ajustes: {e}"

    def _iface(self, key):
        return self.amp if key.startswith("pa:") else self.cam

    def describe(self):
        """Lista de controles suportados com faixa e valor atual."""
        out = []
        if FAKE:
            ranges = {"pa:0": (-64, 64, 1, 0, 2), "pa:1": (0, 95, 1, 32, 2), "pa:3": (0, 128, 1, 64, 2),
                      "pa:7": (2800, 6500, 10, 4600, 3), "cc:4": (-13, -1, 1, -6, 3), "cc:6": (0, 1023, 1, 0, 3)}
            names = dict([(f"pa:{i}", n) for i, n in PROC_AMP] + [(f"cc:{i}", n) for i, n in CAM_CTRL])
            for k, (mn, mx, st, df, caps) in ranges.items():
                v, f = self._fake[k]
                out.append({"key": k, "name": names[k], "min": mn, "max": mx, "step": st, "default": df,
                            "caps": caps, "value": v, "flags": f})
            return out
        for prefix, table, iface in (("pa", PROC_AMP, self.amp), ("cc", CAM_CTRL, self.cam)):
            if not iface:
                continue
            for pid, name in table:
                try:
                    mn, mx, st, df, caps = iface.GetRange(pid)
                    v, f = iface.Get(pid)
                except Exception:
                    continue
                if mx <= mn:
                    continue
                out.append({"key": f"{prefix}:{pid}", "name": name, "min": mn, "max": mx,
                            "step": max(1, st), "default": df, "caps": caps, "value": v, "flags": f})
        return out

    def set(self, key, value, auto):
        flags = FLAG_AUTO if auto else FLAG_MANUAL
        if FAKE:
            self._fake[key] = [int(value), flags]
            return True
        iface = self._iface(key)
        if not iface:
            return False
        try:
            iface.Set(int(key.split(":")[1]), int(value), flags)
            return True
        except Exception:
            return False

    def snapshot(self):
        return {d["key"]: [int(d["value"]), int(d["flags"])] for d in self.describe()}

    def apply(self, values):
        ok = 0
        for key, (v, f) in (values or {}).items():
            if self.set(key, v, bool(int(f) & FLAG_AUTO)):
                ok += 1
        return ok

    def open_windows_panel(self, caption):
        if FAKE:
            return
        ds = _load_dshow()
        if not ds:
            raise RuntimeError("comtypes não instalado")
        threading.Thread(target=lambda: ds["property_page"](self.alt, caption), daemon=True).start()


# ---------------------------------------------------------------------------
# Configuracao
# ---------------------------------------------------------------------------

def default_config():
    return {
        "slots": [{"enabled": i < 3, "alt": "", "name": "", "label": f"Camera {i + 1}",
                   "mode": "", "fps": "30"} for i in range(MAX_CAMS)],
        "audio_alt": "", "audio_name": "",
        "output_dir": str(videos_dir() / "Gravacoes Multicamera"),
        "split_mode": "minutes", "split_minutes": 10, "split_mb": 4000,
        "preview_while_recording": False,
        "audio_mode": "video", "auto_compact": False, "compact_delete": False,
        "known": {}, "bitrates": {}, "modes_cache": {},
        "profiles": {}, "current_profile": "",
    }


def load_config():
    cfg = default_config()
    p = config_dir() / "config.json"
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            for k, v in data.items():
                cfg[k] = v
            while len(cfg["slots"]) < MAX_CAMS:
                cfg["slots"].append(default_config()["slots"][len(cfg["slots"])])
        except Exception:
            pass
    return cfg


def save_config(cfg):
    p = config_dir() / "config.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


# ---------------------------------------------------------------------------
# Interface
# ---------------------------------------------------------------------------

class Slot:
    def __init__(self, app, idx, parent):
        self.app = app
        self.idx = idx
        self.alt = ""
        self.modes = []
        self.preview = None
        self.shown_seq = -1
        self.photo = None
        self.warning = ""
        c = app.cfg["slots"][idx]

        self.frame = ttk.LabelFrame(parent, text=f"  Câmera {idx + 1}  ", padding=6)
        self.enabled = tk.BooleanVar(value=c.get("enabled", True))
        self.label = tk.StringVar(value=c.get("label") or f"Camera {idx + 1}")
        self.device = tk.StringVar()
        self.mode = tk.StringVar()
        self.fps = tk.StringVar(value=str(c.get("fps", "30")))
        self.status = tk.StringVar(value="")

        top = ttk.Frame(self.frame)
        top.pack(fill="x")
        ttk.Checkbutton(top, text="Usar", variable=self.enabled, command=self.on_enable).pack(side="left")
        ttk.Label(top, text="  Nome:").pack(side="left")
        self.e_label = ttk.Entry(top, textvariable=self.label, width=14)
        self.e_label.pack(side="left", padx=4)
        self.e_label.bind("<FocusOut>", lambda e: app.save())
        self.cb_dev = ttk.Combobox(top, textvariable=self.device, state="readonly", width=34)
        self.cb_dev.pack(side="left", padx=4, fill="x", expand=True)
        self.cb_dev.bind("<<ComboboxSelected>>", lambda e: app.on_device_selected(self))

        row2 = ttk.Frame(self.frame)
        row2.pack(fill="x", pady=(4, 0))
        self.cb_mode = ttk.Combobox(row2, textvariable=self.mode, state="readonly", width=20)
        self.cb_mode.pack(side="left")
        self.cb_mode.bind("<<ComboboxSelected>>", lambda e: app.on_mode_selected(self))
        ttk.Label(row2, text="FPS").pack(side="left", padx=(6, 0))
        self.cb_fps = ttk.Combobox(row2, textvariable=self.fps, state="readonly", width=4)
        self.cb_fps.pack(side="left", padx=4)
        self.cb_fps.bind("<<ComboboxSelected>>", lambda e: app.on_mode_selected(self))
        self.b_panel = ttk.Button(row2, text="Painel do Windows", command=lambda: app.open_windows_panel(self))
        self.b_panel.pack(side="right")
        self.b_adj = ttk.Button(row2, text="Ajustar imagem…", command=lambda: app.open_adjust(self))
        self.b_adj.pack(side="right", padx=4)

        self.l_status = ttk.Label(self.frame, textvariable=self.status, foreground="#555")
        self.l_status.pack(side="bottom", fill="x")
        self.box = tk.Frame(self.frame, background="#111", width=320, height=180)
        self.box.pack(fill="both", expand=True, pady=(6, 2))
        self.box.pack_propagate(False)
        self.canvas = tk.Label(self.box, background="#111", foreground="#bbb", text="sem imagem")
        self.canvas.pack(fill="both", expand=True)
        self.box.bind("<Configure>", lambda e: setattr(self, "box_size", (e.width, e.height)))
        self.box_size = (320, 180)

    # -- helpers --
    def current_mode(self):
        key = self.mode_key()
        for m in self.modes:
            if m["key"] == key:
                return m
        return None

    def mode_key(self):
        lbl = self.mode.get()
        for m in self.modes:
            if mode_label(m) == lbl:
                return m["key"]
        return ""

    def set_modes(self, modes, wanted_key=""):
        self.modes = modes
        self.cb_mode["values"] = [mode_label(m) for m in modes]
        md = None
        for m in modes:
            if m["key"] == wanted_key:
                md = m
        md = md or default_mode(modes)
        self.mode.set(mode_label(md) if md else "")
        self.refresh_fps()

    def refresh_fps(self):
        ch = fps_choices(self.current_mode())
        self.cb_fps["values"] = ch
        if self.fps.get() not in ch:
            self.fps.set("30" if "30" in ch else ch[0])

    def on_enable(self):
        self.app.save()
        self.app.restart_preview(self)

    def set_controls_state(self, recording):
        st = "disabled" if recording else "normal"
        for w in (self.e_label,):
            w.configure(state=st)
        for w in (self.cb_dev, self.cb_mode, self.cb_fps):
            w.configure(state="disabled" if recording else "readonly")

    def stop_preview(self, wait=False):
        if self.preview:
            self.preview.stop(wait=wait)
            self.preview = None

    def show_image(self, data):
        if not HAVE_PIL or not data:
            return
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
            bw, bh = self.box_size
            img.thumbnail((max(80, bw - 4), max(45, bh - 4)))
            self.photo = ImageTk.PhotoImage(img)
            self.canvas.configure(image=self.photo, text="")
        except Exception:
            pass

    def clear_image(self, text="sem imagem"):
        self.photo = None
        self.canvas.configure(image="", text=text)


class App:
    def __init__(self, root):
        self.root = root
        self.cfg = load_config()
        self.q = queue.Queue()
        self.ffmpeg = None
        self.ffprobe = None
        self.caps = {}
        self.videos, self.audios = [], []
        self.dev_by_display = {}
        self.audio_by_display = {}
        self.controls_cache = {}
        self.rec_proc = None
        self.rec_start = 0.0
        self.rec_session = None
        self.rec_cams = []
        self.rec_preview_dir = None
        self.rec_err = []
        self.rec_drops = 0
        self.rec_sizes = {}
        self.stopping = False
        self.busy = False
        self.compacting = False
        self.cpu = CpuMeter()
        self.cpu_samples = []
        self.rec_enc = "original"

        root.title(f"{APP_NAME} {APP_VERSION}")
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.build_ui()
        self.log("Iniciando… procurando FFmpeg e câmeras.")
        threading.Thread(target=self.init_backend, daemon=True).start()
        root.after(100, self.tick)

    # ------------------------------------------------------------------ UI --
    def build_ui(self):
        style = ttk.Style()
        try:
            style.theme_use("vista" if IS_WIN else "clam")
        except Exception:
            pass
        style.configure("Rec.TButton", font=("Segoe UI", 12, "bold"), padding=8)
        style.configure("Big.TLabel", font=("Segoe UI", 16, "bold"))

        outer = ttk.Frame(self.root, padding=8)
        outer.pack(fill="both", expand=True)

        # Linha 1: ambiente / microfone / pasta
        r1 = ttk.Frame(outer)
        r1.pack(fill="x")
        ttk.Label(r1, text="Ambiente (ajustes de imagem):").pack(side="left")
        self.v_profile = tk.StringVar(value=self.cfg.get("current_profile", ""))
        self.cb_profile = ttk.Combobox(r1, textvariable=self.v_profile, state="readonly", width=22)
        self.cb_profile.pack(side="left", padx=4)
        self.cb_profile.bind("<<ComboboxSelected>>", lambda e: self.apply_profile(self.v_profile.get()))
        ttk.Button(r1, text="Salvar ambiente…", command=self.save_profile).pack(side="left")
        ttk.Button(r1, text="Excluir", command=self.delete_profile).pack(side="left", padx=(4, 16))
        ttk.Label(r1, text="Microfone:").pack(side="left")
        self.v_audio = tk.StringVar()
        self.cb_audio = ttk.Combobox(r1, textvariable=self.v_audio, state="readonly", width=34)
        self.cb_audio.pack(side="left", padx=4)
        self.cb_audio.bind("<<ComboboxSelected>>", lambda e: self.on_audio_selected())

        r2 = ttk.Frame(outer)
        r2.pack(fill="x", pady=(6, 0))
        ttk.Label(r2, text="Salvar em:").pack(side="left")
        self.v_outdir = tk.StringVar(value=self.cfg["output_dir"])
        ttk.Entry(r2, textvariable=self.v_outdir, width=48).pack(side="left", padx=4)
        ttk.Button(r2, text="Escolher…", command=self.choose_outdir).pack(side="left")
        ttk.Button(r2, text="Abrir pasta", command=self.open_outdir).pack(side="left", padx=4)
        self.v_disk = tk.StringVar()
        ttk.Label(r2, textvariable=self.v_disk, foreground="#555").pack(side="left", padx=10)

        r3 = ttk.Frame(outer)
        r3.pack(fill="x", pady=(6, 0))
        ttk.Label(r3, text="Dividir arquivos:").pack(side="left")
        self.v_split = tk.StringVar(value=self.cfg.get("split_mode", "minutes"))
        self.v_split_min = tk.StringVar(value=str(self.cfg.get("split_minutes", 10)))
        self.v_split_mb = tk.StringVar(value=str(self.cfg.get("split_mb", 4000)))
        ttk.Radiobutton(r3, text="não dividir", value="none", variable=self.v_split,
                        command=self.save).pack(side="left", padx=4)
        ttk.Radiobutton(r3, text="a cada", value="minutes", variable=self.v_split,
                        command=self.save).pack(side="left", padx=(8, 0))
        ttk.Spinbox(r3, from_=1, to=600, textvariable=self.v_split_min, width=5,
                    command=self.save).pack(side="left", padx=2)
        ttk.Label(r3, text="minutos").pack(side="left")
        ttk.Radiobutton(r3, text="a cada", value="mb", variable=self.v_split,
                        command=self.save).pack(side="left", padx=(12, 0))
        ttk.Spinbox(r3, from_=100, to=100000, increment=500, textvariable=self.v_split_mb, width=7,
                    command=self.save).pack(side="left", padx=2)
        ttk.Label(r3, text="MB (aproximado)").pack(side="left")
        self.v_prevrec = tk.BooleanVar(value=self.cfg.get("preview_while_recording", False))
        ttk.Checkbutton(r3, text="Ver imagem durante a gravação (usa mais processador)",
                        variable=self.v_prevrec, command=self.save).pack(side="left", padx=16)

        r4 = ttk.Frame(outer)
        r4.pack(fill="x", pady=(6, 0))
        ttk.Label(r4, text="Áudio:").pack(side="left")
        self.v_audio_mode = tk.StringVar(value=self.cfg.get("audio_mode", "video"))
        for val, txt in (("video", "junto em cada vídeo"), ("mp3", "arquivo MP3 separado"),
                         ("both", "os dois")):
            ttk.Radiobutton(r4, text=txt, value=val, variable=self.v_audio_mode,
                            command=self.save).pack(side="left", padx=4)
        self.v_autocomp = tk.BooleanVar(value=self.cfg.get("auto_compact", False))
        self.v_compdel = tk.BooleanVar(value=self.cfg.get("compact_delete", False))
        ttk.Checkbutton(r4, text="Compactar em MP4 ao terminar (só no modo Original)", variable=self.v_autocomp,
                        command=self.save).pack(side="left", padx=(24, 4))
        ttk.Checkbutton(r4, text="e apagar os MKV (após conferir o MP4)", variable=self.v_compdel,
                        command=self.save).pack(side="left")

        r5 = ttk.Frame(outer)
        r5.pack(fill="x", pady=(6, 0))
        ttk.Label(r5, text="Gravar como:").pack(side="left")
        self.v_enc = tk.StringVar()
        enc_cfg = self.cfg.get("enc_mode", "original")
        self.v_enc.set(dict(ENC_MODES).get(enc_cfg, ENC_MODES[0][1]))
        self.cb_enc = ttk.Combobox(r5, textvariable=self.v_enc, state="readonly", width=66,
                                   values=[t for _, t in ENC_MODES])
        self.cb_enc.pack(side="left", padx=4)
        self.cb_enc.bind("<<ComboboxSelected>>", lambda e: self.on_enc_selected())
        self.v_cpu = tk.StringVar(value="")
        ttk.Label(r5, textvariable=self.v_cpu, foreground="#555").pack(side="left", padx=12)

        # Controles de gravacao
        rc = ttk.Frame(outer)
        rc.pack(fill="x", pady=8)
        self.b_rec = ttk.Button(rc, text="●  INICIAR GRAVAÇÃO", style="Rec.TButton", command=self.toggle_record)
        self.b_rec.pack(side="left")
        self.v_timer = tk.StringVar(value="00:00:00")
        self.l_timer = ttk.Label(rc, textvariable=self.v_timer, style="Big.TLabel")
        self.l_timer.pack(side="left", padx=(16, 4))
        self.v_recstate = tk.StringVar(value="")
        self.l_recstate = ttk.Label(rc, textvariable=self.v_recstate, style="Big.TLabel")
        self.l_recstate.pack(side="left", padx=(4, 8))
        self.v_status = tk.StringVar(value="")
        self.l_status = ttk.Label(rc, textvariable=self.v_status)
        self.l_status.pack(side="left", padx=8)
        ttk.Button(rc, text="Compactar sessão (MP4)…", command=self.compact_dialog).pack(side="right")
        self.b_refresh = ttk.Button(rc, text="Atualizar câmeras", command=self.refresh_devices)
        self.b_refresh.pack(side="right", padx=4)
        self.pb = ttk.Progressbar(rc, length=140, mode="determinate")

        # Log
        lf = ttk.Frame(outer)
        lf.pack(side="bottom", fill="x")
        self.txt = tk.Text(lf, height=3, font=("Consolas", 9), wrap="word", state="disabled")
        sb = ttk.Scrollbar(lf, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.pack(side="left", fill="x", expand=True)
        sb.pack(side="right", fill="y")
        # Grade 2x2 de cameras
        grid = ttk.Frame(outer)
        grid.pack(fill="both", expand=True)
        self.slots = []
        for i in range(MAX_CAMS):
            s = Slot(self, i, grid)
            s.frame.grid(row=i // 2, column=i % 2, padx=4, pady=4, sticky="nsew")
            self.slots.append(s)
        for k in (0, 1):
            grid.columnconfigure(k, weight=1, uniform="col")
            grid.rowconfigure(k, weight=1, uniform="row")

        self.set_busy(True)

    def set_busy(self, busy):
        self.busy = busy
        st = "disabled" if busy else "normal"
        self.b_rec.configure(state=st)
        self.b_refresh.configure(state=st)

    def log(self, msg):
        file_log(msg)
        self.q.put(("log", msg))

    def _append_log(self, msg):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.txt.configure(state="normal")
        self.txt.insert("end", f"[{ts}] {msg}\n")
        self.txt.see("end")
        self.txt.configure(state="disabled")

    # -------------------------------------------------------------- backend --
    def init_backend(self, refresh=False):
        if not self.ffmpeg:
            self.ffmpeg = find_ffmpeg()
            if not self.ffmpeg:
                self.q.put(("fatal", "FFmpeg não encontrado.\n\nReinstale o Gravador Multicâmera pelo "
                                     "instalador oficial (ele já inclui o FFmpeg) ou coloque o ffmpeg.exe "
                                     "na pasta \"ffmpeg\\bin\" ao lado do programa."))
                return
            self.ffprobe = find_ffprobe(self.ffmpeg)
            self.caps = detect_caps(self.ffmpeg)
            self.log(f"FFmpeg: {self.ffmpeg}")
            if not self.caps.get("wallclock") and not FAKE:
                self.log("Aviso: FFmpeg antigo (sem relógio comum entre câmeras). Recomendo atualizar.")
        videos, audios = list_devices(self.ffmpeg)
        cache = self.cfg.setdefault("modes_cache", {})
        for d in videos:
            if refresh or d["alt"] not in cache or not cache[d["alt"]]:
                self.log(f"Lendo resoluções de: {d['name']} (ID {short_id(d['alt'])})")
                cache[d["alt"]] = list_video_modes(self.ffmpeg, d["alt"])
        self.q.put(("devices", (videos, audios)))

    def enc_mode(self):
        lbl = self.v_enc.get()
        for k, t in ENC_MODES:
            if t == lbl:
                return k
        return "original"

    def on_enc_selected(self):
        enc = self.enc_mode()
        if enc != "original" and self.caps and not self.caps.get("qsv") and not FAKE:
            messagebox.showwarning(APP_NAME, "Este FFmpeg não tem o compressor Intel QSV (h264_qsv).")
            self.v_enc.set(ENC_MODES[0][1])
            enc = "original"
        if enc == "qsv_gpu" and self.caps and not self.caps.get("mjpeg_qsv") and not FAKE:
            messagebox.showwarning(APP_NAME, "Este FFmpeg não tem o decodificador Intel (mjpeg_qsv).")
            self.v_enc.set(ENC_MODES[1][1])
        self.save()
        for s in self.slots:
            self.update_slot_status(s)

    def refresh_devices(self):
        if self.rec_proc:
            return
        self.set_busy(True)
        for s in self.slots:
            s.stop_preview()
            s.clear_image("procurando…")
        self.controls_cache.clear()
        self.log("Procurando câmeras novamente…")
        threading.Thread(target=self.init_backend, kwargs={"refresh": True}, daemon=True).start()

    def on_devices(self, videos, audios):
        self.videos, self.audios = videos, audios
        self.dev_by_display = {}
        for d in videos:
            disp = f"{d['name']}  ·  ID {short_id(d['alt'])}"
            self.dev_by_display[disp] = d
        self.audio_by_display = {}
        for d in audios:
            self.audio_by_display[d["name"]] = d
        names = list(self.dev_by_display.keys())
        for s in self.slots:
            s.cb_dev["values"] = ["(nenhuma)"] + names
        self.cb_audio["values"] = ["(sem áudio)"] + list(self.audio_by_display.keys())

        # microfone
        sel = None
        for d in audios:
            if d["alt"] == self.cfg.get("audio_alt"):
                sel = d
        if not sel:
            for d in audios:
                if d["name"] == self.cfg.get("audio_name"):
                    sel = d
        if not sel:
            for d in audios:
                if "wireless" in d["name"].lower():
                    sel = d
        if not sel and audios:
            sel = audios[0]
        self.v_audio.set(sel["name"] if sel else "(sem áudio)")
        self.on_audio_selected()

        self.assign_slots()
        self.log(f"{len(videos)} câmera(s) e {len(audios)} entrada(s) de áudio encontradas.")
        prof = self.cfg.get("current_profile")
        self.cb_profile["values"] = sorted(self.cfg.get("profiles", {}).keys())
        if prof and prof in self.cfg.get("profiles", {}):
            self.apply_profile(prof, quiet=True)
        self.set_busy(False)
        for s in self.slots:
            self.restart_preview(s)
        self.save()

    def assign_slots(self):
        by_alt = {d["alt"]: d for d in self.videos}
        used = set()
        for i, s in enumerate(self.slots):
            c = self.cfg["slots"][i]
            s.alt = ""
            s.warning = ""
            if c.get("alt") in by_alt and c["alt"] not in used:
                s.alt = c["alt"]
                used.add(s.alt)
        first_run = not any(c.get("alt") for c in self.cfg["slots"])
        for i, s in enumerate(self.slots):
            c = self.cfg["slots"][i]
            if s.alt or not c.get("enabled"):
                continue
            cand = None
            if c.get("name"):
                cand = next((d for d in self.videos if d["name"] == c["name"] and d["alt"] not in used), None)
                if cand:
                    s.warning = "Mudou de porta USB? Confira pela imagem."
            elif first_run:
                cand = next((d for d in self.videos if d["alt"] not in used), None)
            if cand:
                s.alt = cand["alt"]
                used.add(s.alt)
            elif c.get("alt"):
                s.warning = "Câmera não encontrada."
        for i, s in enumerate(self.slots):
            self.update_slot_device(s, self.cfg["slots"][i].get("mode", ""))

    def dev_for_alt(self, alt):
        return next((d for d in self.videos if d["alt"] == alt), None)

    def update_slot_device(self, s, wanted_mode=""):
        d = self.dev_for_alt(s.alt)
        if d:
            s.device.set(f"{d['name']}  ·  ID {short_id(d['alt'])}")
            s.set_modes(self.cfg["modes_cache"].get(d["alt"], []), wanted_mode)
        else:
            s.device.set("(nenhuma)")
            s.set_modes([], "")
        self.update_slot_status(s)

    def update_slot_status(self, s):
        if s.warning:
            s.status.set("⚠ " + s.warning)
            s.l_status.configure(foreground="#b26a00")
            return
        md = s.current_mode()
        if s.alt and not s.modes:
            s.status.set("⚠ Não li as resoluções: feche o OBS/outros apps e clique em \"Atualizar câmeras\".")
            s.l_status.configure(foreground="#b26a00")
            return
        if s.alt and md:
            mbps = self.bitrate_for(s)
            gbh = mbps * 3600 / 8 / 1024
            s.status.set(f"≈ {gbh:.0f} GB por hora")
        else:
            s.status.set("")
        s.l_status.configure(foreground="#555")

    def bitrate_for(self, s):
        md = s.current_mode()
        enc = self.enc_mode()
        key = f"{s.alt}|{md['key'] if md else ''}|{s.fps.get()}" + ("" if enc == "original" else f"|{enc}")
        return float(self.cfg.get("bitrates", {}).get(key) or estimate_mbps(md, s.fps.get() or 30, enc))

    def on_device_selected(self, s):
        disp = s.device.get()
        d = self.dev_by_display.get(disp)
        new_alt = d["alt"] if d else ""
        old_alt = s.alt
        if new_alt:
            for o in self.slots:
                if o is not s and o.alt == new_alt:
                    o.stop_preview()
                    o.alt = old_alt
                    o.warning = ""
                    self.update_slot_device(o)
                    self.log(f"Câmeras trocadas entre os quadros {s.idx + 1} e {o.idx + 1}.")
                    self.root.after(600, lambda o=o: self.restart_preview(o))
        s.stop_preview()
        s.alt = new_alt
        s.warning = ""
        if new_alt and not s.enabled.get():
            s.enabled.set(True)
        self.update_slot_device(s)
        self.save()
        self.root.after(400, lambda: self.restart_preview(s))

    def on_mode_selected(self, s):
        s.refresh_fps()
        self.update_slot_status(s)
        self.save()
        s.stop_preview()
        self.root.after(300, lambda: self.restart_preview(s))

    def on_audio_selected(self):
        d = self.audio_by_display.get(self.v_audio.get())
        self.cfg["audio_alt"] = d["alt"] if d else ""
        self.cfg["audio_name"] = d["name"] if d else ""
        self.save()

    def restart_preview(self, s, attempt=0):
        s.stop_preview()
        if self.rec_proc or self.busy:
            return
        md = s.current_mode()
        if not (s.enabled.get() and s.alt and md and self.ffmpeg):
            s.clear_image("desativada" if not s.enabled.get() else "sem câmera")
            return
        # tentativa 0: modo pequeno; 1: mesmo modo da gravacao; 2: padrao da camera
        pmd = preview_mode(s.modes, md) if attempt == 0 else md
        fps = pick_fps(pmd, 30)
        cam = {"alt": s.alt, "label": s.label.get()}
        cmd = build_preview_cmd(self.ffmpeg, cam, self.caps, pmd, fps, plain=(attempt >= 2))
        file_log(f"preview {s.label.get()} tentativa {attempt + 1}: " + subprocess.list2cmdline(cmd))
        s.clear_image("abrindo câmera…")
        s.shown_seq = -1
        s.preview_attempt = attempt

        def on_err(msg, s=s, attempt=attempt):
            self.q.put(("preview_err", (s.idx, msg, attempt)))
        s.preview = PreviewStream(cmd, on_err)

    # --------------------------------------------------------- ajustes img --
    def controls_for(self, s):
        if not s.alt:
            return None
        c = self.controls_cache.get(s.alt)
        if c is None:
            c = CameraControls(s.alt)
            self.controls_cache[s.alt] = c
        return c

    def open_windows_panel(self, s):
        c = self.controls_for(s)
        if not c or not c.ok:
            messagebox.showinfo(APP_NAME, (c.error if c else "Escolha uma câmera primeiro."))
            return
        try:
            c.open_windows_panel(f"{s.label.get()} — ajustes")
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Não foi possível abrir o painel: {e}")

    def open_adjust(self, s):
        c = self.controls_for(s)
        if not c or not c.ok:
            messagebox.showinfo(APP_NAME, (c.error if c else "Escolha uma câmera primeiro."))
            return
        props = c.describe()
        if not props:
            messagebox.showinfo(APP_NAME, "Esta câmera não informou nenhum ajuste.")
            return
        win = tk.Toplevel(self.root)
        win.title(f"Ajustar imagem — {s.label.get()}")
        win.transient(self.root)
        frm = ttk.Frame(win, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="As mudanças aparecem na imagem na hora. "
                            "Use \"Salvar ambiente…\" na janela principal para guardar.",
                  foreground="#555").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
        rows = []
        for r, p in enumerate(props, start=1):
            ttk.Label(frm, text=p["name"]).grid(row=r, column=0, sticky="w", padx=(0, 8))
            var = tk.IntVar(value=p["value"])
            auto = tk.BooleanVar(value=bool(p["flags"] & FLAG_AUTO))
            val_lbl = ttk.Label(frm, text=str(p["value"]), width=6)

            def changed(_=None, p=p, var=var, auto=auto, val_lbl=val_lbl):
                v = int(round(float(var.get()) / p["step"]) * p["step"])
                val_lbl.configure(text=str(v))
                c.set(p["key"], v, auto.get())

            sc = tk.Scale(frm, from_=p["min"], to=p["max"], resolution=p["step"], orient="horizontal",
                          variable=var, showvalue=False, length=300, command=changed)
            sc.grid(row=r, column=1, sticky="ew")
            val_lbl.grid(row=r, column=2)
            if p["caps"] & FLAG_AUTO:
                def toggle(p=p, var=var, auto=auto, sc=sc):
                    sc.configure(state="disabled" if auto.get() else "normal")
                    c.set(p["key"], var.get(), auto.get())
                ttk.Checkbutton(frm, text="Automático", variable=auto, command=toggle).grid(row=r, column=3, padx=6)
                if auto.get():
                    sc.configure(state="disabled")
            rows.append((p, var, auto, sc, val_lbl))

        def defaults():
            for p, var, auto, sc, val_lbl in rows:
                is_auto = bool(p["caps"] & FLAG_AUTO) and p["key"] in ("pa:7", "cc:4", "cc:6")
                auto.set(is_auto)
                var.set(p["default"])
                val_lbl.configure(text=str(p["default"]))
                sc.configure(state="disabled" if is_auto else "normal")
                c.set(p["key"], p["default"], is_auto)

        b = ttk.Frame(frm)
        b.grid(row=len(props) + 1, column=0, columnspan=4, sticky="ew", pady=(10, 0))
        ttk.Button(b, text="Valores de fábrica", command=defaults).pack(side="left")
        ttk.Button(b, text="Painel do Windows (mais opções)",
                   command=lambda: self.open_windows_panel(s)).pack(side="left", padx=6)
        ttk.Button(b, text="Fechar", command=win.destroy).pack(side="right")
        frm.columnconfigure(1, weight=1)

    def save_profile(self):
        cur = self.v_profile.get()
        name = simpledialog.askstring(APP_NAME, "Nome do ambiente (ex.: Escritório - manhã):",
                                      initialvalue=cur, parent=self.root)
        if not name:
            return
        name = name.strip()
        data = {}
        for s in self.slots:
            if not (s.enabled.get() and s.alt):
                continue
            c = self.controls_for(s)
            if c and c.ok:
                data[s.label.get()] = c.snapshot()
        if not data:
            messagebox.showwarning(APP_NAME, "Nenhuma câmera com ajustes disponíveis para salvar.")
            return
        self.cfg.setdefault("profiles", {})[name] = data
        self.cfg["current_profile"] = name
        self.cb_profile["values"] = sorted(self.cfg["profiles"].keys())
        self.v_profile.set(name)
        self.save()
        self.log(f"Ambiente \"{name}\" salvo ({', '.join(data.keys())}).")

    def apply_profile(self, name, quiet=False):
        prof = self.cfg.get("profiles", {}).get(name)
        if not prof:
            return
        applied = []
        for s in self.slots:
            vals = prof.get(s.label.get())
            if not (vals and s.alt):
                continue
            c = self.controls_for(s)
            if c and c.ok and c.apply(vals):
                applied.append(s.label.get())
        self.cfg["current_profile"] = name
        self.save()
        self.log(f"Ambiente \"{name}\" aplicado em: {', '.join(applied) or 'nenhuma câmera'}.")
        if not applied and not quiet:
            messagebox.showinfo(APP_NAME, "Nenhuma câmera deste ambiente está conectada com o mesmo nome.")

    def delete_profile(self):
        name = self.v_profile.get()
        if name and messagebox.askyesno(APP_NAME, f"Excluir o ambiente \"{name}\"?"):
            self.cfg.get("profiles", {}).pop(name, None)
            self.cfg["current_profile"] = ""
            self.v_profile.set("")
            self.cb_profile["values"] = sorted(self.cfg.get("profiles", {}).keys())
            self.save()

    # ------------------------------------------------------------ gravacao --
    def toggle_record(self):
        if self.rec_proc:
            self.stop_record()
        else:
            self.start_record()

    def start_record(self):
        if self.busy or self.stopping:
            return
        cams = []
        labels = set()
        for s in self.slots:
            if not s.enabled.get():
                continue
            md = s.current_mode()
            if not s.alt:
                continue
            if not md:
                messagebox.showwarning(APP_NAME, f"\"{s.label.get()}\": resolução não definida. Feche outros "
                                                 "programas que usem a câmera e clique em \"Atualizar câmeras\".")
                return
            lbl = safe_name(s.label.get())
            if lbl.lower() in labels:
                messagebox.showwarning(APP_NAME, f"Duas câmeras com o mesmo nome: \"{lbl}\". Use nomes diferentes.")
                return
            labels.add(lbl.lower())
            fps = int(float(s.fps.get() or 30))
            split = None
            mode = self.v_split.get()
            try:
                if mode == "minutes":
                    split = max(1, int(float(self.v_split_min.get()))) * 60
                elif mode == "mb":
                    mb = max(50, float(self.v_split_mb.get()))
                    split = max(30, int(mb * 8 / self.bitrate_for(s)))
            except ValueError:
                messagebox.showwarning(APP_NAME, "Valor inválido em \"Dividir arquivos\".")
                return
            cams.append({"slot": s, "label": lbl, "alt": s.alt, "md": md, "fps": fps, "split_secs": split,
                         "name": self.dev_for_alt(s.alt)["name"],
                         "cpu_decode": bool(self.cfg.get("cpu_decode", {}).get(s.alt))})
        if not cams:
            messagebox.showwarning(APP_NAME, "Nenhuma câmera marcada como \"Usar\".")
            return
        audio_alt = self.cfg.get("audio_alt", "")
        if not audio_alt and not messagebox.askyesno(APP_NAME, "Nenhum microfone escolhido. Gravar sem áudio?"):
            return
        outdir = Path(self.v_outdir.get().strip() or self.cfg["output_dir"])
        fs = filesystem_of(outdir)
        if fs.upper().startswith("FAT"):
            big = [c for c in cams if not c["split_secs"]
                   or c["split_secs"] * self.bitrate_for(c["slot"]) / 8 > 3800]
            if big:
                messagebox.showwarning(APP_NAME, f"O disco de destino está formatado em {fs}, que não aceita "
                                       "arquivos maiores que 4 GB. Escolha \"a cada 3500 MB\" em Dividir arquivos, "
                                       "ou formate o disco em exFAT/NTFS.")
                return
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %Hh%Mm%Ss")
        session = outdir / stamp
        # Teste do disco antes de abrir as câmeras: cria a pasta e grava 8 MB de verdade.
        # Tudo numa thread com prazo: se o disco externo estiver travado, a janela não congela.
        def _probe():
            session.mkdir(parents=True, exist_ok=False)
            t0 = time.time()
            tf = session / ".teste-disco.tmp"
            with open(tf, "wb") as fh:
                blk = os.urandom(1024 * 1024)
                for _ in range(8):
                    fh.write(blk)
                fh.flush()
                os.fsync(fh.fileno())
            dt = time.time() - t0
            tf.unlink()
            return dt
        try:
            done, dt = run_with_timeout(_probe, 10)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Não foi possível gravar no disco de destino:\n{session}\n\n{e}\n\n"
                                           "Confira se o HD externo está conectado e com espaço livre.")
            return
        if not done:
            file_log(f"disco nao respondeu em 10 s ao testar {session}")
            messagebox.showerror(APP_NAME, "O disco de destino não respondeu em 10 segundos.\n\n"
                                           f"{outdir}\n\nO HD externo pode estar desligando sozinho (economia de "
                                           "energia), com mau contato no cabo/porta USB ou com defeito. A gravação "
                                           "não foi iniciada para não travar o computador.")
            return
        need = sum(self.bitrate_for(c["slot"]) for c in cams) / 8  # MB/s
        speed = 8 / max(dt, 1e-3)
        file_log(f"teste de disco: 8 MB em {dt:.2f} s ({speed:.0f} MB/s); gravação precisa de ~{need:.1f} MB/s")
        if speed < need * 1.5 and not messagebox.askyesno(
                APP_NAME, f"O disco de destino está lento agora: gravou {speed:.0f} MB/s no teste, e esta gravação "
                          f"precisa de cerca de {need:.0f} MB/s.\n\nGravar mesmo assim?"):
            return

        for c in cams:
            self.cfg["known"][c["alt"]] = c["label"]
        self.save()
        info = {"inicio": datetime.datetime.now().isoformat(timespec="seconds"),
                "microfone": self.cfg.get("audio_name", ""),
                "formato_gravacao": self.enc_mode(),
                "audio": {"video": "em cada vídeo", "mp3": "arquivo separado", "both": "vídeo + arquivo separado"}
                .get(self.v_audio_mode.get(), ""),
                "cameras": [{"nome_arquivo": c["label"], "modelo": c["name"], "id": short_id(c["alt"]),
                             "resolucao": f"{c['md']['w']}x{c['md']['h']}", "fps": c["fps"],
                             "formato": c["md"]["codec"], "dividir_a_cada_s": c["split_secs"]} for c in cams]}
        try:
            run_with_timeout(lambda: (session / "sessao.json").write_text(
                json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"), 5)
        except Exception:
            pass

        self.rec_preview_dir = None
        if self.v_prevrec.get():
            self.rec_preview_dir = config_dir() / "preview"
            self.rec_preview_dir.mkdir(exist_ok=True)
            for f in self.rec_preview_dir.glob("*.jpg"):
                try:
                    f.unlink()
                except OSError:
                    pass
        self.rec_enc = self.enc_mode()
        cmd = build_record_cmd(self.ffmpeg, cams, audio_alt, session, self.caps, self.rec_preview_dir,
                               audio_mode=self.v_audio_mode.get(), enc=self.rec_enc)
        # Planos B, tentados em ordem se o FFmpeg falhar logo no inicio (a gravacao e o que importa):
        # 1) mesmo modo sem a imagem durante a gravacao; 2) se era "tudo na placa", o modo QSV comum.
        am = self.v_audio_mode.get()
        self.rec_fallbacks = []
        if self.rec_preview_dir:
            self.rec_fallbacks.append((build_record_cmd(self.ffmpeg, cams, audio_alt, session, self.caps, None,
                                                        audio_mode=am, enc=self.rec_enc),
                                       None, self.rec_enc, "sem a imagem durante a gravação"))
        if self.rec_enc == "qsv_gpu":
            if self.rec_preview_dir:
                self.rec_fallbacks.append((build_record_cmd(self.ffmpeg, cams, audio_alt, session, self.caps,
                                                            self.rec_preview_dir, audio_mode=am, enc="qsv"),
                                           self.rec_preview_dir, "qsv", "no modo QSV (processador decodifica)"))
            self.rec_fallbacks.append((build_record_cmd(self.ffmpeg, cams, audio_alt, session, self.caps, None,
                                                        audio_mode=am, enc="qsv"),
                                       None, "qsv", "no modo QSV, sem a imagem durante a gravação"))
        self.rec_cams = cams
        self.rec_session = session
        self.set_busy(True)
        self.v_status.set("Liberando câmeras…")
        for s in self.slots:
            if s.preview:
                s.preview.stopped = True
                s.preview._kill()
        for s in self.slots:
            s.stop_preview(wait=True)
            s.clear_image("preparando…")
        self.root.after(700, lambda: self._launch_record(cmd))

    def _launch_record(self, cmd):
        self.rec_err = []
        self.rec_drops = 0
        self.rec_sizes = {}
        file_log("gravacao: " + subprocess.list2cmdline(cmd))
        try:
            self.rec_proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        except Exception as e:
            self.set_busy(False)
            messagebox.showerror(APP_NAME, f"Falha ao iniciar o FFmpeg: {e}")
            for s in self.slots:
                self.restart_preview(s)
            return
        self.rec_start = time.time()
        self.rec_ready = False
        self.cpu_samples = []
        self.rec_buf = {}            # entrada -> maior % do buffer de tempo real
        self.rec_buf_order = []      # ordem em que as entradas começaram a encher
        self.rec_last_t = -1.0
        self.rec_progress_at = time.time()
        self.rec_abort_reason = ""
        self.rec_killed = False
        self.rec_qsv_bad = set()
        self._buf_warned = set()
        self.disk_snap = {"sizes": {}, "at": time.time()}
        threading.Thread(target=self._disk_watch, args=(self.rec_proc, self.rec_session, list(self.rec_cams)),
                         daemon=True).start()
        self.v_recstate.set("PREPARANDO…")
        self.l_recstate.configure(foreground="#d07000")
        self.v_timer.set("--:--:--")
        self.v_status.set("Abrindo câmeras e microfone. Comece a falar só quando aparecer GRAVANDO.")
        threading.Thread(target=self._read_rec_err, args=(self.rec_proc,), daemon=True).start()
        self.busy = False
        self.b_rec.configure(state="normal", text="■  PARAR GRAVAÇÃO")
        self.b_refresh.configure(state="disabled")
        for s in self.slots:
            s.set_controls_state(True)
            on = any(c["slot"] is s for c in self.rec_cams)
            s.clear_image("preparando…" if on else "não usada nesta gravação")
        self.l_timer.configure(foreground="#c00000")
        self.log(f"Gravação iniciada: {self.rec_session}")
        self.log("Câmeras: " + ", ".join(f"{c['label']} ({c['md']['w']}x{c['md']['h']} {c['fps']}fps"
                                         + (f", partes de {c['split_secs'] // 60} min" if c['split_secs'] else "")
                                         + ")" for c in self.rec_cams))

    def _read_rec_err(self, proc):
        buf = b""
        while True:
            ch = proc.stderr.read(1)
            if not ch:
                break
            if ch in (b"\r", b"\n"):
                line = buf.decode("utf-8", errors="replace").strip()
                buf = b""
                if not line:
                    continue
                if line.startswith("frame=") or line.startswith("size="):
                    self.q.put(("rec_stats", line))
                else:
                    self.q.put(("rec_msg", line))
            else:
                buf += ch

    def _disk_watch(self, proc, session, cams):
        """Mede os arquivos da sessão em segundo plano. Se o HD externo travar, só esta thread fica
        presa; a janela continua respondendo e o vigia percebe que as medições pararam de chegar."""
        while True:
            sizes = {}
            for c in cams:
                total, parts = 0, 0
                for f in session.glob(f"{glob.escape(c['label'])}*.mkv"):
                    try:
                        total += f.stat().st_size
                        parts += 1
                    except OSError:
                        pass
                sizes[c["label"]] = (total, parts)
            if self.rec_proc is not proc and proc.poll() is not None:
                break
            self.disk_snap = {"sizes": sizes, "at": time.time()}
            if proc.poll() is not None:
                break
            time.sleep(1.0)

    def _auto_stop(self, reason):
        if self.stopping or not self.rec_proc:
            return
        self.rec_abort_reason = reason
        file_log("parada automatica: " + reason)
        self.log("⚠ " + reason)
        self.stop_record()
        self.stop_deadline = time.time() + 10

    def _watchdog(self, now):
        if not self.rec_ready or self.stopping:
            return
        el = now - self.rec_start
        cams = self.rec_cams

        def who(idx):
            if idx < len(cams):
                c = cams[idx]
                return f"{c['label']} ({c['name']}, {c['md']['w']}x{c['md']['h']} {c['fps']}fps)"
            return "o microfone"
        if now - self.disk_snap.get("at", now) > 10:
            self._auto_stop("O disco de destino parou de responder há mais de 10 segundos. A gravação foi "
                            "interrompida para não travar o computador. Verifique o cabo/porta USB do HD externo "
                            "e a economia de energia do Windows.")
            return
        full = [i for i, pc in self.rec_buf.items() if pc >= 85]
        if full:
            first = self.rec_buf_order[0] if self.rec_buf_order else full[0]
            self._auto_stop(f"A gravação travou: a fila de quadros encheu (primeiro em {who(first)}). "
                            "Ela foi interrompida antes de esgotar a memória.")
            self._blame(first)
            return
        if el > 15 and now - self.rec_progress_at > 12:
            first = self.rec_buf_order[0] if self.rec_buf_order else None
            self._auto_stop("A gravação parou de avançar há 12 segundos"
                            + (f" (a primeira entrada a encher foi {who(first)})" if first is not None else "")
                            + ". Ela foi interrompida para não travar o computador.")
            if first is not None:
                self._blame(first)

    def _blame(self, idx):
        """Se a câmera que travou estava sendo decodificada pela placa, nas próximas a decodificação dela
        passa para o processador (o resto continua na placa)."""
        if idx >= len(self.rec_cams) or self.rec_enc != "qsv_gpu":
            return
        c = self.rec_cams[idx]
        if c.get("cpu_decode") or c["md"]["codec"] != "mjpeg":
            return
        self.cfg.setdefault("cpu_decode", {})[c["alt"]] = True
        self.save()
        self.log(f"{c['label']}: nas próximas gravações a imagem dela será decodificada pelo processador "
                 "(a placa de vídeo não está dando conta do MJPEG desta câmera).")

    def stop_record(self):
        if not self.rec_proc or self.stopping:
            return
        self.stopping = True
        self.b_rec.configure(state="disabled", text="Finalizando arquivos…")
        try:
            self.rec_proc.stdin.write(b"q")
            self.rec_proc.stdin.flush()
        except Exception:
            pass
        self.stop_deadline = time.time() + 25

    def _session_sizes(self):
        """Tamanho final de cada câmera. Lê o disco com prazo; se o disco não responder, usa a última medição."""
        def _m():
            out = {}
            for c in self.rec_cams:
                out[c["label"]] = sum(f.stat().st_size
                                      for f in self.rec_session.glob(f"{glob.escape(c['label'])}*.mkv"))
            return out
        try:
            done, res = run_with_timeout(_m, 4)
        except Exception:
            done, res = False, None
        if done:
            return res
        return {k: v[0] for k, v in self.disk_snap.get("sizes", {}).items()}

    def _record_finished(self, code):
        sizes = self._session_sizes()
        written = sum(sizes.values())
        early_fail = (not self.stopping and code not in (0, None) and written < 1_000_000
                      and time.time() - self.rec_start < 60)
        if early_fail and getattr(self, "rec_fallbacks", None):
            cmd, pdir, enc, desc = self.rec_fallbacks.pop(0)
            file_log("falha no inicio; detalhes: " + " | ".join(self.rec_err[-6:]))
            self.log(f"A gravação não conseguiu iniciar desse jeito; tentando de novo {desc}.")
            self.rec_preview_dir = pdir
            self.rec_enc = enc
            self.rec_ready = False
            self.rec_proc = None
            def _clean(folder=self.rec_session):
                for f in folder.glob("*.mkv"):
                    try:
                        f.unlink()
                    except OSError:
                        pass
            run_with_timeout(_clean, 4)
            self.root.after(800, lambda: self._launch_record(cmd))
            return
        elapsed = time.time() - self.rec_start
        proc_err = "\n".join(self.rec_err[-8:])
        self.rec_proc = None
        was_stopping = self.stopping
        self.stopping = False
        self.l_timer.configure(foreground="")
        self.v_recstate.set("")
        self.rec_ready = False
        self.b_rec.configure(state="normal", text="●  INICIAR GRAVAÇÃO")
        self.b_refresh.configure(state="normal")
        for s in self.slots:
            s.set_controls_state(False)
        # aprende a taxa real de cada camera (para dividir por MB)
        total = 0
        for c in self.rec_cams:
            size = sizes.get(c["label"], 0)
            total += size
            if elapsed > 20 and size > 0:
                mbps = size * 8 / elapsed / 1e6
                key = f"{c['alt']}|{c['md']['key']}|{c['fps']}" + ("" if self.rec_enc == "original"
                                                                    else f"|{self.rec_enc}")
                self.cfg.setdefault("bitrates", {})[key] = round(mbps, 1)
        self.save()
        msg = f"Gravação encerrada ({fmt_time(elapsed)}, {human_size(total)}). Pasta: {self.rec_session}"
        if self.cpu_samples:
            mode_txt = dict(ENC_MODES).get(self.rec_enc, self.rec_enc).split(" — ")[0]
            msg += (f"\nModo {mode_txt}: processador médio {sum(self.cpu_samples) / len(self.cpu_samples):.0f}%, "
                    f"máximo {max(self.cpu_samples):.0f}%; taxa ≈ {total * 8 / max(1, elapsed) / 1e6:.0f} Mbps no total.")
        self.log(msg)
        if self.rec_drops:
            self.log(f"Atenção: {self.rec_drops} aviso(s) de quadros perdidos durante a gravação.")
        self.v_status.set(f"Salvo: {self.rec_session.name}")
        reason = getattr(self, "rec_abort_reason", "")
        if reason:
            self.rec_abort_reason = ""
            messagebox.showwarning(APP_NAME, reason + "\n\nO que foi gravado até aqui está salvo em:\n"
                                   f"{self.rec_session}\n\nDica: se aconteceu com uma câmera em 1080p, teste-a em "
                                   "720p ou ligue-a em outra porta USB (de preferência longe das outras câmeras).")
        elif not was_stopping or (code not in (0, None) and elapsed < 10):
            hint = ""
            low = proc_err.lower()
            if "could not run graph" in low or "i/o error" in low or "device already in use" in low:
                hint = ("\n\nProvável causa: uma câmera está aberta em outro programa (ex.: OBS, Teams) "
                        "ou duas câmeras estão na mesma porta/hub USB sem banda suficiente.")
            messagebox.showerror(APP_NAME, f"A gravação parou inesperadamente (código {code}).\n\n"
                                           f"{proc_err[-900:]}{hint}")
        for s in self.slots:
            s.clear_image()
            self.restart_preview(s)
        for s in self.slots:
            self.update_slot_status(s)
        if self.v_autocomp.get() and total > 0 and not self.compacting and self.rec_enc == "original":
            try:
                files = run_with_timeout(lambda: sorted(self.rec_session.glob("*.mkv")), 4)[1] or []
            except Exception:
                files = []
            if files:
                self.log("Compactação automática iniciada (pode levar um tempo; a gravação já está salva).")
                self.compacting = True
                self.pb.pack(side="right", padx=6)
                threading.Thread(target=self._compact, args=(files, self.rec_session / "MP4",
                                                             bool(self.v_compdel.get())), daemon=True).start()

    # ---------------------------------------------------------- compactar --
    def compact_dialog(self):
        if self.compacting:
            messagebox.showinfo(APP_NAME, "Já existe uma compactação em andamento.")
            return
        if self.rec_proc:
            if not messagebox.askyesno(APP_NAME, "Compactar durante uma gravação pode atrapalhar a gravação. Continuar?"):
                return
        folder = filedialog.askdirectory(title="Escolha a pasta da sessão",
                                         initialdir=self.v_outdir.get() or str(videos_dir()))
        if not folder:
            return
        files = sorted(Path(folder).glob("*.mkv"))
        if not files:
            messagebox.showinfo(APP_NAME, "Nenhum arquivo .mkv nessa pasta.")
            return
        delete = messagebox.askyesno(
            APP_NAME,
            f"{len(files)} arquivo(s) serão convertidos para MP4 (H.264) na subpasta \"MP4\".\n\n"
            "Depois de converter com sucesso, deseja APAGAR os arquivos .mkv originais?\n\n"
            "Sim = apagar originais   |   Não = manter os dois")
        self.compacting = True
        self.pb.pack(side="right", padx=6)
        threading.Thread(target=self._compact, args=(files, Path(folder) / "MP4", delete), daemon=True).start()

    def _duration(self, f):
        if not self.ffprobe:
            return 0.0
        out = run_capture([self.ffprobe, "-v", "error", "-show_entries", "format=duration",
                           "-of", "default=nw=1:nk=1", str(f)])
        try:
            return float(out.strip().splitlines()[-1])
        except Exception:
            return 0.0

    def _compact(self, files, outdir, delete):
        outdir.mkdir(exist_ok=True)
        use_qsv = self.caps.get("qsv", False)
        done = []
        for n, f in enumerate(files, start=1):
            dst = outdir / (f.stem + ".mp4")
            dur = self._duration(f)
            for attempt in (("qsv",) if use_qsv else ()) + ("x264",):
                if attempt == "qsv":
                    venc = ["-vf", "format=nv12", "-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "24"]
                else:
                    venc = ["-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22"]
                cmd = [self.ffmpeg, "-hide_banner", "-y", "-loglevel", "error", "-i", str(f), "-map", "0:v:0",
                       "-map", "0:a?", *venc, "-c:a", "copy", "-movflags", "+faststart",
                       "-progress", "pipe:1", "-nostats", str(dst)]
                self.q.put(("compact", (n, len(files), f.name, 0.0)))
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
                for raw in p.stdout:
                    line = raw.decode("ascii", errors="ignore").strip()
                    if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                        try:
                            t = int(line.split("=")[1]) / 1e6
                            self.q.put(("compact", (n, len(files), f.name, (t / dur) if dur else 0.0)))
                        except ValueError:
                            pass
                err = p.stderr.read().decode("utf-8", errors="replace")
                code = p.wait()
                if code == 0 and dst.exists() and dst.stat().st_size > 0:
                    d2 = self._duration(dst)
                    if dur and d2 and abs(d2 - dur) > 2.0:
                        self.log(f"Aviso: {dst.name} ficou com duração diferente ({d2:.0f}s x {dur:.0f}s); "
                                 "o original NÃO será apagado.")
                    else:
                        done.append(f)
                    self.log(f"Convertido ({'Intel QSV' if attempt == 'qsv' else 'x264'}): {dst.name}")
                    break
                self.log(f"Falha ao converter {f.name} com {attempt}: {err.strip()[-200:]}")
                if attempt == "qsv":
                    use_qsv = False  # nao tenta de novo nos proximos
        if delete:
            for f in done:
                try:
                    f.unlink()
                except OSError as e:
                    self.log(f"Não apagou {f.name}: {e}")
        self.q.put(("compact_done", (len(done), len(files), str(outdir))))

    # ----------------------------------------------------------- diversos --
    def choose_outdir(self):
        d = filedialog.askdirectory(initialdir=self.v_outdir.get() or str(videos_dir()))
        if d:
            self.v_outdir.set(d)
            self.save()

    def open_outdir(self):
        target = self.rec_session if (self.rec_session and self.rec_session.exists()) else Path(self.v_outdir.get())
        target.mkdir(parents=True, exist_ok=True)
        if IS_WIN:
            os.startfile(str(target))  # noqa
        else:
            subprocess.Popen(["xdg-open", str(target)])

    def save(self):
        self.cfg["output_dir"] = self.v_outdir.get().strip() or self.cfg["output_dir"]
        self.cfg["split_mode"] = self.v_split.get()
        try:
            self.cfg["split_minutes"] = int(float(self.v_split_min.get()))
            self.cfg["split_mb"] = int(float(self.v_split_mb.get()))
        except ValueError:
            pass
        self.cfg["preview_while_recording"] = bool(self.v_prevrec.get())
        self.cfg["audio_mode"] = self.v_audio_mode.get()
        self.cfg["enc_mode"] = self.enc_mode()
        self.cfg["auto_compact"] = bool(self.v_autocomp.get())
        self.cfg["compact_delete"] = bool(self.v_compdel.get())
        for i, s in enumerate(self.slots):
            c = self.cfg["slots"][i]
            c["enabled"] = bool(s.enabled.get())
            c["label"] = s.label.get().strip() or f"Camera {i + 1}"
            if s.alt:
                c["alt"] = s.alt
                d = self.dev_for_alt(s.alt)
                c["name"] = d["name"] if d else c.get("name", "")
            elif s.device.get() == "(nenhuma)" and not s.warning:
                c["alt"] = ""
                c["name"] = ""
            c["mode"] = s.mode_key() or c.get("mode", "")
            c["fps"] = s.fps.get()
        try:
            save_config(self.cfg)
        except Exception as e:  # pragma: no cover
            print("Falha ao salvar configuração:", e)

    def update_disk(self):
        if getattr(self, "_disk_busy", False):
            return  # a medição anterior ainda não voltou (disco lento/travado): não empilha outra
        self._disk_busy = True
        out = self.v_outdir.get()

        def _w():
            try:
                p = Path(out)
                while not p.exists() and p != p.parent:
                    p = p.parent
                free = shutil.disk_usage(str(p)).free
                self.q.put(("disk_free", free))
            except Exception:
                self.q.put(("disk_free", None))
        threading.Thread(target=_w, daemon=True).start()

    def _show_disk(self, free):
        self._disk_busy = False
        try:
            if free is None:
                self.v_disk.set("")
                return
            txt = f"Livre no disco: {human_size(free)}"
            rate = 0.0
            for s in self.slots:
                if s.enabled.get() and s.alt and s.current_mode():
                    rate += self.bitrate_for(s)
            if rate > 0:
                secs = free * 8 / (rate * 1e6)
                txt += f"  (≈ {secs / 3600:.1f} h com as câmeras marcadas)"
            self.v_disk.set(txt)
        except Exception:
            self.v_disk.set("")

    def on_close(self):
        if self.rec_proc:
            if not messagebox.askyesno(APP_NAME, "Há uma gravação em andamento. Parar e sair?"):
                return
            try:
                self.rec_proc.stdin.write(b"q")
                self.rec_proc.stdin.flush()
                self.rec_proc.wait(timeout=15)
            except Exception:
                force_kill(self.rec_proc)
        for s in self.slots:
            s.stop_preview()
        self.save()
        self.root.destroy()

    # --------------------------------------------------------------- loop --
    def tick(self):
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "log":
                    self._append_log(data)
                elif kind == "fatal":
                    self._append_log(data)
                    messagebox.showerror(APP_NAME, data)
                elif kind == "disk_free":
                    self._show_disk(data)
                elif kind == "devices":
                    self.on_devices(*data)
                elif kind == "preview_err":
                    idx, msg, attempt = data
                    s = self.slots[idx]
                    file_log(f"preview {s.label.get()} falhou (tentativa {attempt + 1}): {msg}")
                    if s.preview and not self.rec_proc and getattr(s, "preview_attempt", 0) == attempt:
                        s.preview = None
                        if attempt < 2:
                            self.root.after(700, lambda s=s, a=attempt + 1: self.restart_preview(s, a))
                        else:
                            s.clear_image("câmera não abriu")
                            low = msg.lower()
                            dica = (" Ela pode estar em uso por outro programa (ex.: OBS)."
                                    if ("could not run graph" in low or "in use" in low) else "")
                            self._append_log(f"{s.label.get()}: não abriu. FFmpeg disse: {msg[-220:]}.{dica}")
                elif kind == "rec_stats":
                    mt0 = re.search(r"time=\s*(\d+):(\d+):([\d.]+)", data)
                    if mt0 and self.rec_proc:
                        tv = int(mt0.group(1)) * 3600 + int(mt0.group(2)) * 60 + float(mt0.group(3))
                        if tv > self.rec_last_t + 0.05:
                            self.rec_last_t = tv
                            self.rec_progress_at = time.time()
                    if self.rec_proc and not self.rec_ready:
                        mt = re.search(r"time=\s*(\d+):(\d+):([\d.]+)", data)
                        if mt and (int(mt.group(1)) * 3600 + int(mt.group(2)) * 60 + float(mt.group(3))) >= 1.0 \
                                and self.rec_proc.poll() is None:
                            self.rec_ready = True
                            self.rec_start = time.time() - (int(mt.group(1)) * 3600 + int(mt.group(2)) * 60
                                                            + float(mt.group(3)))
                            self.v_recstate.set("● GRAVANDO")
                            self.l_recstate.configure(foreground="#c00000")
                            self.log("Tudo pronto: gravação sincronizada em andamento.")
                            for c in self.rec_cams:
                                if not self.rec_preview_dir:
                                    c["slot"].clear_image("● gravando")
                    m = re.search(r"speed=\s*([\d.]+)x", data)
                    if m:
                        sp = float(m.group(1))
                        el = time.time() - self.rec_start
                        if not self.rec_ready:
                            pass
                        elif sp < 0.95 and el > 15:
                            self.v_status.set(f"⚠ O computador não está acompanhando (velocidade {sp:.2f}x)")
                        else:
                            self.v_status.set(f"Gravando normalmente (velocidade {sp:.2f}x)")
                elif kind == "rec_msg":
                    file_log("ffmpeg: " + data)
                    self.rec_err.append(data)
                    self.rec_err = self.rec_err[-40:]
                    mb = re.search(r"\[in#(\d+)/dshow.*?\((\d+)% of size", data)
                    if mb and self.rec_proc:
                        idx, pc = int(mb.group(1)), int(mb.group(2))
                        if idx not in self.rec_buf_order:
                            self.rec_buf_order.append(idx)
                        self.rec_buf[idx] = max(pc, self.rec_buf.get(idx, 0))
                    mq = re.search(r"\[vist#(\d+):\d+/mjpeg .*dec:mjpeg_qsv", data)
                    if mq and self.rec_proc and int(mq.group(1)) not in self.rec_qsv_bad:
                        self.rec_qsv_bad.add(int(mq.group(1)))
                        self._blame(int(mq.group(1)))
                    if mb and "too full" in data and "dropped" not in data:
                        key = (int(mb.group(1)), int(mb.group(2)) // 25)
                        if int(mb.group(2)) >= 50 and key not in getattr(self, "_buf_warned", set()):
                            self._buf_warned = getattr(self, "_buf_warned", set()) | {key}
                            self._append_log(f"Aviso: fila de quadros enchendo ({mb.group(2)}%) na entrada "
                                             f"{mb.group(1)} — o computador/disco não está acompanhando.")
                    elif "real-time buffer" in data and "dropped" in data:
                        self.rec_drops += 1
                        if self.rec_drops in (1, 10, 100) or self.rec_drops % 500 == 0:
                            self._append_log(f"Aviso: buffer cheio, quadros perdidos ({self.rec_drops}). {data[-120:]}")
                    elif not any(k in data for k in ("Past duration", "Non-monotonic", "deprecated pixel format",
                                                     "Last message repeated")):
                        self._append_log("FFmpeg: " + data[-200:])
                elif kind == "compact":
                    n, tot, name, frac = data
                    self.pb["value"] = ((n - 1) + min(1.0, frac)) / tot * 100
                    self.v_status.set(f"Compactando {n}/{tot}: {name} ({frac * 100:.0f}%)")
                elif kind == "compact_done":
                    ok, tot, out = data
                    self.compacting = False
                    self.pb.pack_forget()
                    self.v_status.set(f"Compactação concluída: {ok}/{tot}")
                    messagebox.showinfo(APP_NAME, f"Compactação concluída: {ok} de {tot} arquivo(s).\n\n{out}")
        except queue.Empty:
            pass

        now = time.time()
        if now - getattr(self, "_last_cpu", 0) >= 1.0:
            self._last_cpu = now
            pc = self.cpu.percent()
            if pc is not None:
                self.v_cpu.set(f"Processador: {pc:.0f}%")
                if self.rec_proc and getattr(self, "rec_ready", False):
                    self.cpu_samples.append(pc)
        # pre-visualizacao
        if not self.rec_proc:
            for s in self.slots:
                p = s.preview
                if p and p.latest and p.seq != s.shown_seq:
                    s.shown_seq = p.seq
                    s.show_image(p.latest)
        # gravacao
        if self.rec_proc:
            el = now - self.rec_start
            if getattr(self, "rec_ready", False):
                self.v_timer.set(fmt_time(el))
            code = self.rec_proc.poll()
            if code is not None:
                self._record_finished(code)
            else:
                if self.stopping and not self.rec_killed and now > getattr(self, "stop_deadline", now + 1):
                    self.log("FFmpeg não respondeu; encerrando à força.")
                    self.rec_killed = True
                    self.kill_deadline = now + 10
                    force_kill(self.rec_proc)
                elif self.rec_killed and now > getattr(self, "kill_deadline", now + 1):
                    # processo preso no sistema (normalmente esperando o disco): solta a janela mesmo assim
                    self.log("O FFmpeg ficou preso no Windows (geralmente esperando o disco). A janela foi liberada; "
                             "se o HD externo não voltar, desconecte-o com segurança ou reinicie depois.")
                    self._record_finished(-9)
                    self.root.after(100, self.tick)
                    return
                else:
                    self._watchdog(now)
                self._update_rec_status(el)
        else:
            if int(now) % 5 == 0 and int(now) != getattr(self, "_last_disk", -1):
                self._last_disk = int(now)
                self.update_disk()
        self.root.after(100, self.tick)

    def _update_rec_status(self, el):
        last_check = getattr(self, "_last_size_check", 0)
        if time.time() - last_check < 1.0:
            return
        self._last_size_check = time.time()
        snap = self.disk_snap.get("sizes", {})
        for c in self.rec_cams:
            s = c["slot"]
            size, parts = snap.get(c["label"], (0, 0))
            prev = self.rec_sizes.get(c["label"], (0, time.time()))
            if size != prev[0]:
                self.rec_sizes[c["label"]] = (size, time.time())
                stalled = False
            else:
                stalled = el > 12 and time.time() - prev[1] > 10
            s.status.set(f"{'⚠ SEM DADOS! ' if stalled else '● '}{human_size(size)}"
                         + (f" · {parts} parte(s)" if parts > 1 else ""))
            s.l_status.configure(foreground="#c00000" if stalled else "#0a7a0a")
            if self.rec_preview_dir:
                idx = self.rec_cams.index(c)
                jp = self.rec_preview_dir / f"cam{idx}.jpg"
                try:
                    mt = jp.stat().st_mtime
                    if mt != getattr(s, "_prev_mt", None):
                        s._prev_mt = mt
                        s.show_image(jp.read_bytes())
                except OSError:
                    pass


def main():
    if IS_WIN:
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    for ico in (Path(getattr(sys, "_MEIPASS", "")) / "assets" / "icon.ico",
                Path(__file__).resolve().parent.parent / "assets" / "icon.ico"):
        try:
            if IS_WIN and ico.exists():
                root.iconbitmap(default=str(ico))
                break
        except Exception:
            pass
    if not HAVE_PIL:
        messagebox.showwarning(APP_NAME, "O pacote 'pillow' não está instalado: as imagens das câmeras "
                                         "não serão mostradas (pip install pillow).")
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = min(1500, int(sw * 0.95)), min(1000, int(sh * 0.90))
    root.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+10")
    root.minsize(900, 600)
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
