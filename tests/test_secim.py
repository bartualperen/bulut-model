import pytest
from conftest import teklif

from bulut_model import ayar, oturum, secim, uzak
from bulut_model.ayar import Hata

BOYUT = 20_201_252_068  # qwen3:32b


@pytest.fixture(autouse=True)
def yalitim(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "c"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "s"))
    monkeypatch.delenv("VAST_API_KEY", raising=False)


def sec(teklifler, butce=3.0, **k):
    a = ayar.yukle(**k)
    vram, disk = secim.gereken(BOYUT, a["baglam"])
    return [t["id"] for t in secim.sirala(teklifler, a, vram, disk, BOYUT, butce)]


def test_20gb_model_24gb_karta_sigar_uzun_baglam_sigmaz():
    assert sec([teklif(1), teklif(2, gpu_ram=16384)]) == [1]
    assert sec([teklif(1), teklif(2, gpu_ram=49152)], baglam=32768) == [2]


@pytest.mark.parametrize("bozuk", [
    {"dph_total": 0.61}, {"dph_total": 0}, {"dph_total": -1}, {"dph_total": None}, {"num_gpus": 2},
    {"reliability": 0.9}, {"inet_down": 50}, {"disk_space": 20}, {"rentable": False}, {"gpu_ram": "x"},
    {"gpu_mem_bw": 346.0, "compute_cap": 610}, {"compute_cap": 700}, {"driver_vers": 535_309_001}, {"driver_vers": None}, {"gpu_mem_bw": None}])
def test_sunucu_filtresine_guvenmez(bozuk):
    assert sec([teklif(1, **bozuk)]) == []


def test_haric_ulke():
    (ayar.ayar_dizini()).mkdir(parents=True)
    (ayar.ayar_dizini() / "config.json").write_text('{"haric_ulkeler": ["cn"]}')
    assert sec([teklif(1, geolocation="Guangdong, CN"), teklif(2)]) == [2]


def test_trafik_ucreti_siralamaya_girer():
    assert sec([teklif(1, 0.20, inet_down_cost=0.05), teklif(2, 0.22)]) == [2, 1]


def test_butce_sureyi_kisaltir():
    t = teklif(1, 0.50)
    saat = secim.azami_saat(t, BOYUT, 10, 2.0)
    assert saat * 0.50 + secim.indirme_usd(t, BOYUT) == pytest.approx(2.0)
    assert sec([t], butce=0.1) == []


@pytest.mark.parametrize("ad", ["a b", "-x", "../x", "a/b/c", "x;rm", "", "a:b:c"])
def test_gecersiz_model_adi(ad):
    with pytest.raises(Hata):
        secim.model_ayir(ad)


@pytest.mark.parametrize("icerik", ['{"max_saatlk_usd": 1}', '{"saat": "3"}', '{"saat": -1}', '{"saat": NaN}',
                                    "[]", "{", '{"haric_ulkeler": "CN"}', '{"bosta_dakika": true}'])
def test_bozuk_ayar_sessizce_gecilmez(icerik):
    ayar.ayar_dizini().mkdir(parents=True)
    (ayar.ayar_dizini() / "config.json").write_text(icerik)
    with pytest.raises(Hata):
        ayar.yukle()


def test_test_adresi_baska_sunucu_olamaz(monkeypatch):
    for kotu in ("http://example.com", "http://127.0.0.1@example.com", "http://127.0.0.1.example.com"):
        monkeypatch.setenv("BULUT_MODEL_API", kotu)
        with pytest.raises(Hata):
            ayar.api_adresi()


def test_acik_izinli_anahtar_reddedilir():
    ayar.gizli_yaz(ayar.anahtar_dosyasi(), "x")
    assert ayar.api_anahtari() == "x"
    ayar.anahtar_dosyasi().chmod(0o644)
    with pytest.raises(Hata):
        ayar.api_anahtari()


def test_bozuk_oturum_yok_sayilmaz():
    (ayar.durum_dizini() / "oturum.json").write_text("{")
    with pytest.raises(Hata):
        oturum.acik()


def test_ssh_adresi_secenek_olamaz():
    assert uzak.ssh_adresleri({"ssh_host": "-oProxyCommand=x", "ssh_port": 22}) == []
    assert uzak.ssh_adresleri({"ssh_host": "ssh4.vast.ai", "ssh_port": 1, "ports": None}) == [("ssh4.vast.ai", 1)]


def test_acilis_betigi_sinirin_altinda_ve_gercek_adrese_gider():
    b = uzak.acilis_betigi("ssh-ed25519 " + "A" * 68 + " bulut-model", 259200, 14400, 86400, 1048576)
    assert len(b) <= 4048 and "https://console.vast.ai/api/v0/instances/$CONTAINER_ID/" in b
    assert "@" not in b.replace("$@", "")
