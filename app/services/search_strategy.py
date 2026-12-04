"""Geometria e planejamento puro da busca por células no Google Maps.

Este módulo não conhece Playwright. A execução das células fica em
``maps_scraper``; aqui ficam apenas cálculos testáveis.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from urllib.parse import quote

KM_PER_DEG_LAT = 110.574

SATURATION = 40
DEFAULT_RADIUS_KM = 30.0

_RE_PLACE_COORD = re.compile(
    r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)"
)
_RE_URL_CENTER = re.compile(r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)")


def km_per_deg_lng(lat: float) -> float:
    scale = abs(math.cos(math.radians(lat)))
    return 111.320 * max(scale, 1e-6)


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    )
    return 2 * radius * math.asin(math.sqrt(min(1.0, max(0.0, a))))


@dataclass(frozen=True)
class Cell:
    lat: float
    lng: float
    size_km: float
    depth: int = 0

    @property
    def key(self) -> tuple:
        return (round(self.lat, 4), round(self.lng, 4), round(self.size_km, 2))

    def children(self) -> list["Cell"]:
        """Divide em 4 quadrantes (quadtree)."""
        offset = self.size_km / 4
        out = []
        for sy in (-1, 1):
            for sx in (-1, 1):
                out.append(
                    Cell(
                        self.lat + sy * offset / KM_PER_DEG_LAT,
                        self.lng + sx * offset / km_per_deg_lng(self.lat),
                        self.size_km / 2,
                        self.depth + 1,
                    )
                )
        return out


@dataclass(frozen=True)
class CellQuery:
    term: str
    cell: Cell
    url: str

    def as_dict(self) -> dict:
        return {
            "term": self.term,
            "url": self.url,
            "cell": {
                "lat": round(self.cell.lat, 6),
                "lng": round(self.cell.lng, 6),
                "size_km": self.cell.size_km,
                "depth": self.cell.depth,
            },
        }


def initial_cell_km(radius_km: float) -> float:
    """Célula inicial grossa; o refinamento é feito só onde precisar."""
    return min(max(radius_km / 2, 4.0), 25.0)


def generate_cells(
    lat: float, lng: float, radius_km: float, cell_km: float | None = None
) -> list[Cell]:
    cell_km = cell_km or initial_cell_km(radius_km)
    n = math.ceil(radius_km / cell_km)
    cells: list[Cell] = []
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            clat = lat + (i * cell_km) / KM_PER_DEG_LAT
            clng = lng + (j * cell_km) / km_per_deg_lng(lat)
            if haversine_km(lat, lng, clat, clng) <= radius_km + cell_km * 0.7071:
                cells.append(Cell(clat, clng, cell_km))
    cells.sort(key=lambda cell: haversine_km(lat, lng, cell.lat, cell.lng))
    return cells


def estimate_cell_count(radius_km: float) -> int:
    """Estimativa independente da localização para prévia da UI."""
    return len(generate_cells(0.0, 0.0, radius_km))


def zoom_for_cell(size_km: float, lat: float, map_px: int = 900) -> int:
    """Zoom do Maps em que ``map_px`` pixels cobrem aproximadamente a célula."""
    width_m = max(size_km * 1000 * 1.1, 1.0)
    zoom = math.log2(
        156543.03392 * max(math.cos(math.radians(lat)), 1e-6) * map_px / width_m
    )
    return max(9, min(18, round(zoom)))


def cell_search_url(term: str, cell: Cell) -> str:
    zoom = zoom_for_cell(cell.size_km, cell.lat)
    return (
        f"https://www.google.com/maps/search/{quote(term)}/"
        f"@{cell.lat:.6f},{cell.lng:.6f},{zoom}z?hl=pt-BR"
    )


def build_cell_queries(terms, cells) -> list[CellQuery]:
    """Combina cada termo com todas as células (células centrais primeiro)."""
    return [
        CellQuery(term=term, cell=cell, url=cell_search_url(term, cell))
        for term in terms
        for cell in cells
    ]


def parse_place_coords(url: str) -> tuple[float | None, float | None]:
    """Extrai coordenadas de URLs de lugar do Maps. ⚠️ validar ao vivo."""
    text = str(url or "")
    match = _RE_PLACE_COORD.search(text) or _RE_URL_CENTER.search(text)
    if not match:
        return None, None
    try:
        return float(match.group(1)), float(match.group(2))
    except (TypeError, ValueError):
        return None, None
