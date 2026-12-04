"""Telemetria local em JSONL para medir rendimento, latência e falhas de seletores."""

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.services.leads_store import data_dir


def default_telemetry_path(base_dir: Path | None = None) -> Path:
    root = base_dir if base_dir is not None else data_dir()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return root / "telemetry" / f"captacao-{stamp}.jsonl"


class TelemetryWriter:
    """Escreve eventos estruturados linha a linha em ``*.jsonl`` (thread-safe)."""

    def __init__(self, path: Path | str | None = None, enabled: bool = True):
        self.enabled = bool(enabled)
        self.path = Path(path) if path else default_telemetry_path()
        self._lock = threading.Lock()
        self._fh = None

    def write(self, event_type: str, **fields) -> None:
        if not self.enabled:
            return
        payload = json.dumps({"t": event_type, **fields}, ensure_ascii=False)
        with self._lock:
            try:
                if self._fh is None:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    self._fh = open(self.path, "a", encoding="utf-8")
                self._fh.write(payload + "\n")
                self._fh.flush()
            except OSError:
                pass

    def record_cell(
        self,
        term: str,
        cell: str,
        cards: int,
        new: int,
        exhausted: bool,
        capped: bool,
        ms: int,
        blocked: str | None = None,
    ) -> None:
        self.write(
            "cell",
            term=term,
            cell=cell,
            cards=int(cards),
            new=int(new),
            exhausted=bool(exhausted),
            capped=bool(capped),
            ms=int(ms),
            blocked=blocked,
        )

    def record_detail(
        self,
        place_id: str,
        ok: bool,
        missing: list[str],
        ms: int,
    ) -> None:
        self.write(
            "detail",
            place_id=place_id,
            ok=bool(ok),
            missing=list(missing),
            ms=int(ms),
        )

    def record_yield(self, window_new_ratio: float) -> None:
        self.write("yield", window_new_ratio=round(float(window_new_ratio), 4))

    def close(self) -> None:
        with self._lock:
            if self._fh is not None:
                try:
                    self._fh.close()
                except OSError:
                    pass
                self._fh = None
