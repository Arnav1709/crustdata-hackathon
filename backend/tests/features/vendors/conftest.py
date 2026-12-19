import copy
import json
import time

import httpx
import pytest

from app.config import settings
from app.features.vendors import search

BASE = "https://api.crustdata.com"


class FakeCrustdata:
    """respx routes serving the recorded-shape fixture; `near` caps the 30 km company page."""

    def __init__(self, router):
        self.data = search.load_fixture()
        self.near: int | None = None
        self.latency = 0.0
        self.fail: dict[str, int] = {}  # path → number of upcoming calls answered 429
        self.bodies: dict[str, list[dict]] = {}
        for path in (search.COMPANY_SEARCH, search.PERSON_SEARCH, search.CONTACT_ENRICH):
            router.post(BASE + path).mock(side_effect=self._handler(path))

    def _handler(self, path):
        def respond(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            self.bodies.setdefault(path, []).append(body)
            if self.latency:
                time.sleep(self.latency)
            if self.fail.get(path):
                self.fail[path] -= 1
                return httpx.Response(429, json={"error": {"type": "rate_limit_error"}})
            data = copy.deepcopy(search.from_fixture(self.data, path, body))
            if path == search.COMPANY_SEARCH and self.near is not None:
                radius = body["filters"]["conditions"][0]["value"]["distance"]
                if radius == search.RADII_KM[0]:
                    data["companies"] = data["companies"][: self.near]
            credits = {search.COMPANY_SEARCH: 0.36, search.PERSON_SEARCH: 2.53}.get(path, 2.0)
            return httpx.Response(200, json=data, headers={"x-credits-used": str(credits)})

        return respond

    def calls(self, path: str | None = None) -> int:
        if path:
            return len(self.bodies.get(path, []))
        return sum(len(v) for v in self.bodies.values())


@pytest.fixture
def crust(no_network, monkeypatch):
    monkeypatch.setattr(settings, "CRUSTDATA_API_KEY", "test-crust-key")
    return FakeCrustdata(no_network)


@pytest.fixture
def paracetamol(make_product):
    return make_product(name="Paracetamol 500mg", stock_qty=8, unit_cost=11.0, order_qty=200)
