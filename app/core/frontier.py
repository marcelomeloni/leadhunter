"""Decisões puras de prioridade, rendimento e saturação da fronteira de busca."""

import heapq
import itertools
from collections import deque

DEFAULT_SATURATION = 40
DEFAULT_MIN_NEW_RATIO = 0.15
DEFAULT_MAX_DEPTH = 4


def card_key(card: dict) -> str | None:
    return card.get("place_id") or card.get("url")


def new_id_ratio(cards: list[dict], seen_ids: set[str]) -> float:
    ids = {key for card in cards if (key := card_key(card))}
    if not ids:
        return 0.0
    return len(ids - seen_ids) / len(ids)


def should_subdivide(
    cards: list[dict],
    exhausted: bool,
    capped: bool,
    depth: int,
    seen_ids: set[str],
    saturation: int = DEFAULT_SATURATION,
    min_new_ratio: float = DEFAULT_MIN_NEW_RATIO,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> bool:
    """Só subdivide células saturadas que ainda trazem lugares novos.

    ``seen_ids`` deve conter apenas o que foi visto **antes** desta consulta;
    atualize-o depois de decidir, senão a taxa de novidade fica sempre zero.
    """
    if exhausted or depth >= max_depth:
        return False
    ids = {key for card in cards if (key := card_key(card))}
    if not ids:
        return False
    ratio = len(ids - seen_ids) / len(ids)
    saturated = capped or len(ids) >= saturation
    return saturated and ratio >= min_new_ratio


class YieldMonitor:
    """Detecta retorno decrescente nas últimas ``window`` consultas."""

    def __init__(self, window: int = 12, min_ratio: float = 0.02, min_queries: int = 20):
        self.win = deque(maxlen=window)
        self.min_ratio = min_ratio
        self.min_queries = min_queries
        self.total = 0

    def record(self, new_ids: int, total_ids: int) -> None:
        self.win.append((max(int(new_ids), 0), max(int(total_ids), 1)))
        self.total += 1

    def ratio(self) -> float:
        if not self.win:
            return 0.0
        return sum(new for new, _ in self.win) / sum(total for _, total in self.win)

    def should_stop(self) -> bool:
        if self.total < self.min_queries or len(self.win) < self.win.maxlen:
            return False
        return self.ratio() < self.min_ratio


def cell_priority(
    parent_new_ratio: float,
    depth: int,
    dist_km: float,
    radius_km: float,
    phase: int = 1,
    term_rank: float = 0.0,
) -> float:
    """Pontua consultas: Fase 1 (largura) antes da Fase 2, varrendo células por termo."""
    centrality = 1.0 - min(max(dist_km, 0.0) / max(radius_km, 1e-6), 1.0)
    phase_bonus = 2.0 if phase == 1 and int(depth) == 0 else (1.0 if phase == 1 else 0.0)
    return (
        phase_bonus
        + 0.6 * float(parent_new_ratio)
        + 0.3 * centrality
        - 0.35 * float(term_rank)
        - 0.05 * int(depth)
    )


class PriorityFrontier:
    """Fila com prioridade (max-heap por score) e deduplicação ``(term, cell.key)``."""

    def __init__(self):
        self._heap: list[tuple[float, int, object]] = []
        self._seen: set[tuple[str, object]] = set()
        self._seq = itertools.count()

    def push(self, query, priority: float = 0.0) -> bool:
        key = (query.term.casefold(), query.cell.key)
        if key in self._seen:
            return False
        self._seen.add(key)
        heapq.heappush(self._heap, (-float(priority), next(self._seq), query))
        return True

    def requeue(self, query, priority: float = 0.0) -> None:
        """Reinsere uma consulta já vista (ex.: após bloqueio temporário)."""
        key = (query.term.casefold(), query.cell.key)
        self._seen.add(key)
        heapq.heappush(self._heap, (-float(priority), next(self._seq), query))

    def pop(self):
        return heapq.heappop(self._heap)[2]

    def clear(self) -> None:
        self._heap.clear()

    def __len__(self) -> int:
        return len(self._heap)


class TermStats:
    """Rendimento por termo para descartar termos mortos ou ruidosos."""

    def __init__(self):
        self.stats: dict[str, list[int]] = {}
        self._noisy: set[str] = set()

    def mark_noisy(self, term: str) -> None:
        self._noisy.add(term.casefold())

    def record(self, term: str, new_ids: int, total_ids: int) -> None:
        entry = self.stats.setdefault(term.casefold(), [0, 0, 0])
        entry[0] += 1
        entry[1] += max(int(new_ids), 0)
        entry[2] += max(int(total_ids), 0)

    def is_dead(
        self, term: str, min_queries: int = 6, min_ratio: float = 0.05
    ) -> bool:
        key = term.casefold()
        if key in self._noisy:
            return True
        queries, new_ids, total_ids = self.stats.get(key, (0, 0, 0))
        return (
            queries >= min_queries
            and total_ids > 0
            and (new_ids / total_ids) < min_ratio
        )


class ColdCells:
    """Rastreia tipos que retornaram 0 resultados em cada célula."""

    def __init__(self):
        self._cold: dict[object, set[str]] = {}

    def mark_cold(self, cell_key, term: str) -> None:
        self._cold.setdefault(cell_key, set()).add(term.casefold())

    def is_cold(self, cell_key, term: str, base_types=()) -> bool:
        cold_terms = self._cold.get(cell_key)
        if not cold_terms:
            return False
        term_cf = term.casefold()
        if term_cf in cold_terms:
            return True
        for cold_term in cold_terms:
            if term_cf.startswith(cold_term + " "):
                return True
        base_cf = {t.casefold() for t in base_types if t}
        return bool(base_cf) and base_cf <= cold_terms
