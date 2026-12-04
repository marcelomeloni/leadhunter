"""Enriquecimento independente de leads existentes a partir dos sites.

Roda em paralelo à captação do Maps (que usa Playwright) e faz apenas HTTP,
então não disputa a página de resultados. A sonda busca WhatsApp, Instagram e
e-mail e atualiza leads já salvos.
"""

from __future__ import annotations

import asyncio
import random
import time

from app.services.runner import Event
from app.services.whatsapp_probe import find_site_contacts


def empty_state() -> dict:
    return {
        "pending": 0,
        "probed": 0,
        "whatsapp": 0,
        "instagram": 0,
        "email": 0,
        "failed": 0,
    }


async def enrich_existing_sites(
    store,
    events,
    stop: asyncio.Event,
    *,
    limit: int = 60,
    concurrency: int = 3,
    pause: tuple[float, float] = (0.2, 0.8),
    max_age_days: int = 30,
    max_seconds: float = 90.0,
    state: dict | None = None,
    on_update=None,
) -> dict:
    """Sonda os sites de leads antigos com fila concorrente e pausas humanas.

    Não levanta exceção: falhas de rede viram contadores. Respeita ``stop`` e
    um teto de tempo (``max_seconds``) para não segurar a captação no fim.
    """
    state = state if state is not None else empty_state()
    deadline = time.monotonic() + max(float(max_seconds), 0.0)
    pending = store.leads_needing_site_probe(
        max_age_days=max_age_days, limit=limit
    )
    state["pending"] = len(pending)
    if not pending:
        events.put(Event("log", "Sonda de sites: nenhum lead pendente."))
        return state

    events.put(
        Event(
            "log",
            f"Sonda de sites em paralelo: {len(pending)} lead(s) para enriquecer.",
        )
    )
    queue: asyncio.Queue = asyncio.Queue()
    for lead in pending:
        queue.put_nowait(lead)

    async def worker() -> None:
        while not stop.is_set():
            if time.monotonic() >= deadline:
                return
            try:
                lead = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                contacts = await find_site_contacts(lead.get("site") or "")
            except Exception:
                state["failed"] += 1
            else:
                if any(contacts.get(key) for key in ("numbers", "instagram", "emails")):
                    updated = store.apply_site_probe(lead, contacts)
                    if updated is not None:
                        state["probed"] += 1
                        if contacts.get("numbers"):
                            state["whatsapp"] += 1
                        if contacts.get("instagram"):
                            state["instagram"] += 1
                        if contacts.get("emails"):
                            state["email"] += 1
                else:
                    state["failed"] += 1
            if on_update is not None:
                on_update()
            low, high = pause
            if high > 0 and not stop.is_set():
                await asyncio.sleep(random.uniform(max(low, 0.0), max(high, low)))

    workers = max(int(concurrency), 1)
    await asyncio.gather(
        *(asyncio.create_task(worker()) for _ in range(workers)),
        return_exceptions=True,
    )
    timed_out = time.monotonic() >= deadline and not queue.empty()
    events.put(
        Event(
            "log",
            "Sonda de sites concluída"
            + (" (limite de tempo atingido)" if timed_out else "")
            + ": "
            + f"{state['probed']} enriquecido(s), "
            + f"{state['whatsapp']} WhatsApp, {state['instagram']} Instagram, "
            + f"{state['email']} e-mail, {state['failed']} falha(s).",
        )
    )
    return state
