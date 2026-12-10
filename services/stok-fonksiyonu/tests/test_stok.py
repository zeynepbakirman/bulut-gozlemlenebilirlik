import json
import pathlib
import sys

import azure.functions as func
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import function_app  # noqa: E402

# v2 programlama modelinde dekoratör, fonksiyonu bir "builder" nesnesine sarar
stok_kontrol = function_app.stok_kontrol.build().get_user_function()


def _istek(params, headers=None):
    return func.HttpRequest(method="GET", url="/api/stok", params=params, headers=headers or {}, body=b"")


def test_stokta_var():
    yanit = stok_kontrol(_istek({"urun_id": "kitap-001", "adet": "2"}))
    assert yanit.status_code == 200
    govde = json.loads(yanit.get_body())
    assert govde["stokta_var"] is True


def test_stok_yetersiz():
    govde = json.loads(stok_kontrol(_istek({"urun_id": "canta-004", "adet": "50"})).get_body())
    assert govde["stokta_var"] is False


def test_gecersiz_adet():
    assert stok_kontrol(_istek({"urun_id": "kitap-001", "adet": "abc"})).status_code == 400


def test_hata_enjeksiyonu_istisna_firlatir():
    with pytest.raises(function_app.StokServisiHatasi):
        stok_kontrol(_istek({"urun_id": "kitap-001"}, {"X-Hata-Enjeksiyonu": "stok"}))
