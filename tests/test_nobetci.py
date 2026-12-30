"""Makine içindeki nöbetçi tek başına: yerel bilgisayar kapalıyken de silmeli."""
import time

import pytest
from conftest import bekle

from bulut_model import uzak

ANAHTAR = "ssh-ed25519 " + "A" * 68 + " bulut-model"


@pytest.fixture
def ac(o, monkeypatch):
    monkeypatch.setenv("BULUT_MODEL_API", o.vast.adres)

    def _ac(sure=600, kurulum=600, bosta=600, hazir=False):
        o.vast.durumlar = ["running"]
        o.vast.kirala(1, {"label": "bulut-model-x", "onstart": uzak.acilis_betigi(ANAHTAR, sure, kurulum, bosta, 8192)})
        if hazir:
            (o.makine_dizini / "bm").mkdir()
            (o.makine_dizini / "bm/hazir").touch()
        o.vast.makine_istegi("GET", 1001, None)
        return o
    return _ac


def neden(o):
    return (o.makine_dizini / "bm/durum").read_text().strip()


def silindi(o, sure=8):
    return bekle(lambda: not o.vast.makineler, sure)


def test_sure_dolunca_siler(ac):
    o = ac(sure=2, hazir=True)
    assert silindi(o) and neden(o) == "siliniyor sure"


def test_kurulum_yarim_kalirsa_siler(ac):
    o = ac(kurulum=2)
    assert silindi(o) and neden(o) == "siliniyor kurulum"


def test_bosta_kalinca_siler(ac):
    o = ac(bosta=2, hazir=True)
    assert silindi(o) and neden(o) == "siliniyor bosta"


def test_kullanilirken_silmez_yoklama_saymaz(ac):
    o = ac(bosta=3, hazir=True)
    gunluk = o.makine_dizini / "bm/ollama.log"
    assert bekle(gunluk.exists)
    for _ in range(10):  # sohbet sürüyor
        with gunluk.open("a") as f:
            f.write('[GIN] 2026/12/30 | 200 | 1s | 127.0.0.1 | POST     "/api/chat"\n')
        time.sleep(0.5)
    assert o.vast.makineler
    son = time.time() + 8
    while o.vast.makineler and time.time() < son:  # Ollama Manager yalnızca durum soruyor
        with gunluk.open("a") as f:
            f.write('[GIN] 2026/12/30 | 200 | 1s | 127.0.0.1 | GET      "/api/ps"\n')
        time.sleep(0.2)
    assert not o.vast.makineler


def test_uzun_yanit_sirasinda_silmez(ac):
    (o_gpu := ac(bosta=2, hazir=True))
    (o_gpu.makine_dizini / "gpu").write_text("97\n")
    time.sleep(4)
    assert o_gpu.vast.makineler


def test_silme_bozuksa_vazgecmez(ac):
    o = ac(sure=1, hazir=True)
    o.vast.silme_bozuk = 8
    assert silindi(o, 15)
    assert any(y == "PUT" and g == {"state": "stopped"} for y, _, g, _ in o.vast.istekler)


def test_bozuk_sure_dosyasi_sonsuza_kadar_acik_birakmaz(ac, o):
    (o.makine_dizini / "bm").mkdir()
    (o.makine_dizini / "bm/bitis").write_text("bozuk")
    ac(sure=2)
    assert silindi(o)


def test_yeniden_baslama_sureyi_uzatmaz(ac, o):
    (o.makine_dizini / "bm").mkdir()
    (o.makine_dizini / "bm/bitis").write_text(str(int(time.time()) - 5))
    ac(sure=600)
    assert silindi(o)
