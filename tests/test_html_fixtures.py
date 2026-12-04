import asyncio
import queue
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

from app.services.maps_scraper import (
    END_TEXTS,
    SELECTORS,
    _center_from_page,
    _handle_consent,
    _parse_card,
    _read_detail,
    _single_result_card,
)

FIXTURES = Path(__file__).parent / "fixtures"


@dataclass
class _Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["_Node"] = field(default_factory=list)
    parent: "_Node | None" = None
    text_parts: list[str] = field(default_factory=list)

    def inner_text(self) -> str:
        parts = list(self.text_parts)
        for child in self.children:
            txt = child.inner_text()
            if txt:
                parts.append(txt)
        return " ".join(p.strip() for p in parts if p.strip())

    def walk(self):
        for child in self.children:
            yield child
            yield from child.walk()


class _DOMParser(HTMLParser):
    VOID = {"meta", "link", "br", "hr", "img", "input"}

    def __init__(self):
        super().__init__()
        self.root = _Node("document")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = _Node(
            tag=tag.lower(),
            attrs={k.lower(): (v or "") for k, v in attrs},
            parent=self.stack[-1],
        )
        self.stack[-1].children.append(node)
        if tag.lower() not in self.VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for idx in range(len(self.stack) - 1, 0, -1):
            if self.stack[idx].tag == tag:
                del self.stack[idx:]
                break

    def handle_data(self, data):
        if data.strip():
            self.stack[-1].text_parts.append(data)


def _parse_dom(html: str) -> _Node:
    parser = _DOMParser()
    parser.feed(html)
    return parser.root


def _matches_selector(node: _Node, selector: str) -> bool:
    sel = selector.strip()
    has_text = re.search(r':has-text\("([^"]+)"\)', sel)
    if has_text:
        needle = has_text.group(1).casefold()
        if needle not in node.inner_text().casefold():
            return False
        sel = re.sub(r':has-text\("[^"]+"\)', "", sel)

    attr_matches = re.findall(r'\[([^\]=*^]+)(\^=|\*=|=)"([^"]*)"\]', sel)
    sel_clean = re.sub(r'\[[^\]]+\]', "", sel)

    if "." in sel_clean:
        tag_part, _, cls_part = sel_clean.partition(".")
        if tag_part and node.tag != tag_part.lower():
            return False
        classes = node.attrs.get("class", "").split()
        if cls_part not in classes:
            return False
    elif sel_clean:
        if node.tag != sel_clean.lower():
            return False

    for attr, op, val in attr_matches:
        actual = node.attrs.get(attr.lower(), "")
        if op == "=" and actual != val:
            return False
        if op == "^=" and not actual.startswith(val):
            return False
        if op == "*=" and val not in actual:
            return False
    return True


class _FixtureLocator:
    def __init__(self, nodes: list[_Node], page: "_FixturePage"):
        self._nodes = nodes
        self._page = page

    @property
    def first(self) -> "_FixtureLocator":
        return _FixtureLocator(self._nodes[:1], self._page)

    async def count(self) -> int:
        return len(self._nodes)

    async def is_visible(self) -> bool:
        return bool(self._nodes)

    async def click(self, timeout: int = 0) -> None:
        if self._nodes:
            self._page.clicked.append(self._nodes[0].inner_text())

    async def inner_text(self) -> str:
        return self._nodes[0].inner_text() if self._nodes else ""

    async def get_attribute(self, name: str) -> str | None:
        if not self._nodes:
            return None
        return self._nodes[0].attrs.get(name.lower())


class _FixturePage:
    def __init__(self, fixture_name: str, url: str = "https://www.google.com/maps"):
        html = (FIXTURES / fixture_name).read_text(encoding="utf-8")
        self.root = _parse_dom(html)
        self.url = url
        self.clicked: list[str] = []

    def locator(self, selector: str) -> _FixtureLocator:
        matches = [n for n in self.root.walk() if _matches_selector(n, selector)]
        return _FixtureLocator(matches, self)

    async def evaluate(self, _script: str):
        return self.url


def test_fixture_search_results_cards_and_end_text():
    page = _FixturePage("search_results.html")
    feed_nodes = page.locator(SELECTORS["feed"])._nodes
    assert len(feed_nodes) == 1
    feed_text = feed_nodes[0].inner_text().casefold()
    assert any(marker in feed_text for marker in END_TEXTS)

    anchors = page.locator(SELECTORS["place_link"])._nodes
    assert len(anchors) == 2

    parsed_cards = []
    for anchor in anchors:
        card_node = anchor.parent
        label = ""
        for node in card_node.walk():
            aria = node.attrs.get("aria-label", "")
            if any(k in aria.lower() for k in ("estrela", "star", "avalia", "review")):
                label = aria
                break
        parsed_cards.append(
            _parse_card(
                {
                    "name": anchor.attrs.get("aria-label", ""),
                    "href": anchor.attrs.get("href", ""),
                    "label": label,
                    "text": card_node.inner_text(),
                }
            )
        )

    assert parsed_cards[0]["nome"] == "Pousada Alto da Serra"
    assert parsed_cards[0]["place_id"] == "0x94cc0a1111111111:0x2222222222222222"
    assert parsed_cards[0]["nota"] == 4.9
    assert parsed_cards[0]["aval"] == 2300
    assert parsed_cards[0]["lat"] == -22.7395
    assert parsed_cards[0]["lng"] == -45.5910

    assert parsed_cards[1]["nome"] == "Hotel Vila Verde"
    assert parsed_cards[1]["nota"] == 4.7
    assert parsed_cards[1]["aval"] == 1200


def test_fixture_place_detail_reads_all_selectors():
    page = _FixturePage(
        "place_detail.html",
        url="https://www.google.com/maps/place/Pousada+Alto+da+Serra/data=!1s0x1:0x2",
    )
    detail = asyncio.run(_read_detail(page))
    assert detail["nome"] == "Pousada Alto da Serra"
    assert detail["nota"] == 4.8
    assert detail["aval"] == 450
    assert detail["tel_raw"] == "(12) 3663-1234"
    assert detail["site"] == "https://pousadaaltodaserra.com.br"
    assert "Campos do Jordão" in detail["endereco"]
    assert detail["cidade"] == "Campos do Jordão"


def test_fixture_single_place_card_and_center():
    page = _FixturePage(
        "single_place.html",
        url="https://www.google.com/maps/place/Chale+Vista+Bela/@-22.7412,-45.5923,17z/data=!1s0x5:0x6",
    )
    card = asyncio.run(_single_result_card(page))
    assert card is not None
    assert card["nome"] == "Chalé Vista Bela"
    assert card["place_id"] == "0x5:0x6"

    coords = asyncio.run(_center_from_page(page))
    assert coords == (-22.7412, -45.5923)


def test_fixture_consent_clicks_accept():
    page = _FixturePage("consent.html", url="https://consent.google.com/m?continue=...")
    events = queue.Queue()
    asyncio.run(_handle_consent(page, events))
    assert page.clicked == ["Rejeitar tudo"]
    assert events.get_nowait().payload == "Consentimento de cookies aceito."


def test_fixture_blocked_sorry_has_no_feed_or_places():
    page = _FixturePage("blocked_sorry.html", url="https://www.google.com/sorry/index")
    assert asyncio.run(page.locator(SELECTORS["feed"]).count()) == 0
    assert asyncio.run(page.locator(SELECTORS["place_link"]).count()) == 0
    assert "tráfego incomum" in page.root.inner_text().casefold()
