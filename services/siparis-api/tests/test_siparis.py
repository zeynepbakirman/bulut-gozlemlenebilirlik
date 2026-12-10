import pathlib
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import app as siparis_app  # noqa: E402


class SahteYanit:
    def __init__(self, status_code, govde):
        self.status_code = status_code
        self._govde = govde

    def json(self):
        return self._govde


@pytest.fixture
def istemci(monkeypatch):
    cagrilar = []

    def sahte_get(url, params=None, headers=None, timeout=None):
        cagrilar.append(("stok", headers))
        if (headers or {}).get("X-Hata-Enjeksiyonu") == "stok":
            return SahteYanit(500, {})
        return SahteYanit(200, {"stokta_var": params["urun_id"] != "tukendi"})

    def sahte_post(url, json=None, headers=None, timeout=None):
        cagrilar.append(("odeme", headers))
        if (headers or {}).get("X-Hata-Enjeksiyonu") == "odeme":
            return SahteYanit(500, {})
        return SahteYanit(200, {"odeme_no": "ODM-TEST"})

    monkeypatch.setattr(siparis_app.requests, "get", sahte_get)
    monkeypatch.setattr(siparis_app.requests, "post", sahte_post)
    c = TestClient(siparis_app.app, raise_server_exceptions=False)
    c.cagrilar = cagrilar
    return c


def test_ana_sayfa(istemci):
    assert "Sipariş ver" in istemci.get("/").text


def test_basarili_siparis(istemci):
    yanit = istemci.post("/api/siparis", json={"urun_id": "kitap-001", "adet": 2})
    assert yanit.status_code == 200
    govde = yanit.json()
    assert govde["durum"] == "onaylandi"
    assert govde["tutar"] == 240.0
    assert [c[0] for c in istemci.cagrilar] == ["stok", "odeme"]


def test_stok_yok_409(istemci):
    assert istemci.post("/api/siparis", json={"urun_id": "tukendi"}).status_code == 409


@pytest.mark.parametrize("hedef,beklenen", [("api", 500), ("stok", 502), ("odeme", 502)])
def test_hata_enjeksiyonu(istemci, hedef, beklenen):
    yanit = istemci.post("/api/siparis", json={"urun_id": "kitap-001"}, headers={"X-Hata-Enjeksiyonu": hedef})
    assert yanit.status_code == beklenen


def test_hata_basligi_alt_servislere_iletilir(istemci):
    istemci.post("/api/siparis", json={"urun_id": "kitap-001"}, headers={"X-Hata-Enjeksiyonu": "yavas"})
    assert all(h.get("X-Hata-Enjeksiyonu") == "yavas" for _, h in istemci.cagrilar)
