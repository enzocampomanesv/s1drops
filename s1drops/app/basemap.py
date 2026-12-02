"""OpenStreetMap tiles for the report's small map (darkened for the dark report).

Only a handful of tiles per report, with attribution on the map and an
identifying User-Agent, and each tile is kept on disk for a month, as the OSM
tile usage policy asks. Any failure gives None: the map is then drawn without
a base.
"""
from __future__ import annotations

import io
import math
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from .places import USER_AGENT

URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
WORLD = 2 * math.pi * 6378137.0
MAX_ZOOM = 17
MAX_ACROSS = 3          # tiles across the map, at most 4 with the cut edges
KEEP_S = 30 * 86400


def _tile(z: int, x: int, y: int, cache_dir) -> np.ndarray:
    from PIL import Image

    path = Path(cache_dir) / "osm" / str(z) / str(x) / f"{y}.png"
    if not path.exists() or time.time() - path.stat().st_mtime > KEEP_S:
        req = urllib.request.Request(URL.format(z=z, x=x, y=y), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = r.read()
        Image.open(io.BytesIO(data)).verify()       # an error page must not be kept as a tile
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{y}.{time.monotonic_ns()}.tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    return np.asarray(Image.open(path).convert("RGB"))


def darken(rgb: np.ndarray) -> np.ndarray:
    """Light map -> dark: brightness turned round and most of the colour taken out."""
    x = rgb.astype("float32") / 255
    grey = x @ np.array([0.299, 0.587, 0.114], dtype="float32")
    ground, ink = np.array([20, 28, 32]) / 255, np.array([214, 222, 220]) / 255
    t = np.clip((1 - grey) * 1.25, 0, 1)[..., None]
    tint = (x - grey[..., None]) * 0.25             # water and parks keep a hint of colour
    return (np.clip(ground + (ink - ground) * t + tint, 0, 1) * 255).astype("uint8")


def osm(box: Tuple[float, float, float, float], cache_dir, *, dark: bool = False
        ) -> Optional[Tuple[np.ndarray, Tuple[float, float, float, float]]]:
    """(image, (left, bottom, right, top)) covering a Web Mercator box, or None."""
    west, south, east, north = box
    z = min(MAX_ZOOM, max(0, int(math.floor(math.log2(WORLD * MAX_ACROSS / max(east - west, 1.0))))))
    size = WORLD / 2 ** z
    col = lambda m: int(math.floor((m + WORLD / 2) / size))  # noqa: E731
    row = lambda m: int(math.floor((WORLD / 2 - m) / size))  # noqa: E731
    cols, rows = range(col(west), col(east) + 1), range(row(north), row(south) + 1)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            got = list(pool.map(lambda rc: _tile(z, rc[1], rc[0], cache_dir), [(r, c) for r in rows for c in cols]))
        img = np.vstack([np.hstack(got[i * len(cols):(i + 1) * len(cols)]) for i in range(len(rows))])
    except Exception:  # noqa: BLE001 -- offline, refused or a bad tile: no base map
        return None
    left, top = cols[0] * size - WORLD / 2, WORLD / 2 - rows[0] * size
    return (darken(img) if dark else img), (left, top - len(rows) * size, left + len(cols) * size, top)
