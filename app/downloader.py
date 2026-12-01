"""Envoltura de yt-dlp: arma las opciones por modo/calidad y reporta progreso."""

import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import DownloadCancelled

VIDEO_QUALITIES = {"best": None, "2160": 2160, "1080": 1080, "720": 720, "480": 480}
AUDIO_QUALITIES = {"320", "256", "192", "128"}
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

ProgressFn = Callable[[dict[str, Any]], None]


def ytdlp_version() -> str:
    return yt_dlp.version.__version__


def build_options(mode: str, quality: str, out_dir: Path) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "outtmpl": str(out_dir / "%(title).120B [%(id)s].%(ext)s"),
        # Los archivos terminan en Windows: nombres válidos ahí aunque el contenedor sea Linux.
        "windowsfilenames": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 4,
        "overwrites": False,
        "writethumbnail": True,
        "postprocessors": [],
    }
    # yt-dlp usa su propia lista de certificados (certifi) e ignora SSL_CERT_FILE;
    # con "no-certifi" usa la del sistema, que ya incluye los certificados extra.
    if os.environ.get("SSL_CERT_FILE"):
        opts["compat_opts"] = {"no-certifi"}
    if mode == "audio":
        kbps = quality if quality in AUDIO_QUALITIES else "320"
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] += [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": kbps},
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"},
            {"key": "EmbedThumbnail"},
        ]
    else:
        height = VIDEO_QUALITIES.get(quality)
        # Prioriza resolución y, a igual resolución, H.264 + AAC para que abra en cualquier reproductor.
        opts["format"] = "bv*+ba/b"
        opts["format_sort"] = [f"res:{height}" if height else "res", "vcodec:h264", "acodec:aac"]
        opts["merge_output_format"] = "mp4"
        opts["postprocessors"] += [
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"},
            {"key": "EmbedThumbnail"},
        ]
    return opts


def _collect_files(info: dict[str, Any]) -> list[str]:
    entries = info.get("entries") or [info]
    files: list[str] = []
    for entry in entries:
        if not entry:
            continue
        for req in entry.get("requested_downloads") or []:
            path = req.get("filepath")
            if path and Path(path).exists():
                files.append(path)
    return files


def download(
    url: str,
    mode: str,
    quality: str,
    out_dir: Path,
    cookies: Path | None,
    cancel: threading.Event,
    on_progress: ProgressFn,
) -> list[str]:
    """Descarga y devuelve las rutas finales. Lanza DownloadCancelled si se cancela."""
    opts = build_options(mode, quality, out_dir)
    last_emit = 0.0
    announced = False

    def announce(info: dict[str, Any]) -> None:
        nonlocal announced
        if announced:
            return
        announced = True
        on_progress({
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "uploader": info.get("uploader") or info.get("channel"),
            "duration": info.get("duration"),
        })

    def progress_hook(d: dict[str, Any]) -> None:
        nonlocal last_emit
        if cancel.is_set():
            raise DownloadCancelled("Cancelado por el usuario")
        announce(d.get("info_dict") or {})
        if d["status"] != "downloading":
            return
        now = time.monotonic()
        if now - last_emit < 0.25:  # no saturar la UI con cientos de eventos por segundo
            return
        last_emit = now
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        done = d.get("downloaded_bytes") or 0
        on_progress({
            "status": "downloading",
            "progress": round(done / total, 4) if total else 0,
            "speed": d.get("speed"),
            "eta": d.get("eta"),
        })

    def postprocessor_hook(d: dict[str, Any]) -> None:
        if cancel.is_set():
            raise DownloadCancelled("Cancelado por el usuario")
        if d["status"] == "started":
            on_progress({"status": "processing", "progress": 1, "speed": None, "eta": None})

    opts["progress_hooks"] = [progress_hook]
    opts["postprocessor_hooks"] = [postprocessor_hook]

    # yt-dlp reescribe el archivo de cookies al terminar; se trabaja sobre una copia
    # para no tocar el original (que puede estar montado como solo lectura).
    with tempfile.TemporaryDirectory() as tmp:
        if cookies and cookies.is_file():
            jar = Path(tmp) / "cookies.txt"
            shutil.copyfile(cookies, jar)
            opts["cookiefile"] = str(jar)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            info = ydl.sanitize_info(info)
    return _collect_files(info)


def clean_error(err: Exception) -> str:
    """Mensaje corto y entendible; yt-dlp incluye prefijos y colores ANSI."""
    msg = str(err).replace("ERROR: ", "").strip()
    msg = ANSI_RE.sub("", msg)
    lower = msg.lower()
    if "login" in lower or "cookies" in lower or "sign in" in lower or "private" in lower:
        msg += " — Este contenido pide sesión: agrega tu cookies.txt (ver Ajustes)."
    elif "429" in lower or "rate" in lower:
        msg += " — La plataforma está limitando: sube la pausa entre descargas."
    return msg[:600]
