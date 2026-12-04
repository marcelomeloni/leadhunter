"""Captação real de leads no Google Maps com Playwright (assíncrono).

Executado na thread do runner. Nunca toca na interface: comunica-se apenas por
eventos em ``queue.Queue`` e respeita parada cooperativa via ``asyncio.Event``.

Atenção: o Google Maps altera o DOM com frequência. Os seletores estão
centralizados em ``SELECTORS`` e há fallbacks; valide ao vivo após mudanças.
Uso sujeito aos Termos de Serviço do Google e a possíveis CAPTCHAs.
"""

import asyncio
import random
import re
import time
from dataclasses import dataclass
from urllib.parse import quote

from app.core.filters import (
    apply_whatsapp_policy,
    category_ok,
    city_matches,
    extract_target_city,
    lodging_relevance,
    prefilter_cards,
    rating_discard_reason,
)
from app.core.freshness import needs_detail
from app.core.frontier import (
    ColdCells,
    PriorityFrontier,
    TermStats,
    YieldMonitor,
    card_key,
    cell_priority,
    should_subdivide,
)
from app.core.parsing import (
    PLACE_ID_RE,
    RATING_RE,
    REVIEWS_RE,
    extract_place_id,
    parse_rating_reviews,
    parse_reviews_paren,
)
from app.core.phone import classify_br_phone
from app.core.resilience import (
    AdaptiveConcurrency,
    Backoff,
    CircuitBreaker,
    classify_block_content,
)
from app.core.scoring import prelim_score
from app.core.whatsapp import DEFAULT_WHATSAPP_MODE
from app.services.leads_store import LeadStore, data_dir, now_iso
from app.services.runner import Event
from app.services.telemetry import TelemetryWriter, default_telemetry_path
from app.services.search_plan import (
    BUDGET_MODES,
    DEFAULT_BUDGET_MODE,
    build_terms,
    plan_phases,
)
from app.services.search_strategy import (
    DEFAULT_RADIUS_KM,
    SATURATION,
    CellQuery,
    build_cell_queries,
    cell_search_url,
    generate_cells,
    haversine_km,
    parse_place_coords,
)
from app.services.whatsapp_probe import find_whatsapp_on_site

SELECTORS = {
    "feed": 'div[role="feed"]',
    "place_link": 'a[href*="/maps/place/"]',
    "detail_name": "h1",
    "detail_rating": "div.F7nice",
    "detail_phone": '[data-item-id^="phone:tel:"]',
    "detail_site": 'a[data-item-id="authority"]',
    "detail_address": 'button[data-item-id="address"]',
    "detail_category": 'button[jsaction*="category"]',
}

CONSENT_SELECTORS = (
    'button:has-text("Rejeitar tudo")',
    'button:has-text("Reject all")',
    'button:has-text("Aceitar tudo")',
    'button:has-text("Accept all")',
    'button:has-text("Aceito")',
    'button[aria-label="Aceitar tudo"]',
)

END_TEXTS = (
    "chegou ao final da lista",
    "fim da lista",
    "end of the list",
    "não há mais resultados",
    "no more results",
)


@dataclass
class CellResult:
    cards: list[dict]
    exhausted: bool = False
    capped: bool = False
    error: str = ""
    noisy: bool = False
    blocked: str | None = None


async def detect_block(page) -> str | None:
    """Detecta bloqueio/CAPTCHA explícito sem confundir com célula vazia."""
    try:
        text = await page.inner_text("body")
    except Exception:
        text = ""
    return classify_block_content(getattr(page, "url", ""), text)

_CARD_JS = r"""
() => {
  const feeds = Array.from(document.querySelectorAll('div[role="feed"]'));
  const root = feeds.length ? feeds[feeds.length - 1] : document;
  const anchors = Array.from(root.querySelectorAll('a[href*="/maps/place/"]'));
  const seen = new Set();
  const out = [];
  for (const a of anchors) {
    const href = a.href || '';
    if (!href || seen.has(href)) continue;
    seen.add(href);
    const name = (a.getAttribute('aria-label') || a.innerText || '').trim().split('\n')[0];
    let card = a.parentElement;
    let cardText = '';
    for (let i = 0; i < 6 && card; i++) {
      const text = (card.innerText || '').trim();
      if (text.includes(name) && /\d[.,]\d/.test(text) && text.length <= 900) {
        cardText = text;
        break;
      }
      card = card.parentElement;
    }
    if (!cardText) {
      card = a.parentElement || a;
      cardText = (card.innerText || '').trim();
    }
    let label = '';
    if (card) {
      const labelled = Array.from(card.querySelectorAll('[aria-label]'));
      for (const el of labelled) {
        const aria = el.getAttribute('aria-label') || '';
        if (/(estrela|star|avalia|review)/i.test(aria)) { label = aria; break; }
      }
    }
    out.push({ name: name, href: href, label: label, text: cardText.slice(0, 800) });
  }
  return out;
}
"""


# ---------------------------------------------------------------- utilidades


def _to_float(value) -> float:
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def _to_int(value) -> int:
    digits = re.sub(r"\D", "", str(value or ""))
    return int(digits) if digits else 0


def _clean_name(name) -> str:
    text = str(name or "").strip().split("\n")[0]
    return re.split(r"\s*[·•|]\s*", text)[0].strip()


def _parse_rating_reviews(text) -> tuple[float, int]:
    return parse_rating_reviews(text)


def _extract_place_id(href: str) -> str:
    return extract_place_id(href)


def _extract_cidade(address: str) -> str:
    text = str(address or "").strip()
    if not text:
        return ""
    match = re.search(r",\s*([^,]+?)\s*-\s*[A-Z]{2}\b", text)
    if match:
        candidate = match.group(1).strip()
        if " - " in candidate:
            candidate = candidate.rsplit(" - ", 1)[-1].strip()
        return candidate
    match = re.search(r"-\s*([^,-]+?)\s*-\s*[A-Z]{2}\b", text)
    if match:
        return match.group(1).strip()
    match = re.search(r"(?:^|,)\s*([^,]+?),\s*[A-Z]{2}\b", text)
    return match.group(1).strip() if match else ""


def _extract_card_category(text: str, name: str) -> str:
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line or line == name or "·" not in line:
            continue
        head = line.split("·", 1)[0].strip()
        if head and not re.search(r"^\d[.,]\d|^R\$|^\(?\d{2}\)?\s*\d", head):
            return head
    return ""


def _parse_card(raw: dict) -> dict:
    href = str(raw.get("href") or "").strip()
    label = str(raw.get("label") or "")
    text = str(raw.get("text") or "")
    nota, aval = _parse_rating_reviews(label)
    if not nota and not aval:
        nota, aval = _parse_rating_reviews(text)
    lat, lng = parse_place_coords(href)
    nome = _clean_name(raw.get("name"))
    return {
        "place_id": _extract_place_id(href),
        "nome": nome,
        "url": href,
        "nota": nota,
        "aval": aval,
        "categoria": _extract_card_category(text, nome),
        "cidade": "",
        "endereco": "",
        "tel_raw": "",
        "site": "",
        "lat": lat,
        "lng": lng,
        "card_text": text[:800],
    }


def _dedupe_cards(cards: list[dict]) -> list[dict]:
    out, seen = [], set()
    for card in cards:
        key = card.get("place_id") or card.get("url")
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(card)
    return out


def _cell_key_str(cell) -> str:
    return f"{cell.lat:.4f},{cell.lng:.4f},{cell.size_km:.2f}"


def _needs_site_probe(item: dict, mode: str) -> bool:
    """Só visita o site quando a sonda pode mudar a decisão do funil."""
    if mode == "permissivo" or not item.get("site"):
        return False
    info = classify_br_phone(item.get("tel_raw") or item.get("tel"))
    if info.kind == "landline":
        return mode == "equilibrado"
    return info.kind in ("invalid", "service")


def _discard_reason(item: dict, min_rating: float, min_reviews: int) -> str | None:
    return rating_discard_reason(item, min_rating, min_reviews)


# ---------------------------------------------------------------- navegação


async def _install_blocker(context) -> None:
    async def _route(route):
        if route.request.resource_type in ("image", "media", "font"):
            await route.abort()
        else:
            await route.continue_()

    await context.route("**/*", _route)


async def _handle_consent(page, events) -> None:
    for selector in CONSENT_SELECTORS:
        try:
            button = page.locator(selector).first
            if await button.count() and await button.is_visible():
                await button.click(timeout=2000)
                events.put(Event("log", "Consentimento de cookies aceito."))
                await asyncio.sleep(0.5)
                return
        except Exception:
            continue


async def _wait_results(page) -> bool:
    try:
        await page.wait_for_selector(SELECTORS["feed"], timeout=10000)
        return True
    except Exception:
        try:
            await page.wait_for_selector(SELECTORS["place_link"], timeout=5000)
            return True
        except Exception:
            return False


async def _wait_for_growth(page, before: int, timeout: float = 1.6) -> int:
    """Espera o feed crescer; retorna o novo total ou ``before`` no timeout."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        await asyncio.sleep(0.12 + random.random() * 0.1)
        try:
            now = await page.locator(SELECTORS["place_link"]).count()
        except Exception:
            return before
        if now > before:
            return now
    return before


async def _scroll_until_stable(
    page,
    stop,
    events,
    max_rounds: int = 40,
    stable_rounds: int = 3,
    max_cards: int = 120,
    cap_is_exhausted: bool = False,
    min_relevance: float = 0.30,
) -> tuple[bool, bool, bool]:
    """Rola o feed; retorna ``(exhausted, capped, noisy)``.

    Aborta cedo quando a sonda de relevância nos primeiros ~20 cards fica
    abaixo de ``min_relevance`` e encerra ao atingir ``max_cards``.
    """
    feed = page.locator(SELECTORS["feed"]).first
    has_feed = False
    try:
        has_feed = await feed.count() > 0
    except Exception:
        has_feed = False

    stable = 0
    relevance_checked = False
    for round_index in range(max_rounds):
        if stop.is_set():
            return True, False, False
        try:
            before = await page.locator(SELECTORS["place_link"]).count()
        except Exception:
            before = 0
        try:
            if has_feed:
                await feed.hover()
            await page.mouse.wheel(0, random.randint(1800, 2800))
        except Exception:
            pass
        after = await _wait_for_growth(page, before)
        if after > before:
            stable = 0
        else:
            stable += 1

        if not relevance_checked and after >= 16:
            relevance_checked = True
            sample = await _extract_cards(page)
            if len(sample) >= 12:
                rel = lodging_relevance(sample)
                if rel < min_relevance:
                    events.put(
                        Event(
                            "log",
                            f"Sonda de relevância: {rel:.0%} hospedagem nos primeiros "
                            f"{len(sample)} cards — abortando busca ruidosa.",
                        )
                    )
                    return True, False, True

        if max_cards and after >= max_cards:
            if cap_is_exhausted:
                return True, False, False
            return False, True, False

        if has_feed:
            try:
                text = (await feed.inner_text()).lower()
            except Exception:
                text = ""
            if any(marker in text for marker in END_TEXTS):
                return True, False, False
        if stable >= stable_rounds:
            return True, False, False
        if round_index and round_index % 5 == 0:
            events.put(Event("log", f"Carregando resultados… {after} locais."))
    return False, True, False


async def _extract_cards(page) -> list[dict]:
    try:
        raw = await page.evaluate(_CARD_JS)
    except Exception:
        return []
    cards = []
    for entry in raw or []:
        card = _parse_card(entry)
        if card["nome"] and card["url"]:
            cards.append(card)
    return cards


async def _center_from_page(page) -> tuple[float, float] | None:
    texts = [page.url]
    try:
        texts.append(await page.evaluate("() => window.location.href"))
    except Exception:
        pass
    for selector, attribute in (
        ('link[rel="canonical"]', "href"),
        ('meta[property="og:url"]', "content"),
    ):
        try:
            node = page.locator(selector).first
            if await node.count():
                value = await node.get_attribute(attribute)
                if value:
                    texts.append(value)
        except Exception:
            continue
    for text in texts:
        lat, lng = parse_place_coords(text)
        if lat is not None and lng is not None:
            return lat, lng
    return None


async def _resolve_center(
    context, location: str, events, stop
) -> tuple[float, float]:
    """Geocodifica a região usando a própria página do Google Maps."""
    page = await context.new_page()
    try:
        url = (
            "https://www.google.com/maps/search/"
            + quote(location.strip(), safe="")
            + "?hl=pt-BR"
        )
        events.put(Event("log", f"Localizando a região: {location}."))
        try:
            await page.goto(url, wait_until="domcontentloaded")
        except Exception as exc:
            raise RuntimeError(
                f"Não foi possível abrir o Maps para localizar «{location}»: {exc}"
            ) from exc
        await _handle_consent(page, events)
        for _ in range(30):
            if stop.is_set():
                raise RuntimeError(
                    "Captação interrompida durante a localização da região."
                )
            coords = await _center_from_page(page)
            if coords:
                events.put(
                    Event(
                        "log",
                        f"Centro da região: {coords[0]:.6f}, {coords[1]:.6f}.",
                    )
                )
                return coords
            await asyncio.sleep(0.5)
        raise RuntimeError(
            f"Não foi possível obter as coordenadas de «{location}». "
            "Tente uma região mais específica (cidade, bairro ou CEP)."
        )
    finally:
        try:
            await page.close()
        except Exception:
            pass


async def _single_result_card(page) -> dict | None:
    if "/maps/place/" not in page.url:
        return None
    try:
        name = (await page.locator(SELECTORS["detail_name"]).first.inner_text()).strip()
    except Exception:
        name = ""
    if not name:
        return None
    card = _parse_card(
        {"name": name, "href": page.url, "label": "", "text": ""}
    )
    return card if card.get("nome") and card.get("url") else None


async def _scrape_cell(
    page,
    query: CellQuery,
    stop,
    events,
    max_cards: int = 120,
    cap_is_exhausted: bool = False,
) -> CellResult:
    cell = query.cell
    events.put(
        Event(
            "log",
            f"Célula {cell.size_km:g} km (nível {cell.depth}) — "
            f"«{query.term}» @ {cell.lat:.5f},{cell.lng:.5f}: {query.url}",
        )
    )
    last_exc = None
    for attempt in range(2):
        try:
            await page.goto(query.url, wait_until="domcontentloaded", timeout=30000)
            last_exc = None
            break
        except Exception as exc:
            last_exc = exc
            if attempt == 0 and not stop.is_set():
                await asyncio.sleep(1.0)
    if last_exc is not None:
        return CellResult([], error=f"falha ao abrir: {last_exc}"[:300])

    await _handle_consent(page, events)
    feed = page.locator(SELECTORS["feed"]).first
    has_feed = False
    try:
        await feed.wait_for(state="visible", timeout=8000)
        has_feed = True
    except Exception:
        has_feed = False

    if not has_feed:
        block = await detect_block(page)
        if block:
            await _save_debug(page, events, label=f"bloqueio-{block}", url=query.url)
            return CellResult(
                [],
                exhausted=True,
                error=f"bloqueio: {block}",
                blocked=block,
            )
        card = await _single_result_card(page)
        if card:
            return CellResult([card], exhausted=True)
        try:
            links = await page.locator(SELECTORS["place_link"]).count()
        except Exception:
            links = 0
        if not links:
            return CellResult(
                [], exhausted=True, error="sem resultados"
            )

    exhausted, capped, noisy = await _scroll_until_stable(
        page,
        stop,
        events,
        max_cards=max_cards,
        cap_is_exhausted=cap_is_exhausted,
    )
    if stop.is_set():
        exhausted, capped = True, False
    cards = await _extract_cards(page)
    return CellResult(cards, exhausted=exhausted, capped=capped, noisy=noisy)


async def _read_detail(page) -> dict:
    detail: dict = {}

    try:
        name = (await page.locator(SELECTORS["detail_name"]).first.inner_text()).strip()
        if name:
            detail["nome"] = name
    except Exception:
        pass

    for selector in (SELECTORS["detail_rating"], '[aria-label*="estrelas"]'):
        try:
            block = page.locator(selector).first
            if not await block.count():
                continue
            text = (await block.inner_text()) or ""
            if not text.strip():
                text = await block.get_attribute("aria-label") or ""
            nota, aval = _parse_rating_reviews(text)
            if nota:
                detail["nota"] = nota
            if aval:
                detail["aval"] = aval
            if nota or aval:
                break
        except Exception:
            continue

    try:
        phone = page.locator(SELECTORS["detail_phone"]).first
        if await phone.count():
            item_id = await phone.get_attribute("data-item-id") or ""
            aria = await phone.get_attribute("aria-label") or ""
            raw = ""
            if ":" in aria:
                label, _, value = aria.partition(":")
                if label.strip().lower() in ("telefone", "phone"):
                    raw = value.strip()
            if not raw and "phone:tel:" in item_id:
                raw = item_id.split("phone:tel:", 1)[1]
            if not raw:
                raw = aria or item_id
            if raw.strip():
                detail["tel_raw"] = raw.strip()
    except Exception:
        pass

    try:
        site = page.locator(SELECTORS["detail_site"]).first
        if await site.count():
            href = await site.get_attribute("href") or ""
            if href:
                detail["site"] = href
    except Exception:
        pass

    try:
        address = page.locator(SELECTORS["detail_address"]).first
        if await address.count():
            aria = await address.get_attribute("aria-label") or ""
            raw = aria.split(":", 1)[1] if ":" in aria else aria
            if raw.strip():
                detail["endereco"] = raw.strip()
    except Exception:
        pass

    try:
        cat_node = page.locator(SELECTORS["detail_category"]).first
        if await cat_node.count():
            cat_text = (await cat_node.inner_text()).strip()
            if cat_text:
                detail["categoria"] = cat_text
    except Exception:
        pass

    try:
        price_node = page.locator('[aria-label*="Preço"], [aria-label*="Price"]').first
        if await price_node.count():
            price_text = (
                await price_node.get_attribute("aria-label")
                or await price_node.inner_text()
                or ""
            )
            dollars = price_text.count("$")
            if 1 <= dollars <= 4:
                detail["nivel_preco"] = dollars
    except Exception:
        pass

    if detail.get("endereco") and not detail.get("cidade"):
        cidade = _extract_cidade(detail["endereco"])
        if cidade:
            detail["cidade"] = cidade
    return detail


async def _enrich(context, card: dict, events, stop) -> tuple[dict, bool]:
    if stop.is_set():
        return card, True
    page = await context.new_page()
    try:
        await page.goto(card["url"], wait_until="domcontentloaded")
        await _handle_consent(page, events)
        try:
            await page.wait_for_selector(SELECTORS["detail_name"], timeout=6000)
        except Exception:
            pass
        detail = await _read_detail(page)
        merged = dict(card)
        for key, value in detail.items():
            if value not in (None, "", 0, 0.0):
                merged[key] = value
        if not merged.get("cidade") and merged.get("endereco"):
            merged["cidade"] = _extract_cidade(merged["endereco"])
        return merged, False
    except Exception as exc:
        events.put(Event("log", f"Detalhe indisponível para {card.get('nome', '?')}: {exc}"))
        return card, True
    finally:
        try:
            await page.close()
        except Exception:
            pass


async def _save_debug(
    page,
    events,
    label: str = "captacao",
    url: str = "",
    base_dir=None,
) -> None:
    try:
        folder = (base_dir if base_dir is not None else data_dir()) / "debug"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = now_iso().replace(":", "-")
        shot = folder / f"{label}-{stamp}.png"
        await page.screenshot(path=str(shot))
        try:
            html = (await page.content())[:100_000]
            page_url = url or getattr(page, "url", "")
            html_path = folder / f"{label}-{stamp}.html"
            html_path.write_text(f"<!-- URL: {page_url} -->\n{html}", encoding="utf-8")
        except Exception:
            pass
        events.put(Event("log", f"Diagnóstico salvo: {shot}"))
    except Exception:
        pass


# ---------------------------------------------------------------- captação


def _init_discarded() -> dict[str, int]:
    return {
        "nota_ausente": 0,
        "avaliacoes_ausentes": 0,
        "nota_baixa": 0,
        "avaliacoes_baixas": 0,
        "fora_raio": 0,
        "outra_cidade": 0,
        "categoria_excluida": 0,
        "sem_telefone": 0,
        "telefone_invalido": 0,
        "fixo_sem_whatsapp": 0,
    }


def _parse_center_param(value) -> tuple[float, float] | None:
    if isinstance(value, dict) and "lat" in value and "lng" in value:
        return (_to_float(value["lat"]), _to_float(value["lng"]))
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return (float(value[0]), float(value[1]))
    return None


async def _launch_browser(playwright):
    try:
        return await playwright.chromium.launch(headless=True)
    except Exception as exc:
        raise RuntimeError(
            "Não foi possível abrir o Chromium do Playwright. Rode "
            "'python -m playwright install chromium'. Detalhes: " + str(exc)
        ) from exc


async def _open_context(browser):
    context = await browser.new_context(
        locale="pt-BR",
        timezone_id="America/Sao_Paulo",
        viewport={"width": 1366, "height": 900},
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
    )
    context.set_default_timeout(15000)
    context.set_default_navigation_timeout(30000)
    await _install_blocker(context)
    return context


def _prepare_pending(
    cards: list[dict],
    store: LeadStore,
    min_rating: float,
    min_reviews: int,
    center: tuple[float, float] | None,
    radius_km: float | None,
    discarded: dict[str, int],
    cell_stats: dict,
    events,
) -> tuple[int, list[dict], int]:
    inside, candidates, pre_discarded, no_coords = prefilter_cards(
        cards, min_rating, min_reviews, center, radius_km
    )
    cell_stats["no_coords"] += no_coords
    for key, count in pre_discarded.items():
        discarded[key] += count

    pending: list[dict] = []
    detail_skipped = 0
    for card in candidates:
        lead = store.get_by_place_id(card.get("place_id"))
        if needs_detail(lead):
            pending.append(card)
            continue
        if store.touch_card(card.get("place_id"), card):
            detail_skipped += 1

    if detail_skipped:
        events.put(
            Event(
                "log",
                f"{detail_skipped} lugar(es) já conhecido(s): detalhe pulado.",
            )
        )
    events.put(
        Event(
            "log",
            f"{len(pending)} candidato(s) para detalhar; "
            f"{sum(discarded.values())} já descartado(s).",
        )
    )
    return len(inside), pending, detail_skipped


def _resolve_telemetry(
    store: LeadStore, telemetry: TelemetryWriter | None
) -> TelemetryWriter:
    if telemetry is not None:
        return telemetry
    return TelemetryWriter(default_telemetry_path(store.db_path.parent))


async def _enrich_and_save(
    context,
    candidates: list[dict],
    store: LeadStore,
    min_rating: float,
    min_reviews: int,
    whatsapp_mode: str,
    events,
    stop: asyncio.Event,
    discarded: dict[str, int],
    counters: dict[str, int],
    emit_stats,
    progress_base: float = 0.6,
    telemetry: TelemetryWriter | None = None,
    concurrency: AdaptiveConcurrency | None = None,
    target_city: str = "",
) -> None:
    candidates.sort(key=prelim_score, reverse=True)
    if not candidates:
        events.put(Event("progress", 1.0))
        return

    concurrency = concurrency or AdaptiveConcurrency()
    work: asyncio.Queue = asyncio.Queue()
    for card in candidates:
        work.put_nowait(card)
    results: list[tuple[dict, bool]] = []
    processed = 0
    total = len(candidates)

    async def worker(worker_idx: int) -> None:
        nonlocal processed
        while not stop.is_set():
            if worker_idx >= concurrency.current:
                if work.empty():
                    return
                await asyncio.sleep(0.15)
                continue
            try:
                card = work.get_nowait()
            except asyncio.QueueEmpty:
                return
            t0 = time.monotonic()
            item, failed = await _enrich(context, card, events, stop)
            ms = round((time.monotonic() - t0) * 1000)
            if failed:
                concurrency.record_failure()
            else:
                concurrency.record_success()
            if telemetry is not None:
                missing = [
                    field
                    for field in ("tel_raw", "site", "endereco")
                    if not item.get(field)
                ]
                telemetry.record_detail(
                    str(item.get("place_id") or ""),
                    not failed,
                    missing,
                    ms,
                )
            results.append((item, failed))
            processed += 1
            span = 1.0 - progress_base
            events.put(
                Event(
                    "progress",
                    min(progress_base + span * processed / total, 0.99),
                )
            )

    await asyncio.gather(
        *(asyncio.create_task(worker(idx)) for idx in range(concurrency.max_workers)),
        return_exceptions=True,
    )

    for item, failed in results:
        if failed:
            counters["detail_failed"] += 1
        if target_city and not city_matches(
            item.get("cidade"), item.get("endereco"), target_city
        ):
            discarded["outra_cidade"] += 1
            continue
        if not category_ok(item.get("categoria")):
            discarded["categoria_excluida"] += 1
            continue
        reason = _discard_reason(item, min_rating, min_reviews)
        if reason:
            discarded[reason] += 1
            continue
        probe = None
        if _needs_site_probe(item, whatsapp_mode):
            probe = await find_whatsapp_on_site(item["site"])
            if probe.get("numbers"):
                events.put(
                    Event(
                        "log",
                        f"WhatsApp no site de {item.get('nome', '?')}.",
                    )
                )
        reason = apply_whatsapp_policy(item, whatsapp_mode, probe)
        if reason:
            discarded[reason] += 1
            emit_stats()
            continue
        outcome, _ = store.upsert(item)
        if outcome == "new":
            counters["new"] += 1
            events.put(Event("lead", item))
        else:
            counters["dup"] += 1
        emit_stats()
    events.put(Event("progress", 1.0))
    emit_stats()


async def refilter_from_cache(
    params: dict,
    events,
    stop: asyncio.Event,
    store: LeadStore | None = None,
    telemetry: TelemetryWriter | None = None,
) -> dict:
    """Refiltra ``places_raw`` sem rodar buscas no Maps; detalha só pendentes."""
    store = store or LeadStore()
    owns_telemetry = telemetry is None
    telemetry = _resolve_telemetry(store, telemetry)
    try:
        return await _refilter_from_cache_body(
            params, events, stop, store, telemetry
        )
    finally:
        if owns_telemetry:
            telemetry.close()


async def _refilter_from_cache_body(
    params: dict,
    events,
    stop: asyncio.Event,
    store: LeadStore,
    telemetry: TelemetryWriter,
) -> dict:
    location = str(params.get("location") or "").strip()
    target_city = extract_target_city(location)
    radius_km = _to_float(params.get("radius_km")) or DEFAULT_RADIUS_KM
    if radius_km <= 0:
        radius_km = DEFAULT_RADIUS_KM
    min_rating = _to_float(params.get("min_rating"))
    min_reviews = _to_int(params.get("min_reviews"))
    whatsapp_mode = str(
        params.get("whatsapp_mode") or DEFAULT_WHATSAPP_MODE
    ).lower()

    discarded = _init_discarded()
    cell_stats = {
        "initial": 0,
        "planned": 0,
        "executed": 0,
        "subdivided": 0,
        "saturated": 0,
        "no_coords": 0,
        "resumed": 0,
        "saturation": SATURATION,
    }
    counters = {"new": 0, "dup": 0, "detail_failed": 0}
    detail_skipped = 0
    found = 0
    found_raw = store.raw_count()
    center = _parse_center_param(params.get("center")) or (
        store.last_center_for(location) if location else None
    )

    def snapshot() -> dict:
        return {
            "found": found,
            "found_raw": found_raw,
            "queries": [],
            "discarded": dict(discarded),
            "detail_failed": counters["detail_failed"],
            "detail_skipped": detail_skipped,
            "yield_stopped": False,
            "new": counters["new"],
            "duplicates": counters["dup"],
            "stopped": stop.is_set(),
            "radius_km": radius_km,
            "center": (
                {"lat": center[0], "lng": center[1]} if center else None
            ),
            "terms": 0,
            "cells": dict(cell_stats),
            "whatsapp_mode": whatsapp_mode,
            "from_cache": True,
        }

    def emit_stats() -> None:
        events.put(Event("stats", snapshot()))

    cards = store.cached_cards(min_rating, min_reviews)
    events.put(
        Event(
            "log",
            f"Refiltrando cache: {len(cards)} de {found_raw} lugar(es) "
            f"atendem nota ≥ {min_rating:.1f} e ≥ {min_reviews} avaliações.",
        )
    )
    events.put(Event("progress", 0.05))
    emit_stats()

    if not cards:
        stats = snapshot()
        store.record_capture(params, stats)
        events.put(Event("stats", stats))
        events.put(Event("progress", 1.0))
        events.put(Event("log", "Nenhum lugar do cache atende aos filtros."))
        return stats

    need_geocode = bool(location and center is None)
    if need_geocode:
        try:
            from playwright.async_api import async_playwright
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "Playwright não está instalado. Rode "
                "'pip install -r requirements.txt' e "
                "'python -m playwright install chromium'."
            ) from exc
        async with async_playwright() as playwright:
            browser = await _launch_browser(playwright)
            try:
                context = await _open_context(browser)
                try:
                    center = await _resolve_center(
                        context, location, events, stop
                    )
                    found, candidates, detail_skipped = _prepare_pending(
                        cards,
                        store,
                        min_rating,
                        min_reviews,
                        center,
                        radius_km,
                        discarded,
                        cell_stats,
                        events,
                    )
                    emit_stats()
                    if candidates and not stop.is_set():
                        await _enrich_and_save(
                            context,
                            candidates,
                            store,
                            min_rating,
                            min_reviews,
                            whatsapp_mode,
                            events,
                            stop,
                            discarded,
                            counters,
                            emit_stats,
                            progress_base=0.15,
                            telemetry=telemetry,
                            target_city=target_city,
                        )
                finally:
                    await context.close()
            finally:
                await browser.close()
    else:
        found, candidates, detail_skipped = _prepare_pending(
            cards,
            store,
            min_rating,
            min_reviews,
            center,
            radius_km if center else None,
            discarded,
            cell_stats,
            events,
        )
        emit_stats()
        if candidates and not stop.is_set():
            try:
                from playwright.async_api import async_playwright
            except ModuleNotFoundError as exc:
                raise RuntimeError(
                    "Playwright não está instalado. Rode "
                    "'pip install -r requirements.txt' e "
                    "'python -m playwright install chromium'."
                ) from exc
            async with async_playwright() as playwright:
                browser = await _launch_browser(playwright)
                try:
                    context = await _open_context(browser)
                    try:
                        await _enrich_and_save(
                            context,
                            candidates,
                            store,
                            min_rating,
                            min_reviews,
                            whatsapp_mode,
                            events,
                            stop,
                            discarded,
                            counters,
                            emit_stats,
                            progress_base=0.15,
                            telemetry=telemetry,
                            target_city=target_city,
                        )
                    finally:
                        await context.close()
                finally:
                    await browser.close()

    stats = snapshot()
    store.record_capture(params, stats)
    events.put(Event("stats", stats))
    events.put(Event("progress", 1.0))
    events.put(
        Event(
            "log",
            f"Refiltragem concluída: {counters['new']} novo(s), "
            f"{counters['dup']} duplicado(s), "
            f"{sum(discarded.values())} descartado(s) de {found}.",
        )
    )
    return stats


def _child_queries(term: str, cell) -> list[CellQuery]:
    return [
        CellQuery(
            term=term,
            cell=child,
            url=cell_search_url(term, child),
        )
        for child in cell.children()
    ]


async def capture(
    params: dict,
    events,
    stop: asyncio.Event,
    store: LeadStore | None = None,
    telemetry: TelemetryWriter | None = None,
) -> dict:
    """Executa a captação real e persiste no :class:`LeadStore`.

    Geocodifica a região no Maps, cobre o raio com uma quadtree adaptativa,
    detalha os locais únicos e descarta os que não tenham nota ou avaliações
    suficientes, registrando o motivo no funil. Retorna ``{"found",
    "found_raw", "queries", "discarded", "new", "duplicates", "stopped"}``.
    Levanta exceção em falhas fatais.
    """
    if params.get("from_cache"):
        return await refilter_from_cache(
            params, events, stop, store=store, telemetry=telemetry
        )

    try:
        from playwright.async_api import async_playwright
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "Playwright não está instalado. Rode "
            "'pip install -r requirements.txt' e "
            "'python -m playwright install chromium'."
        ) from exc

    store = store or LeadStore()
    owns_telemetry = telemetry is None
    telemetry = _resolve_telemetry(store, telemetry)
    location = str(params.get("location") or "").strip()
    target_city = extract_target_city(location)
    phase1, phase2 = plan_phases(params.get("keywords"), params.get("types"))
    phase1_keys = {term.casefold() for term in phase1}
    terms = phase1 + phase2
    radius_km = _to_float(params.get("radius_km")) or DEFAULT_RADIUS_KM
    if radius_km <= 0:
        radius_km = DEFAULT_RADIUS_KM
    min_rating = _to_float(params.get("min_rating"))
    min_reviews = _to_int(params.get("min_reviews"))
    whatsapp_mode = str(
        params.get("whatsapp_mode") or DEFAULT_WHATSAPP_MODE
    ).lower()
    budget_mode = str(
        params.get("budget_mode") or DEFAULT_BUDGET_MODE
    ).lower()
    max_queries = params.get("max_queries")
    if max_queries is None:
        max_queries = BUDGET_MODES.get(budget_mode)
    else:
        max_queries = int(max_queries) if int(max_queries) > 0 else None
    found = found_raw = 0
    stopped = False
    detail_skipped = 0
    yield_stopped = False
    budget_stopped = False
    blocked_stopped = False
    query_delay = params.get("query_delay", (2.0, 5.0))
    backoff_base = float(params.get("backoff_base", 20.0))
    counters = {"new": 0, "dup": 0, "detail_failed": 0}
    discarded = _init_discarded()
    query_records: list[dict] = []
    cell_stats = {
        "initial": 0,
        "planned": 0,
        "executed": 0,
        "subdivided": 0,
        "saturated": 0,
        "no_coords": 0,
        "resumed": 0,
        "cached_skipped": 0,
        "saturation": SATURATION,
    }
    center: tuple[float, float] | None = None
    planned_queries = 0
    resume_id = params.get("resume_capture_id")
    capture_id: int | None = None
    completed_runs: dict[tuple[str, str], dict] = {}
    recent_cells: set[tuple[str, str]] = (
        set()
        if params.get("ignore_cell_cache")
        else store.recent_completed_cells(max_age_days=14)
    )

    if not terms:
        raise RuntimeError(
            "Informe ao menos uma palavra-chave ou tipo de estabelecimento."
        )
    if not location:
        raise RuntimeError(
            "Informe a localização para calcular o centro da busca."
        )

    def snapshot() -> dict:
        cells = dict(cell_stats)
        cells["planned"] = planned_queries
        return {
            "found": found,
            "found_raw": found_raw,
            "queries": list(query_records),
            "discarded": dict(discarded),
            "detail_failed": counters["detail_failed"],
            "detail_skipped": detail_skipped,
            "yield_stopped": yield_stopped,
            "budget_stopped": budget_stopped,
            "blocked_stopped": blocked_stopped,
            "new": counters["new"],
            "duplicates": counters["dup"],
            "stopped": stopped or stop.is_set(),
            "radius_km": radius_km,
            "center": (
                {"lat": center[0], "lng": center[1]} if center else None
            ),
            "terms": len(terms),
            "cells": cells,
            "whatsapp_mode": whatsapp_mode,
        }

    def emit_stats() -> None:
        events.put(Event("stats", snapshot()))

    if resume_id:
        capture_id = int(resume_id)
        store.reopen_capture(capture_id)
        completed_runs = store.completed_cell_runs(capture_id)
        events.put(
            Event(
                "log",
                f"Retomando captação #{capture_id}: "
                f"{len(completed_runs)} célula(s) já concluída(s).",
            )
        )
    else:
        capture_id = store.start_capture(params)

    events.put(
        Event(
            "log",
            f"Plano com {len(terms)} termo(s), raio de {radius_km:g} km, "
            f"para {location}.",
        )
    )
    events.put(Event("progress", 0.01))
    emit_stats()

    async with async_playwright() as playwright:
        browser = await _launch_browser(playwright)

        try:
            context = await _open_context(browser)
            page = await context.new_page()
            try:
                center = await _resolve_center(
                    context, location, events, stop
                )
                cells = generate_cells(center[0], center[1], radius_km)
                initial_queries = build_cell_queries(phase1, cells)
                planned_queries = len(initial_queries)
                cell_stats["initial"] = len(cells)

                extra_note = (
                    f" (+{len(phase2)} termo(s) de fase 2 onde saturar)"
                    if phase2
                    else ""
                )
                events.put(
                    Event(
                        "log",
                        f"Centro em {center[0]:.6f},{center[1]:.6f}; "
                        f"{len(cells)} célula(s) inicial(is) × "
                        f"{len(phase1)} termo(s) = {planned_queries} busca(s)"
                        f"{extra_note}.",
                    )
                )
                emit_stats()

                def phase2_for(cell) -> list[CellQuery]:
                    return [
                        CellQuery(
                            term=term,
                            cell=cell,
                            url=cell_search_url(term, cell),
                        )
                        for term in phase2
                    ]

                frontier = PriorityFrontier()
                seen_card_ids: set[str] = set()
                yield_monitor = YieldMonitor(
                    window=max(12, len(phase1) * 2),
                    min_queries=max(20, len(initial_queries) // 2),
                )
                term_stats = TermStats()
                cold_cells = ColdCells()
                backoff = Backoff(base=backoff_base)
                breaker = CircuitBreaker(max_blocks=3)
                concurrency = AdaptiveConcurrency()
                term_rank_map = {
                    term.casefold(): idx / max(len(terms), 1)
                    for idx, term in enumerate(terms)
                }

                def enqueue(queries: list[CellQuery], parent_new_ratio: float) -> None:
                    for item in queries:
                        if term_stats.is_dead(item.term):
                            continue
                        if cold_cells.is_cold(item.cell.key, item.term, phase1):
                            continue
                        dist_km = haversine_km(
                            center[0], center[1], item.cell.lat, item.cell.lng
                        )
                        phase = 1 if item.term.casefold() in phase1_keys else 2
                        priority = cell_priority(
                            parent_new_ratio,
                            item.cell.depth,
                            dist_km,
                            radius_km,
                            phase=phase,
                            term_rank=term_rank_map.get(item.term.casefold(), 0.0),
                        )
                        frontier.push(item, priority)

                enqueue(initial_queries, 1.0)
                cards: list[dict] = []
                search_progress = 0.0
                search_t0 = time.monotonic()
                while frontier:
                    if stop.is_set():
                        stopped = True
                        break
                    if max_queries and cell_stats["executed"] >= max_queries:
                        budget_stopped = True
                        events.put(
                            Event(
                                "log",
                                f"Orçamento atingido ({max_queries} buscas); "
                                "indo para o detalhe.",
                            )
                        )
                        frontier.clear()
                        break
                    query = frontier.pop()
                    if term_stats.is_dead(query.term):
                        continue
                    if cold_cells.is_cold(query.cell.key, query.term, phase1):
                        continue
                    cell_key_str = _cell_key_str(query.cell)
                    run_key = (query.term.casefold(), cell_key_str)
                    if run_key in completed_runs:
                        cell_stats["resumed"] += 1
                        prev = completed_runs[run_key]
                        prev_cards = int(prev.get("n_cards") or 0)
                        prev_new = int(prev.get("n_new") or 0)
                        prev_ratio = (prev_new / prev_cards) if prev_cards else 0.0
                        prev_saturated = (
                            bool(prev.get("capped")) or prev_cards >= SATURATION
                        )
                        if (
                            query.term.casefold() in phase1_keys
                            and phase2
                            and prev_saturated
                        ):
                            enqueue(phase2_for(query.cell), prev_ratio)
                        if (
                            query.cell.depth < 4
                            and prev_saturated
                            and not bool(prev.get("exhausted"))
                            and prev_cards > 0
                            and prev_ratio >= 0.15
                        ):
                            enqueue(_child_queries(query.term, query.cell), prev_ratio)
                        emit_stats()
                        continue
                    if run_key in recent_cells:
                        cell_stats["cached_skipped"] += 1
                        emit_stats()
                        continue
                    cell_stats["executed"] += 1
                    record = {
                        **query.as_dict(),
                        "found": 0,
                        "error": "",
                        "exhausted": False,
                        "capped": False,
                        "subdivided": False,
                    }
                    query_records.append(record)
                    events.put(
                        Event(
                            "log",
                            f"Busca {cell_stats['executed']}/{cell_stats['executed'] + len(frontier)} "
                            f"«{query.term}».",
                        )
                    )
                    cell_t0 = time.monotonic()
                    is_phase1 = query.term.casefold() in phase1_keys
                    max_cards = 120 if is_phase1 else 60
                    if cell_stats["executed"] > 1 and query_delay:
                        low, high = query_delay
                        if high > 0:
                            await asyncio.sleep(random.uniform(low, high))
                    try:
                        result = await _scrape_cell(
                            page,
                            query,
                            stop,
                            events,
                            max_cards=max_cards,
                            cap_is_exhausted=not is_phase1,
                        )
                    except Exception as exc:
                        result = CellResult(
                            [], error=f"falha na célula: {exc}"[:300]
                        )
                    cell_ms = round((time.monotonic() - cell_t0) * 1000)
                    if result.blocked:
                        record["error"] = result.error
                        telemetry.record_cell(
                            query.term,
                            cell_key_str,
                            0,
                            0,
                            True,
                            False,
                            cell_ms,
                            blocked=result.blocked,
                        )
                        concurrency.on_block()
                        if breaker.record_block():
                            blocked_stopped = True
                            events.put(
                                Event(
                                    "log",
                                    "Google limitou as consultas. Tente novamente "
                                    "mais tarde ou use a Places API.",
                                )
                            )
                            frontier.clear()
                            break
                        delay = backoff.failure()
                        events.put(
                            Event(
                                "log",
                                f"Bloqueio detectado ({result.blocked}); pausando "
                                f"{delay:.1f}s e reduzindo workers para {concurrency.current}.",
                            )
                        )
                        dist_km = haversine_km(
                            center[0], center[1], query.cell.lat, query.cell.lng
                        )
                        frontier.requeue(
                            query,
                            cell_priority(
                                0.5,
                                query.cell.depth,
                                dist_km,
                                radius_km,
                                phase=1 if is_phase1 else 2,
                            ),
                        )
                        slept = 0.0
                        while slept < delay and not stop.is_set():
                            step = min(0.5, delay - slept)
                            await asyncio.sleep(step)
                            slept += step
                        emit_stats()
                        continue
                    backoff.success()
                    breaker.record_success()
                    record["found"] = len(result.cards)
                    record["exhausted"] = result.exhausted
                    record["capped"] = result.capped
                    if result.error:
                        record["error"] = result.error
                        events.put(
                            Event(
                                "log",
                                f"Sem resultados em «{query.term}» "
                                f"({result.error}).",
                            )
                        )
                    if result.cards:
                        store.cache_cards(result.cards)
                    elif not result.error and query.term.casefold() in phase1_keys:
                        cold_cells.mark_cold(query.cell.key, query.term)
                    found_raw += len(result.cards)
                    cards.extend(result.cards)
                    found = len(cards)

                    current_ids = {
                        key
                        for card in result.cards
                        if (key := card_key(card))
                    }
                    new_count = len(current_ids - seen_card_ids)
                    new_ratio = (new_count / len(current_ids)) if current_ids else 0.0
                    elapsed = max(time.monotonic() - search_t0, 0.1)
                    avg_sec = elapsed / max(cell_stats["executed"], 1)
                    eta_sec = int(avg_sec * len(frontier))
                    eta_str = (
                        f"{eta_sec // 3600}h{(eta_sec % 3600) // 60:02d}m"
                        if eta_sec >= 3600
                        else f"{eta_sec // 60}m{eta_sec % 60:02d}s"
                    )
                    events.put(
                        Event(
                            "log",
                            f"+{new_count} novo(s) (de {len(result.cards)} na célula · "
                            f"{len(seen_card_ids) + new_count} único(s)) · "
                            f"{new_ratio:.0%} novidade · ETA {eta_str}.",
                        )
                    )
                    cell_error = (
                        "interrompido"
                        if stop.is_set() and not result.error
                        else result.error
                    )
                    store.record_cell_run(
                        capture_id,
                        query.term,
                        cell_key_str,
                        len(result.cards),
                        new_count,
                        result.exhausted,
                        result.capped,
                        cell_error,
                    )
                    subdivide = should_subdivide(
                        result.cards,
                        result.exhausted,
                        result.capped,
                        query.cell.depth,
                        seen_card_ids,
                        saturation=SATURATION,
                    )
                    seen_card_ids.update(current_ids)
                    yield_monitor.record(new_count, len(current_ids))
                    term_stats.record(query.term, new_count, len(current_ids))
                    telemetry.record_cell(
                        query.term,
                        cell_key_str,
                        len(result.cards),
                        new_count,
                        result.exhausted,
                        result.capped,
                        cell_ms,
                    )
                    telemetry.record_yield(yield_monitor.ratio())
                    if result.noisy:
                        term_stats.mark_noisy(query.term)
                    saturated_cell = (
                        not result.noisy
                        and (result.capped or len(result.cards) >= SATURATION)
                    )
                    if is_phase1 and phase2 and saturated_cell:
                        enqueue(phase2_for(query.cell), new_ratio)
                    if subdivide and not result.noisy:
                        cell_stats["saturated"] += 1
                        enqueue(_child_queries(query.term, query.cell), new_ratio)
                        record["subdivided"] = True
                        cell_stats["subdivided"] += 1
                        events.put(
                            Event(
                                "log",
                                f"Célula saturada "
                                f"({len(result.cards)}); "
                                "subdividida em 4.",
                            )
                        )

                    if yield_monitor.should_stop():
                        yield_stopped = True
                        events.put(
                            Event(
                                "log",
                                "Retorno decrescente: últimas consultas "
                                f"trouxeram {yield_monitor.ratio():.1%} de "
                                "lugares novos; indo para o detalhe.",
                            )
                        )
                        frontier.clear()

                    done_queries = cell_stats["executed"] + cell_stats["resumed"]
                    total_hint = max(done_queries + len(frontier), 1)
                    search_progress = max(
                        search_progress,
                        min(0.6, 0.6 * done_queries / total_hint),
                    )
                    events.put(Event("progress", search_progress))
                    emit_stats()

                if stop.is_set():
                    stopped = True

                if resume_id or cell_stats["cached_skipped"]:
                    cards.extend(store.cached_cards(0.0, 0))
                cards = _dedupe_cards(cards)
                store.cache_cards(cards)
                found, candidates, detail_skipped = _prepare_pending(
                    cards,
                    store,
                    min_rating,
                    min_reviews,
                    center,
                    radius_km,
                    discarded,
                    cell_stats,
                    events,
                )
                events.put(
                    Event(
                        "log",
                        f"Coletados {found} local(is) único(s) dentro do "
                        f"raio de {radius_km:g} km, de {found_raw} "
                        "resultado(s) bruto(s).",
                    )
                )
                emit_stats()

                await _enrich_and_save(
                    context,
                    candidates,
                    store,
                    min_rating,
                    min_reviews,
                    whatsapp_mode,
                    events,
                    stop,
                    discarded,
                    counters,
                    emit_stats,
                    progress_base=0.6,
                    telemetry=telemetry,
                    concurrency=concurrency,
                    target_city=target_city,
                )
            except Exception:
                await _save_debug(page, events, base_dir=store.db_path.parent)
                raise
            finally:
                try:
                    await page.close()
                except Exception:
                    pass
                try:
                    await context.close()
                except Exception:
                    pass
        finally:
            try:
                await browser.close()
            except Exception:
                pass
            if owns_telemetry:
                telemetry.close()

    if stop.is_set():
        stopped = True
    stats = snapshot()
    stats["stopped"] = stopped
    if capture_id is not None:
        store.finish_capture(capture_id, stats)
    else:
        store.record_capture(params, stats)
    events.put(Event("stats", stats))
    events.put(Event("progress", 1.0))
    events.put(
        Event(
            "log",
            f"Concluído: {counters['new']} novo(s), {counters['dup']} duplicado(s), "
            f"{sum(discarded.values())} descartado(s) de {found}.",
        )
    )
    return stats
