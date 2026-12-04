"""Resiliência pura: detecção de bloqueio, backoff, disjuntor e concorrência adaptativa."""

import random

BLOCK_URL_MARKERS = ("/sorry/", "consent.google")
BLOCK_TEXT_MARKERS = (
    "tráfego incomum",
    "unusual traffic",
    "não sou um robô",
    "i'm not a robot",
)


def classify_block_content(url: str | None, body_text: str | None) -> str | None:
    """Classifica bloqueio/CAPTCHA/consentimento a partir da URL e texto da página."""
    url_cf = str(url or "").casefold()
    if any(marker in url_cf for marker in BLOCK_URL_MARKERS):
        return "captcha_ou_consent"
    text_cf = str(body_text or "")[:3000].casefold()
    if any(marker in text_cf for marker in BLOCK_TEXT_MARKERS):
        return "captcha"
    return None


class Backoff:
    """Backoff exponencial com jitter para pausas após bloqueios."""

    def __init__(self, base: float = 20.0, cap: float = 600.0, rng=None):
        self.base = float(base)
        self.cap = float(cap)
        self.fails = 0
        self._rng = rng or random.Random()

    def failure(self) -> float:
        self.fails += 1
        delay = min(self.cap, self.base * (2 ** (self.fails - 1)))
        return delay * (0.8 + self._rng.random() * 0.4)

    def success(self) -> None:
        self.fails = 0


class CircuitBreaker:
    """Abre o circuito após ``max_blocks`` bloqueios consecutivos."""

    def __init__(self, max_blocks: int = 3):
        self.max_blocks = max(int(max_blocks), 1)
        self.consecutive_blocks = 0

    @property
    def is_open(self) -> bool:
        return self.consecutive_blocks >= self.max_blocks

    def record_block(self) -> bool:
        self.consecutive_blocks += 1
        return self.is_open

    def record_success(self) -> None:
        self.consecutive_blocks = 0


class AdaptiveConcurrency:
    """Ajusta o número de workers de detalhe (1..3) conforme sucesso/falha."""

    def __init__(
        self,
        initial: int = 2,
        min_workers: int = 1,
        max_workers: int = 3,
        streak_to_grow: int = 6,
    ):
        self.min_workers = max(int(min_workers), 1)
        self.max_workers = max(int(max_workers), self.min_workers)
        self.current = max(self.min_workers, min(int(initial), self.max_workers))
        self.streak_to_grow = max(int(streak_to_grow), 1)
        self._streak = 0

    def record_success(self) -> int:
        self._streak += 1
        if self._streak >= self.streak_to_grow and self.current < self.max_workers:
            self.current += 1
            self._streak = 0
        return self.current

    def record_failure(self) -> int:
        self._streak = 0
        self.current = max(self.min_workers, self.current - 1)
        return self.current

    def on_block(self) -> int:
        self._streak = 0
        self.current = self.min_workers
        return self.current
