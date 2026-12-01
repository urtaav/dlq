"""API + interfaz web. Corre dentro de Docker y solo escucha en localhost del host."""

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .db import Repo
from .downloader import AUDIO_QUALITIES, VIDEO_QUALITIES, ytdlp_version
from .events import EventBus
from .links import extract_links
from .settings import load_config
from .worker import QueueWorker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

config = load_config()
repo = Repo(config.db_path)
bus = EventBus()

DEFAULT_SETTINGS = {
    "delay": config.default_delay,
    "mode": "video",
    "video_quality": "best",
    "audio_quality": "320",
}


def current_settings() -> dict:
    return repo.get_settings(DEFAULT_SETTINGS)


worker = QueueWorker(repo, bus, config.download_dir, config.cookies_path, lambda: int(current_settings()["delay"]))


@asynccontextmanager
async def lifespan(_: FastAPI):
    bus.bind(asyncio.get_running_loop())
    worker.start()
    yield
    worker.stop()


app = FastAPI(title="dlq", lifespan=lifespan, docs_url=None, redoc_url=None)


# ---------- modelos ----------

class AddRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    mode: Literal["video", "audio"]
    quality: str


class SettingsRequest(BaseModel):
    delay: int = Field(ge=0, le=300)
    mode: Literal["video", "audio"]
    video_quality: str
    audio_quality: str


def _check_quality(mode: str, quality: str) -> None:
    valid = VIDEO_QUALITIES if mode == "video" else AUDIO_QUALITIES
    if quality not in valid:
        raise HTTPException(422, f"Calidad inválida para {mode}: {quality}")


# ---------- estado ----------

@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/state")
def state():
    return {
        "items": repo.all_items(),
        "queue": worker.state,
        "settings": current_settings(),
        "ytdlp": ytdlp_version(),
        "cookies": config.cookies_path.is_file(),
    }


@app.get("/api/events")
async def events(request: Request):
    queue = bus.subscribe()

    async def stream():
        try:
            yield "retry: 3000\n\n"
            while not await request.is_disconnected():
                try:
                    yield await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield ": ping\n\n"  # mantiene viva la conexión
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- cola ----------

@app.post("/api/items")
def add_items(body: AddRequest):
    _check_quality(body.mode, body.quality)
    links, duplicates = extract_links(body.text)
    if not links:
        raise HTTPException(422, "No encontré links válidos (http/https).")
    added, already = [], 0
    for link in links:
        if repo.is_queued(link.url, body.mode):
            already += 1
            continue
        item = repo.add(link.url, link.platform, body.mode, body.quality)
        added.append(item)
        bus.publish("item", item)
    worker.poke()
    return {"added": added, "duplicates": duplicates, "already_queued": already}


@app.post("/api/items/{item_id}/cancel")
def cancel_item(item_id: int):
    _get_or_404(item_id)
    worker.cancel(item_id)
    return {"ok": True}


@app.post("/api/items/{item_id}/retry")
def retry_item(item_id: int):
    item = _get_or_404(item_id)
    if item["status"] not in ("failed", "canceled"):
        raise HTTPException(409, "Solo se reintentan descargas fallidas o canceladas.")
    bus.publish("item", repo.update(item_id, status="pending", progress=0, error=None))
    worker.poke()
    return {"ok": True}


@app.delete("/api/items/{item_id}")
def remove_item(item_id: int):
    item = _get_or_404(item_id)
    if item["status"] in ("downloading", "processing"):
        raise HTTPException(409, "Cancela la descarga antes de quitarla.")
    repo.delete(item_id)
    bus.publish("removed", {"ids": [item_id]})
    return {"ok": True}


@app.post("/api/queue/retry-failed")
def retry_failed():
    ids = repo.ids_where_status("failed")
    for item_id in ids:
        bus.publish("item", repo.update(item_id, status="pending", progress=0, error=None))
    worker.poke()
    return {"count": len(ids)}


@app.post("/api/queue/clear")
def clear_finished():
    ids = repo.delete_where_status("completed", "canceled", "failed")
    bus.publish("removed", {"ids": ids})
    return {"count": len(ids)}


@app.post("/api/queue/pause")
def pause():
    worker.pause()
    return worker.state


@app.post("/api/queue/resume")
def resume():
    worker.resume()
    return worker.state


@app.post("/api/queue/skip-wait")
def skip_wait():
    worker.skip_cooldown()
    return {"ok": True}


# ---------- ajustes ----------

@app.put("/api/settings")
def save_settings(body: SettingsRequest):
    _check_quality("video", body.video_quality)
    _check_quality("audio", body.audio_quality)
    repo.save_settings(body.model_dump())
    settings = current_settings()
    bus.publish("settings", settings)
    return settings


# ---------- archivos ----------

@app.get("/api/files/{item_id}/{index}")
def get_file(item_id: int, index: int):
    item = _get_or_404(item_id)
    if not 0 <= index < len(item["files"]):
        raise HTTPException(404, "Archivo no encontrado")
    root = config.download_dir.resolve()
    path = (root / item["files"][index]).resolve()
    # Nunca servir nada fuera de la carpeta de descargas.
    if root not in path.parents or not path.is_file():
        raise HTTPException(404, "El archivo ya no existe en la carpeta de descargas")
    return FileResponse(path, filename=path.name)


def _get_or_404(item_id: int) -> dict:
    item = repo.get(item_id)
    if item is None:
        raise HTTPException(404, "No existe esa descarga")
    return item


# La interfaz va al final para que /api tenga prioridad.
app.mount("/", StaticFiles(directory=Path(config.web_dir), html=True), name="web")
