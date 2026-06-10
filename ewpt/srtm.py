"""
srtm.py — SRTM .hgt terrain-profile extractor for EWPT.

Reads NASA SRTM1 (.hgt) tiles, extracts elevation profiles along great-circle
paths, and provides per-point elevation with bilinear interpolation. Tile data
is cached in RAM (read once, served from memory).

If no real tiles are available, synthetic flat terrain (tagged ASSM) is used
so the demo runs offline — clearly labelled so nobody trusts it.
"""

from __future__ import annotations
import math, os, struct
from dataclasses import dataclass
from typing import Optional

# ── Constants ────────────────────────────────────────────────────────────────

SRTM1_SIZE = 3601  # SRTM1: 3601 × 3601 per 1° tile
SRTM3_SIZE = 1201  # SRTM3: 1201 × 1201 per 1° tile
HGT_BYTES  = 2     # 16-bit signed integer per sample
SRTM_DIR   = os.path.join(os.path.dirname(__file__), "data", "srtm")


# ── Tile cache ───────────────────────────────────────────────────────────────

_tile_cache: dict[str, list[list[float]]] = {}


def _tile_name(lat: float, lon: float) -> str:
    """SRTM tile name e.g. N33E072."""
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{ns}{abs(int(lat)):02d}{ew}{abs(int(lon)):03d}"


def _load_tile(name: str) -> Optional[list[list[float]]]:
    """Load an SRTM .hgt tile into a 2D elevation array. Cached in RAM."""
    if name in _tile_cache:
        return _tile_cache[name]

    path = os.path.join(SRTM_DIR, f"{name}.hgt")
    if not os.path.exists(path):
        return None

    size = SRTM1_SIZE  # try SRTM1 first
    file_size = os.path.getsize(path)
    if file_size == SRTM3_SIZE * SRTM3_SIZE * HGT_BYTES:
        size = SRTM3_SIZE

    elev: list[list[float]] = []
    with open(path, "rb") as f:
        data = f.read()
    for row in range(size):
        elev_row: list[float] = []
        for col in range(size):
            offset = (row * size + col) * HGT_BYTES
            raw = struct.unpack(">h", data[offset:offset + HGT_BYTES])[0]
            # -32768 = void, replace with 0
            elev_row.append(float(raw) if raw != -32768 else 0.0)
        elev.append(elev_row)

    _tile_cache[name] = elev
    return elev


def elevation_at(lat: float, lon: float) -> tuple[float, str]:
    """
    Get elevation at a point using bilinear interpolation.
    Returns (elevation_m, source_tag).
    source_tag is 'DOC' for real SRTM, 'ASSM' for synthetic.
    """
    tile_name = _tile_name(lat, lon)
    tile = _load_tile(tile_name)

    if tile is None:
        return 0.0, "ASSM"  # synthetic flat

    size = len(tile)  # 3601 or 1201

    # Fractional position within the tile
    lat_idx = (int(lat) + 1 - lat) * (size - 1)  # N to S
    lon_idx = (lon - int(lon)) * (size - 1)       # W to E

    lat_idx = max(0, min(lat_idx, size - 2))
    lon_idx = max(0, min(lon_idx, size - 2))

    r = int(lat_idx)
    c = int(lon_idx)
    dr = lat_idx - r
    dc = lon_idx - c

    # Bilinear interpolation
    e = (tile[r][c] * (1 - dr) * (1 - dc) +
         tile[r + 1][c] * dr * (1 - dc) +
         tile[r][c + 1] * (1 - dr) * dc +
         tile[r + 1][c + 1] * dr * dc)

    return e, "DOC"


# ── Great-circle path ────────────────────────────────────────────────────────

def _great_circle_points(lat1: float, lon1: float,
                         lat2: float, lon2: float,
                         n: int = 200) -> list[tuple[float, float, float]]:
    """
    Return n+1 points along the great-circle path from (lat1,lon1) to (lat2,lon2).
    Each point is (lat, lon, distance_m_from_start).
    Uses Vincenty formula for distance.
    """
    R = 6_371_000  # Earth radius in metres
    lat1r, lon1r = math.radians(lat1), math.radians(lon1)
    lat2r, lon2r = math.radians(lat2), math.radians(lon2)

    points = []
    for i in range(n + 1):
        frac = i / n
        # Spherical interpolation
        d = 2 * math.asin(math.sqrt(
            math.sin((lat2r - lat1r) / 2) ** 2 +
            math.cos(lat1r) * math.cos(lat2r) * math.sin((lon2r - lon1r) / 2) ** 2
        ))
        if d < 1e-12:
            a = 0.0
        else:
            a = math.sin((1 - frac) * d) / math.sin(d)
        b = math.sin(frac * d) / math.sin(d)

        x = a * math.cos(lat1r) * math.cos(lon1r) + b * math.cos(lat2r) * math.cos(lon2r)
        y = a * math.cos(lat1r) * math.sin(lon1r) + b * math.cos(lat2r) * math.sin(lon2r)
        z = a * math.sin(lat1r) + b * math.sin(lat2r)

        lat_i = math.atan2(z, math.sqrt(x ** 2 + y ** 2))
        lon_i = math.atan2(y, x)

        # Total distance
        total_d = d * R
        dist_m = frac * total_d

        points.append((math.degrees(lat_i), math.degrees(lon_i), dist_m))

    return points


def terrain_profile(lat1: float, lon1: float,
                    lat2: float, lon2: float,
                    n: int = 200) -> tuple[list[dict], str]:
    """
    Extract elevation profile between two points.
    Returns (profile, source_tag) where profile is a list of
    {distance_m, elevation_m, lat, lon} dicts.
    source_tag is 'DOC' for real SRTM, 'ASSM' for synthetic.
    """
    gc_points = _great_circle_points(lat1, lon1, lat2, lon2, n)
    profile = []
    source = "DOC"

    for lat, lon, dist in gc_points:
        elev, src = elevation_at(lat, lon)
        if src == "ASSM":
            source = "ASSM"  # whole profile is synthetic if any point is
        profile.append({
            "distance_m": dist,
            "elevation_m": elev,
            "lat": lat,
            "lon": lon,
        })

    return profile, source


def elevation_grid(center_lat: float, center_lon: float,
                   radius_km: float = 20.0,
                   step_km: float = 0.5) -> tuple[list[list[float]], float, float, float]:
    """
    Return a 2D elevation grid centered on (center_lat, center_lon).
    Returns (grid, min_elev, max_elev, source_tag) where grid[i][j] is elevation.
    Grid covers ±radius_km in both directions, sampled at step_km intervals.
    """
    R = 6_371_000
    step_m = step_km * 1000

    n_lat = int(2 * radius_km / step_km) + 1
    n_lon = int(2 * radius_km / step_km) + 1

    grid = []
    min_e = float('inf')
    max_e = float('-inf')
    source = "DOC"

    for i in range(n_lat):
        row = []
        d_lat = -radius_km + i * step_km
        lat = center_lat + (d_lat / 111.32)  # ~111.32 km per degree lat
        for j in range(n_lon):
            d_lon = -radius_km + j * step_km
            lon = center_lon + (d_lon / (111.32 * math.cos(math.radians(center_lat))))
            elev, src = elevation_at(lat, lon)
            if src == "ASSM":
                source = "ASSM"
            min_e = min(min_e, elev)
            max_e = max(max_e, elev)
            row.append(elev)
        grid.append(row)

    return grid, min_e, max_e, source


def clear_cache():
    """Clear the SRTM tile cache."""
    _tile_cache.clear()
