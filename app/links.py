"""Extrae y limpia links pegados en bloque (misma idea que la cola masiva de SealRL)."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
TRAILING = ".,;:!?)]}>'\"»…"

# Parámetros de rastreo que no cambian el contenido y solo generan duplicados.
TRACKING_PARAMS = {"fbclid", "gclid", "igsh", "igshid", "si", "feature", "ref", "ref_src", "s", "t_s", "_t", "_r"}

HOST_ALIASES = {
    "twitter.com": "x.com",
    "www.twitter.com": "x.com",
    "mobile.twitter.com": "x.com",
    "mobile.x.com": "x.com",
    "www.x.com": "x.com",
    "m.youtube.com": "www.youtube.com",
    "music.youtube.com": "www.youtube.com",
    "youtube.com": "www.youtube.com",
    "instagram.com": "www.instagram.com",
    "m.facebook.com": "www.facebook.com",
    "web.facebook.com": "www.facebook.com",
}

PLATFORMS = [
    ("youtube", ("youtube.com", "youtu.be")),
    ("instagram", ("instagram.com",)),
    ("x", ("x.com",)),
    ("tiktok", ("tiktok.com",)),
    ("facebook", ("facebook.com", "fb.watch")),
    ("threads", ("threads.net", "threads.com")),
    ("reddit", ("reddit.com", "redd.it")),
    ("pinterest", ("pinterest.com", "pinterest.com.mx", "pin.it")),
    ("vimeo", ("vimeo.com",)),
    ("soundcloud", ("soundcloud.com",)),
    ("twitch", ("twitch.tv",)),
]


@dataclass(frozen=True)
class Link:
    url: str
    platform: str


def normalize(raw: str) -> str | None:
    url = raw.strip().rstrip(TRAILING)
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    host = parts.hostname.lower()
    host = HOST_ALIASES.get(host, host)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k.lower() not in TRACKING_PARAMS and not k.lower().startswith("utm_")]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("https", host, path, urlencode(query), ""))


def platform_of(url: str) -> str:
    host = urlsplit(url).hostname or ""
    for name, domains in PLATFORMS:
        if any(host == d or host.endswith("." + d) for d in domains):
            return name
    return "web"


def extract_links(text: str) -> tuple[list[Link], int]:
    """Devuelve links únicos en orden y cuántos duplicados se descartaron."""
    seen: set[str] = set()
    links: list[Link] = []
    duplicates = 0
    for match in URL_RE.finditer(text):
        url = normalize(match.group(0))
        if not url:
            continue
        if url in seen:
            duplicates += 1
            continue
        seen.add(url)
        links.append(Link(url, platform_of(url)))
    return links, duplicates
