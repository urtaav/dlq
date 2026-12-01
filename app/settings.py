"""Configuración leída del entorno. Todo tiene un default razonable para Docker."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    download_dir: Path
    data_dir: Path
    web_dir: Path
    default_delay: int

    @property
    def db_path(self) -> Path:
        return self.data_dir / "dlq.db"

    @property
    def cookies_path(self) -> Path:
        return self.data_dir / "cookies.txt"


def load_config() -> Config:
    root = Path(__file__).resolve().parent.parent
    cfg = Config(
        download_dir=Path(os.getenv("DOWNLOAD_DIR", "/downloads")),
        data_dir=Path(os.getenv("DATA_DIR", "/data")),
        web_dir=Path(os.getenv("WEB_DIR", str(root / "web"))),
        default_delay=int(os.getenv("DEFAULT_DELAY", "20")),
    )
    cfg.download_dir.mkdir(parents=True, exist_ok=True)
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    return cfg
