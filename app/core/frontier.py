"""Decisões puras de prioridade, rendimento e saturação da fronteira de busca."""

import heapq
import itertools
from collections import deque

DEFAULT_SATURATION = 40
DEFAULT_MIN_NEW_RATIO = 0.15
DEFAULT_MAX_DEPTH = 4
DEFAULT_TERM_STOP_WINDOW = 8
DEFAULT_EMPTY_CELL_TOP_TERMS = 2


def card_key(card: dict) -> str | None:
    return card.get("place_id") or card.get("url")


def new_id_ratio(cards: list[dict], seen_ids: set[str]) -> float:
    ids = {key for card in cards if (key := card_key(card))}
    if not ids:
        return 0.0
    return len(ids - seen_ids) / len(ids)


def has_full_results(
    cards: list[dict],
    capped: bool,
    saturation: int = DEFAULT_SATURATION,
) -> bool:
    """Indica se a lista de resultados está cheia o bastante para subdividir.

    Listas curtas nunca contam como cheias (mesmo com ``capped``), evitando
    subdividir células com poucos resultados.
    """
    total = len({key for card in cards if (key := card_key(card))})
    minimum = max(int(saturation) // 2, 1)
    return total >= max(int(saturation), 1) or (bool(capped) and total >= minimum)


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
    """Só subdivide células cheias que ainda trazem lugares novos.

    ``seen_ids`` deve conter apenas o que foi visto **antes** desta consulta;
    atualize-o depois de decidir, senão a taxa de novidade fica sempre zero.
    """
    if exhausted or depth >= max_depth:
        return False
    ids = {key for card in cards if (key := card_key(card))}
    if not ids:
        return False
    ratio = len(ids - seen_ids) / len(ids)
    return has_full_results(cards, capped, saturation) and ratio >= min_new_ratio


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
    """Pontua consultas: Fase 1 (largura) antes da Fase 2, varrendo células por termo.

    ``term_rank`` é a posição relativa do termo (0 = mais produtivo). O peso é
    alto o bastante para que um termo produtivo passe à frente de termos com
    rendimento pior, mesmo que estes estejam mais perto do centro.
    """
    centrality = 1.0 - min(max(dist_km, 0.0) / max(radius_km, 1e-6), 1.0)
    phase_bonus = 2.0 if phase == 1 and int(depth) == 0 else (1.0 if phase == 1 else 0.0)
    return (
        phase_bonus
        + 0.6 * float(parent_new_ratio)
        + 0.3 * centrality
        - 0.8 * float(term_rank)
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

    def reorder(self, priority_for) -> int:
        """Recalcula a prioridade de tudo que já está na fila.

        ``priority_for(query)`` devolve o novo score. Retorna quantos itens
        foram reordenados (0 quando a fila está vazia).
        """
        items = [(query, priority_for(query)) for _, _, query in self._heap]
        if not items:
            return 0
        self._heap = [
            (-float(priority), next(self._seq), query)
            for query, priority in items
        ]
        heapq.heapify(self._heap)
        return len(items)

    def drop(self, predicate) -> int:
        """Remove da fila as consultas em que ``predicate(query)`` for verdadeiro.

        Retorna quantas foram removidas (útil para contabilizar buscas poupadas
        quando um termo é encerrado antecipadamente).
        """
        kept = [entry for entry in self._heap if not predicate(entry[2])]
        removed = len(self._heap) - len(kept)
        if removed:
            self._heap = kept
            heapq.heapify(self._heap)
        return removed

    def clear(self) -> None:
        self._heap.clear()

    def __len__(self) -> int:
        return len(self._heap)


class TermStats:
    """Rendimento por termo para ranquear a fila e encerrar termos improdutivos."""

    def __init__(self, stop_window: int = DEFAULT_TERM_STOP_WINDOW):
        self.stats: dict[str, list[int]] = {}
        self.stop_window = max(int(stop_window or 0), 0)
        self._noisy: set[str] = set()
        self._stopped: set[str] = set()
        self._recent: dict[str, deque] = {}

    def mark_noisy(self, term: str) -> None:
        self._noisy.add(term.casefold())

    def mark_stopped(self, term: str) -> None:
        """Encerra o termo apenas nesta execução/cidade."""
        self._stopped.add(term.casefold())

    def is_stopped(self, term: str) -> bool:
        return term.casefold() in self._stopped

    def record(self, term: str, new_ids: int, total_ids: int) -> None:
        key = term.casefold()
        entry = self.stats.setdefault(key, [0, 0, 0])
        entry[0] += 1
        entry[1] += max(int(new_ids), 0)
        entry[2] += max(int(total_ids), 0)
        if self.stop_window:
            window = self._recent.get(key)
            if window is None:
                window = deque(maxlen=self.stop_window)
                self._recent[key] = window
            window.append(max(int(new_ids), 0))

    def new_per_query(self, term: str) -> float:
        queries, new_ids, _ = self.stats.get(term.casefold(), (0, 0, 0))
        if not queries:
            return 0.0
        return new_ids / queries

    def has_data(self, term: str) -> bool:
        return bool(self.stats.get(term.casefold(), (0, 0, 0))[0])

    def ranked_terms(self, terms) -> list[str]:
        """Ordena termos por leads novos/busca (mais produtivos primeiro).

        Termos ainda não medidos recebem a média dos medidos, para não serem
        penalizados antes de terem chance de rodar.
        """
        order = list(dict.fromkeys(terms))
        measured = [
            self.new_per_query(term) for term in order if self.has_data(term)
        ]
        neutral = sum(measured) / len(measured) if measured else 0.0
        positions = {term: idx for idx, term in enumerate(order)}

        def score(term: str) -> float:
            return (
                self.new_per_query(term) if self.has_data(term) else neutral
            )

        return sorted(
            order,
            key=lambda term: (-score(term), positions.get(term, 0)),
        )

    def should_stop_recent(self, term: str) -> bool:
        """True quando as últimas K células do termo não trouxeram nada novo."""
        if not self.stop_window:
            return False
        window = self._recent.get(term.casefold())
        if window is None or len(window) < self.stop_window:
            return False
        return not any(window)

    def is_dead(
        self, term: str, min_queries: int = 6, min_ratio: float = 0.05
    ) -> bool:
        key = term.casefold()
        if key in self._noisy or key in self._stopped:
            return True
        queries, new_ids, total_ids = self.stats.get(key, (0, 0, 0))
        return (
            queries >= min_queries
            and total_ids > 0
            and (new_ids / total_ids) < min_ratio
        )


class EmptyCells:
    """Células que já se mostraram vazias e devem ser puladas.

    Uma célula é marcada como vazia quando os ``top_terms`` termos mais
    produtivos já retornaram zero resultados nela. O cache persistido pode
    marcá-la antecipadamente em execuções futuras.
    """

    def __init__(self, top_terms: int = DEFAULT_EMPTY_CELL_TOP_TERMS):
        self.top_terms = max(int(top_terms or 1), 1)
        self._zeros: dict[str, set[str]] = {}
        self._empty: set[str] = set()

    @staticmethod
    def _key(cell_key) -> str:
        """Normaliza chaves de célula (tupla em memória ou texto do cache)."""
        if isinstance(cell_key, (tuple, list)) and len(cell_key) == 3:
            lat, lng, size = cell_key
            try:
                return f"{float(lat):.4f},{float(lng):.4f},{float(size):.2f}"
            except (TypeError, ValueError):
                return str(cell_key)
        return str(cell_key)

    def mark_empty(self, cell_key) -> None:
        self._empty.add(self._key(cell_key))

    def is_empty(self, cell_key) -> bool:
        return self._key(cell_key) in self._empty

    def record_zero(self, cell_key, term: str) -> None:
        self._zeros.setdefault(self._key(cell_key), set()).add(term.casefold())

    def zero_terms(self, cell_key) -> set[str]:
        return set(self._zeros.get(self._key(cell_key), set()))

    def should_skip(self, cell_key, term: str, ranked_terms) -> bool:
        if self.is_empty(cell_key):
            return True
        top = [
            str(item).casefold()
            for item in list(ranked_terms or [])[: self.top_terms]
        ]
        if len(top) < self.top_terms:
            return False
        zeros = self._zeros.get(self._key(cell_key), set())
        return all(term_cf in zeros for term_cf in top)

    def maybe_mark_empty(self, cell_key, ranked_terms) -> bool:
        """Marca e retorna ``True`` somente na primeira vez."""
        key = self._key(cell_key)
        if key in self._empty:
            return False
        top = [
            str(item).casefold()
            for item in list(ranked_terms or [])[: self.top_terms]
        ]
        if len(top) < self.top_terms:
            return False
        zeros = self._zeros.get(key, set())
        if not all(term_cf in zeros for term_cf in top):
            return False
        self._empty.add(key)
        return True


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
