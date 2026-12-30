"""Pencere uygulaması: gerçek sunucu, sahte Vast.ai."""
import http.client
import json
import socket
import sys
import time
from urllib.parse import urlsplit

import pytest
from conftest import KOK, WINDOWS, bekle, teklif
from test_akis import temiz


class Sayfa:
    """Tarayıcıdaki sayfanın yaptığı istekler."""
    def __init__(self, o, **k):
        self.o = o
        adres = o.tmp / "adres"
        adres.unlink(missing_ok=True)
        self.p = o.surec("pencere", "--acma", str(adres), **k)
        assert bekle(lambda: adres.exists() and "#" in adres.read_text(), 30), "pencere sunucusu açılmadı"
        u = urlsplit(adres.read_text())
        self.port, self.kod = u.port, u.fragment
        self.jeton = self("giris", kod=self.kod)["jeton"]
        self.canli = self.ac("canli")
        assert self.canli.read(1) == b"."

    def ac(self, ad, veri=None, yontem="POST", **baslik):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.request(yontem, "/api/" + ad if yontem == "POST" else ad, json.dumps(veri or {}).encode(),
                  {"X-Jeton": getattr(self, "jeton", ""), **baslik})
        y = c.getresponse()
        y.baglanti = c
        return y

    def __call__(self, ad, kod=None, bekle_kod=200, **veri):
        y = self.ac(ad, veri | ({"kod": kod} if kod else {}))
        v = json.loads(y.read())
        assert y.status == bekle_kod, (y.status, v)
        return v

    def kapat(self):
        self.canli.baglanti.sock and self.canli.baglanti.sock.shutdown(socket.SHUT_RDWR)
        self.canli.close()
        self.canli.baglanti.close()

    def hazirla(self, model="qwen3:32b"):
        t = self("ara", model=model)["teklifler"][0]
        self("baslat", model=model, teklif=t["id"], tavan=t["tavan"])
        assert bekle(lambda: self("durum")["ilerleme"]["durum"] != "calisiyor", 40)
        return self("durum")


@pytest.fixture
def s(o):
    o.ayar_dizini.mkdir(parents=True)
    (o.ayar_dizini / "config.json").write_text(json.dumps({"yerel_port": o.port}))
    sayfa = Sayfa(o)
    yield sayfa
    sayfa.p.kill()


def test_yabanci_istekler_reddedilir(o, s):
    yerel = f"127.0.0.1:{s.port}"
    assert s.ac("durum", **{"X-Jeton": "yanlis"}).status == 403
    assert s.ac("durum", **{"X-Jeton": ""}).status == 403
    assert s.ac("durum", Host="kotu.example").status == 403  # DNS yeniden bağlama
    assert s.ac("durum", Origin="https://kotu.example").status == 403
    assert s.ac("durum", Origin=f"http://{yerel}").status == 200
    assert s.ac("giris", {"kod": s.kod}).status == 400  # adresteki kod ikinci kez işe yaramaz
    for yol in ("/api/durum", "/../cli.py", "/sayfa.js/../../cli.py", "/nobetci.sh"):
        assert s.ac(yol, yontem="GET").status == 404
    y = s.ac("/", yontem="GET", **{"X-Jeton": ""})
    assert y.status == 200 and "script-src 'self'" in y.headers["Content-Security-Policy"]
    assert s("olmayan", bekle_kod=404) and s.jeton not in y.read().decode()
    assert o.vast.say("PUT", "/asks/") == 0


def test_kirala_sohbet_uzat_bitir(o, s):
    o.vast.teklifler = [teklif(1, 0.20), teklif(2, 0.30)]
    d = s.hazirla()
    assert d["acik"] and d["oturum"]["asama"] == "hazir" and d["tunel"] and d["oturum"]["yerel_port"] == o.port
    assert d["ilerleme"]["adim"] == 5 and "api_key" not in json.dumps(d) and "test-anahtari" not in json.dumps(d)
    assert s("durum", tam=True)["gpu"]["vram_toplam_mib"] == 24576

    y = s.ac("sohbet", {"mesajlar": [{"role": "user", "content": "selam ğüş"}]})
    satirlar = [json.loads(x) for x in y.read().splitlines()]
    assert "".join(x["message"]["content"] for x in satirlar) == "1. mesaj: selam ğüş" and satirlar[-1]["done"]
    (o.makine_dizini / "sohbet_hata").touch()
    assert "model cok buyuk" in s("sohbet", mesajlar=[], bekle_kod=400)["hata"]

    assert s("uzat", saat=1)["bitis"] == pytest.approx(d["oturum"]["bitis"] + 3600, abs=1)
    assert "sınır" in s("uzat", saat=20, bekle_kod=400)["hata"]
    assert "anahtar silinemez" in s("anahtar_sil", bekle_kod=400)["hata"]
    s("bitir")
    assert bekle(lambda: not s("durum")["acik"]) and temiz(o)
    assert s("durum")["kapanis"] == "sen bitirdin"


def test_sohbeti_durdurmak_modeli_de_durdurur(o, s):
    s.hazirla()
    (o.makine_dizini / "yanit").write_text("a" * 6000)
    (o.makine_dizini / "yanit_bekle").write_text("0.02")
    y = s.ac("sohbet", {"mesajlar": [{"role": "user", "content": "x"}]})
    y.read(50)
    y.close()
    y.baglanti.close()
    assert bekle(lambda: (o.makine_dizini / "sohbet_kesildi").exists(), 8)


def test_iptal(o, s):
    o.vast.durumlar = ["loading"]
    t = s("ara", model="qwen3:32b")["teklifler"][0]
    s("baslat", model="qwen3:32b", teklif=t["id"], tavan=t["tavan"])
    assert bekle(lambda: s("durum")["ilerleme"].get("adim") == 2)
    s("iptal")
    assert bekle(lambda: s("durum")["ilerleme"]["durum"] == "hata")
    assert "açık makine kalmadı" in s("durum")["ilerleme"]["hata"] and temiz(o)


def test_dolu_portta_siradaki_kullanilir(o, s):
    with socket.create_server(("127.0.0.1", o.port)):
        d = s.hazirla()
        assert o.port < d["oturum"]["yerel_port"] <= o.port + 20 and d["tunel"]
        y = s.ac("sohbet", {"mesajlar": [{"role": "user", "content": "x"}]})
        assert y.status == 200 and b'"done":true' in y.read()


def test_hatalar_komut_onermez(o, s):
    assert "Önce bir model" in s("ara", bekle_kod=400)["hata"]
    assert "Geçersiz model" in s("ara", model="--evet", bekle_kod=400)["hata"]
    assert "Önce listeden" in s("baslat", model="qwen3:32b", bekle_kod=400)["hata"]
    o.vast.teklifler = []
    hata = s("ara", model="qwen3:32b", bekle_kod=400)["hata"]
    assert "Şu an uygun makine yok" in hata and "--" not in hata
    assert "Hazır bir model yok" in s("sohbet", bekle_kod=400)["hata"]
    assert s("ayar", max_oturum_usd=2)["max_oturum_usd"] == 2
    assert s("ayar", max_oturum_usd="çok", bekle_kod=400) and s("ayar", imaj="kotu/imaj", bekle_kod=400)
    assert s("ac", ne="https://kotu.example", bekle_kod=400)
    assert o.vast.say("PUT", "/asks/") == 0


def test_baska_islem_surerken_anlasilir_hata(o, s):
    o.vast.durumlar = ["loading"]
    p = o.surec("baslat", "qwen3:32b", "--evet", "--port", str(o.port), BULUT_MODEL_HIZ="0.05")
    assert bekle(lambda: o.vast.makineler)
    assert "Başka bir bulut-model komutu" in s("bitir", bekle_kod=400)["hata"]
    s("iptal")
    p.communicate(timeout=60)
    assert temiz(o)


def test_anahtar_kaydet_ve_sil(o):
    s = Sayfa(o, VAST_API_KEY="")
    try:
        assert s("durum")["anahtar"] is False
        assert "401" in s("kur", anahtar="yanlis", bekle_kod=400)["hata"] and s("durum")["anahtar"] is False
        assert s("kur", anahtar=" test-anahtari\n") == {"kredi": 10.0}
        assert s("durum", tam=True)["kredi"] == 10.0
        s("anahtar_sil")
        assert s("durum")["anahtar"] is False
    finally:
        s.p.kill()


def test_pencere_kapaninca_program_kapanir_oturum_surer(o, s):
    s.hazirla()
    s.kapat()
    basla = time.time()
    assert s.p.wait(timeout=25) == 0 and time.time() - basla > 5  # sayfa yenilemeye zaman tanır
    cikti = s.p.stdout.read()
    assert WINDOWS or "Bulut modeli açık kaldı" in cikti
    assert o.vast.makineler and o.bekci_var() and o.tuneller()


@pytest.mark.skipif(WINDOWS, reason="Windows'ta gerçek .exe sınanıyor")
def test_paketlenmis_program_gibi(o):
    """.exe'de Python yorumlayıcısı yoktur: program kendini argümanla yeniden açar, bekçi numarasını kendi yazar."""
    exe = o.tmp / "BulutModel"
    exe.write_text(f"""#!{sys.executable}
import sys
sys.path.insert(0, {str(KOK)!r})
sys.frozen, sys.executable = True, __file__
from bulut_model.cli import ana
sys.exit(ana())
""")
    exe.chmod(0o755)
    o.ayar_dizini.mkdir(parents=True)
    (o.ayar_dizini / "config.json").write_text(json.dumps({"yerel_port": o.port}))
    s = Sayfa(o, program=[str(exe)])
    try:
        d = s.hazirla()
        assert d["oturum"]["asama"] == "hazir" and d["tunel"] and o.bekci_var()
        s("bitir")
        assert bekle(lambda: not s("durum")["acik"]) and temiz(o)
        assert not o.bekci_var() and not o.tuneller()
    finally:
        s.p.kill()
