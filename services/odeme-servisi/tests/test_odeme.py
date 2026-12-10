import pathlib
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import main  # noqa: E402

istemci = TestClient(main.app, raise_server_exceptions=False)


def test_saglik():
    assert istemci.get("/saglik").json()["durum"] == "ok"


def test_basarili_odeme():
    yanit = istemci.post("/odeme", json={"siparis_id": "s1", "tutar": 120})
    assert yanit.status_code == 200
    assert yanit.json()["odeme_no"].startswith("ODM-")


def test_hata_enjeksiyonu_500_dondurur():
    yanit = istemci.post("/odeme", json={"siparis_id": "s2", "tutar": 10}, headers={"X-Hata-Enjeksiyonu": "odeme"})
    assert yanit.status_code == 500


def test_gecersiz_tutar_422():
    assert istemci.post("/odeme", json={"siparis_id": "s3", "tutar": -5}).status_code == 422
