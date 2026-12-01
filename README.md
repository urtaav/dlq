# dlq · download queue

Descargador web local de **video (MP4)** y **audio (MP3)** que corre en Docker y se abre en el navegador.
Pegas uno o cien links, se forman en una cola y se descargan uno por uno con una pausa anti-bloqueo.

Toma la idea de descarga masiva de [SealRL](https://github.com/richtunic/SealRL) (fork Android de Seal)
y la lleva a una página web. No reutiliza su código: es una implementación nueva sobre **yt-dlp**.

- Pega texto con links mezclados: se extraen, limpian (`?si=`, `utm_*`, `igsh`…), normalizan (`twitter.com` → `x.com`) y deduplican.
- **Video MP4**: máxima, 4K, 1080p, 720p, 480p. A igual resolución prefiere H.264 + AAC para que abra en cualquier reproductor.
- **MP3**: 320 / 256 / 192 / 128 kbps con portada, título y artista incrustados.
- Cola secuencial con progreso en vivo, **pausa anti-bloqueo** configurable (20 s por defecto), cancelar, reintentar y pausar.
- La cola y el historial sobreviven reinicios.
- Sesión para Instagram, X o contenido privado con `data/cookies.txt`.
- yt-dlp se actualiza solo cada vez que arranca el contenedor.

## Uso

```bash
docker compose up -d --build   # primera vez (o tras cambios en el código)
docker compose up -d           # las siguientes veces
docker compose down            # apagar
```

Abre <http://localhost:8080>. Los archivos quedan en `./downloads`.

Opcional: copia `.env.example` a `.env` para cambiar el puerto, la carpeta de descargas
(por ejemplo `DOWNLOAD_PATH=C:/Users/tu_usuario/Downloads/dlq`) o la pausa por defecto.

## Cómo funciona

### Arquitectura

```mermaid
flowchart LR
    subgraph Laptop["Tu laptop"]
        UI["Navegador<br/>web/ · HTML + CSS + JS"]
        DL[("downloads/<br/>MP4 · MP3")]
        DATA[("data/<br/>dlq.db · cookies.txt")]
        CERTS[("certs/<br/>CA extra opcional")]
    end

    subgraph Docker["Contenedor dlq · sin root · solo 127.0.0.1:8080"]
        API["FastAPI<br/>REST + SSE"]
        LINKS["links.py<br/>extrae · limpia · deduplica"]
        DB[("SQLite<br/>cola + historial + ajustes")]
        WORKER["Worker<br/>1 descarga a la vez<br/>+ pausa anti-bloqueo"]
        YTDLP["yt-dlp"]
        DENO["Deno<br/>retos JS de YouTube"]
        FFMPEG["ffmpeg<br/>une audio+video · MP3 · portada"]
    end

    NET(("YouTube · Instagram · X<br/>TikTok · Pinterest<br/>+1000 sitios"))

    UI -- "POST /api/items" --> API
    API --> LINKS --> DB
    API -- "eventos SSE: progreso, estado" --> UI
    DB --> WORKER
    WORKER --> YTDLP
    YTDLP --> DENO
    YTDLP -- "HTTPS" --> NET
    YTDLP --> FFMPEG --> DL
    WORKER -- "actualiza estado" --> DB
    DATA -. "cookies de sesión" .-> YTDLP
    CERTS -. "confianza TLS" .-> YTDLP
    UI -- "GET /api/files/…" --> API
    API -- "sirve el archivo" --> DL
```

### Vida de una descarga

```mermaid
sequenceDiagram
    autonumber
    actor U as Tú
    participant UI as Navegador
    participant API as FastAPI
    participant DB as SQLite
    participant W as Worker
    participant Y as yt-dlp + ffmpeg

    U->>UI: Pega links y elige Video o MP3
    UI->>API: POST /api/items
    API->>API: Extrae, limpia y deduplica
    API->>DB: Guarda cada link como pending
    API-->>UI: Agregados, duplicados, ya en cola
    API->>W: Despierta la cola
    W->>DB: Toma el pending más antiguo
    W->>Y: Descarga con formato y calidad elegidos
    loop Mientras descarga
        Y-->>W: Progreso, velocidad, ETA
        W-->>UI: Evento SSE de la tarjeta
    end
    Y->>Y: ffmpeg une o convierte e incrusta la portada
    Y-->>W: Rutas de los archivos finales
    W->>DB: completed con archivos y tamaño
    W-->>UI: Tarjeta lista con botón de descarga
    W->>W: Pausa anti-bloqueo de N segundos (saltable)
    W->>DB: Siguiente pending…
```

### Estados de cada descarga

```mermaid
stateDiagram-v2
    [*] --> pending: link agregado
    pending --> downloading: el worker la toma
    pending --> canceled: cancelar
    downloading --> processing: ffmpeg une o convierte
    downloading --> failed: error de red, login o formato
    downloading --> canceled: cancelar
    processing --> completed
    processing --> failed
    failed --> pending: reintentar
    canceled --> pending: reintentar
    completed --> [*]
```

## Qué usa para descargar

| Pieza | Para qué |
|---|---|
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | Motor de descarga: entiende más de 1000 sitios, elige formatos y descarga por fragmentos con reintentos. |
| [ffmpeg](https://ffmpeg.org) | Une el video y el audio en MP4, convierte a MP3, incrusta portada y metadatos. |
| [Deno](https://deno.com) | Runtime de JavaScript que yt-dlp necesita para resolver los retos de YouTube. |
| [FastAPI](https://fastapi.tiangolo.com) + Uvicorn | API REST y eventos en tiempo real (Server-Sent Events) hacia la interfaz. |
| SQLite | Cola, historial y ajustes en un archivo, sin servidor aparte. |
| HTML + CSS + JS sin framework | Interfaz: vista previa de links, cola en vivo y ajustes. |
| Docker Compose | Lo levantas y lo apagas cuando quieras, aislado del resto de tu sistema. |

## Sesión (cookies)

1. Inicia sesión en la red social en tu navegador.
2. Exporta las cookies en formato Netscape con una extensión como *Get cookies.txt LOCALLY*.
3. Guárdalas como `data/cookies.txt`. Se leen en cada descarga y no hace falta reiniciar.

`data/` está en `.gitignore`: ese archivo da acceso a tus cuentas, nunca lo compartas.

## Error `CERTIFICATE_VERIFY_FAILED` (antivirus que inspecciona HTTPS)

Algunos antivirus corporativos (por ejemplo Kaspersky Endpoint Security) interceptan HTTPS y firman con su
propio certificado. Windows confía en él, pero el contenedor no. La solución no apaga la verificación:
exporta ese certificado raíz a `certs/` y reinicia con `docker compose up -d`.

```powershell
# PowerShell: exporta los certificados raíz de Kaspersky a certs/
Get-ChildItem Cert:\LocalMachine\Root, Cert:\CurrentUser\Root |
  Where-Object Subject -like '*Kaspersky*' | Sort-Object Thumbprint -Unique |
  ForEach-Object { $i = 0 } {
    "-----BEGIN CERTIFICATE-----`n" + [Convert]::ToBase64String($_.RawData, 'InsertLineBreaks') +
    "`n-----END CERTIFICATE-----`n" | Set-Content "certs/kaspersky-$i.crt" -Encoding ascii; $i++ }
```

Al arrancar, el contenedor suma los certificados de `certs/` a los del sistema y yt-dlp los usa.
Es un certificado público, pero es propio de cada equipo; por eso `certs/` no se versiona.

## Seguridad

- El puerto solo escucha en `127.0.0.1`: nadie más en tu red puede usarlo.
- El contenedor corre sin root, sin capabilities y con `no-new-privileges`.
- Los archivos solo se sirven desde la carpeta de descargas; nunca rutas fuera de ella.
- No se versionan descargas, base de datos, cookies, certificados ni `.env`.

## Estructura

```
app/
  main.py        API REST + SSE y archivos estáticos
  worker.py      cola secuencial con pausa anti-bloqueo
  downloader.py  opciones de yt-dlp por modo/calidad y progreso
  links.py       extracción, limpieza y normalización de links
  db.py          SQLite: cola, historial, ajustes
  events.py      bus de eventos hacia el navegador
  settings.py    configuración desde variables de entorno
web/             interfaz (HTML/CSS/JS sin build)
docker/          entrypoint: certificados extra y actualización de yt-dlp
data/            base de datos y cookies.txt (local, no se versiona)
downloads/       archivos descargados (local, no se versiona)
certs/           certificados extra (local, no se versiona)
```

## Aviso

Descarga solo contenido que tengas derecho a guardar y respeta los términos de cada plataforma.
