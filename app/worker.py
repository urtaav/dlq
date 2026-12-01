"""Cola secuencial: una descarga a la vez y una pausa entre cada una para evitar bloqueos."""

import logging
import threading
import time
from pathlib import Path
from typing import Any

from yt_dlp.utils import DownloadCancelled

from .db import Repo
from .downloader import clean_error, download
from .events import EventBus

log = logging.getLogger("dlq.worker")


class QueueWorker:
    def __init__(self, repo: Repo, bus: EventBus, download_dir: Path, cookies: Path, get_delay):
        self._repo = repo
        self._bus = bus
        self._download_dir = download_dir
        self._cookies = cookies
        self._get_delay = get_delay

        self._wake = threading.Event()
        self._skip = threading.Event()
        self._stop = threading.Event()
        self._cancel = threading.Event()
        self._paused = False
        self._current: int | None = None
        self._cooldown_until: float | None = None
        self._thread = threading.Thread(target=self._run, name="queue-worker", daemon=True)

    # ---------- control ----------

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._cancel.set()
        self._wake.set()
        self._skip.set()

    def poke(self) -> None:
        self._wake.set()

    def pause(self) -> None:
        self._paused = True
        self._publish_queue()

    def resume(self) -> None:
        self._paused = False
        self._wake.set()
        self._publish_queue()

    def skip_cooldown(self) -> None:
        self._skip.set()

    def cancel(self, item_id: int) -> None:
        if item_id == self._current:
            self._cancel.set()
            return
        item = self._repo.get(item_id)
        if item and item["status"] == "pending":
            self._emit(self._repo.update(item_id, status="canceled"))

    @property
    def state(self) -> dict[str, Any]:
        return {"paused": self._paused, "current": self._current, "cooldown_until": self._cooldown_until}

    # ---------- bucle ----------

    def _run(self) -> None:
        while not self._stop.is_set():
            if self._paused:
                self._wake.wait()
                self._wake.clear()
                continue
            item = self._repo.next_pending()
            if item is None:
                self._wake.wait()
                self._wake.clear()
                continue

            self._process(item)

            delay = self._get_delay()
            if delay > 0 and self._repo.has_pending() and not self._stop.is_set():
                self._cooldown(delay)

    def _cooldown(self, seconds: int) -> None:
        self._skip.clear()
        self._cooldown_until = time.time() + seconds
        self._publish_queue()
        self._skip.wait(seconds)
        self._cooldown_until = None
        self._publish_queue()

    def _process(self, item: dict[str, Any]) -> None:
        item_id = item["id"]
        self._current = item_id
        self._cancel.clear()
        self._emit(self._repo.update(item_id, status="downloading", progress=0, error=None))
        self._publish_queue()

        def on_progress(fields: dict[str, Any]) -> None:
            clean = {k: v for k, v in fields.items() if v is not None or k in ("speed", "eta")}
            if "title" in clean and not clean["title"]:
                clean.pop("title")
            self._emit(self._repo.update(item_id, **clean))

        try:
            paths = download(
                item["url"], item["mode"], item["quality"],
                self._download_dir, self._cookies, self._cancel, on_progress,
            )
            if not paths:
                raise RuntimeError("yt-dlp terminó sin generar archivos")
            names = [Path(p).name for p in paths]
            size = sum(Path(p).stat().st_size for p in paths)
            self._emit(self._repo.update(
                item_id, status="completed", progress=1, speed=None, eta=None,
                files=names, size=size, completed_at=time.time(),
            ))
        except DownloadCancelled:
            self._emit(self._repo.update(item_id, status="canceled", speed=None, eta=None))
        except Exception as err:  # yt-dlp lanza varios tipos; todos terminan como "failed"
            log.warning("Descarga %s falló: %s", item_id, type(err).__name__)
            self._emit(self._repo.update(item_id, status="failed", speed=None, eta=None, error=clean_error(err)))
        finally:
            self._current = None
            self._publish_queue()

    # ---------- eventos ----------

    def _emit(self, item: dict[str, Any] | None) -> None:
        if item:
            self._bus.publish("item", item)

    def _publish_queue(self) -> None:
        self._bus.publish("queue", self.state)
