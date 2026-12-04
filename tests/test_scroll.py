import asyncio

from app.services.maps_scraper import _wait_for_growth


class _FakePage:
    def __init__(self, counts):
        self._counts = list(counts)

    def locator(self, _selector):
        return self

    async def count(self):
        if len(self._counts) > 1:
            return self._counts.pop(0)
        return self._counts[0]


def test_wait_for_growth_returns_as_soon_as_feed_grows():
    page = _FakePage([1, 2, 3])
    assert asyncio.run(_wait_for_growth(page, 1, timeout=5.0)) == 2


def test_wait_for_growth_returns_before_on_timeout():
    page = _FakePage([1])
    assert asyncio.run(_wait_for_growth(page, 1, timeout=0.01)) == 1
