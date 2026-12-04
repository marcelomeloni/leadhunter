"""Ponte entre a thread da interface e a captação assíncrona do Playwright."""

import asyncio
import queue
import threading
from dataclasses import dataclass
from typing import Any


@dataclass
class Event:
    kind: str
    payload: Any = None


class ScraperRunner:
    """Executa :func:`app.services.maps_scraper.capture` em thread própria.

    A UI deve consumir ``events`` (``queue.Queue``) via ``after()``. A parada é
    cooperativa: ``stop()`` sinaliza um ``asyncio.Event`` na thread do loop,
    nunca cancelando a task.
    """

    def __init__(self, events: "queue.Queue[Event]"):
        self.events = events
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop: asyncio.Event | None = None
        self._stop_requested = False
        self._lock = threading.Lock()

    def is_running(self) -> bool:
        thread = self._thread
        return bool(thread and thread.is_alive())

    def start(self, params: dict) -> bool:
        with self._lock:
            if self.is_running():
                return False
            self._stop_requested = False
            self._thread = threading.Thread(
                target=self._run, args=(dict(params),), daemon=True
            )
            self._thread.start()
            return True

    def stop(self) -> None:
        self._stop_requested = True
        loop, stop = self._loop, self._stop
        if loop and stop and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(stop.set)
            except RuntimeError:
                pass

    def _run(self, params: dict) -> None:
        try:
            stats = asyncio.run(self._main(params))
        except Exception as exc:  # noqa: BLE001 - reportado para a UI
            self.events.put(Event("error", str(exc) or exc.__class__.__name__))
            self.events.put(Event("done", None))
            return
        self.events.put(Event("done", stats))

    async def _main(self, params: dict) -> dict:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        if self._stop_requested:
            self._stop.set()
        try:
            try:
                from app.services.maps_scraper import capture
            except ModuleNotFoundError as exc:
                raise RuntimeError(
                    "Playwright não está instalado. Rode "
                    "'pip install -r requirements.txt' e "
                    "'python -m playwright install chromium'."
                ) from exc
            return await capture(params, self.events, self._stop)
        finally:
            self._loop = None
            self._stop = None
