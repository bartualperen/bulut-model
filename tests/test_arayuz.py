"""Ollama Manager'ın kullandığı JSON komutları."""
import json
import signal

from conftest import bekle, teklif
from test_akis import temiz

EN = {"BULUT_MODEL_DIL": "en"}


def j(o, *arg, **env):
    kod, cikti = o.calistir(*arg, "--json", **EN, **env)
    return kod, json.loads(cikti.splitlines()[0])


def test_ara_ve_secilen_makine(o):
    o.vast.teklifler = [teklif(1, 0.20), teklif(2, 0.30), teklif(3, 0.32)]
    kod, v = j(o, "ara", "qwen3:32b")
    assert kod == 0 and [t["id"] for t in v["teklifler"]] == [1, 2, 3]
    t = v["teklifler"][1]
    assert t["tavan"] == 0.30 * 1.10 and t["en_cok_usd"] <= 3.0
    o.vast.olustur = {2: (404, "no_such_ask")}
    assert o.baslat("--teklif", "2", "--max-saatlik", str(t["tavan"]))[0] == 0
    # Seçilen kapılınca sınır içindeki sıradaki; en ucuz hiç atlanmaz
    assert next(iter(o.vast.makineler.values()))["veri"]["dph_total"] == 0.20


def test_secilen_makine_kaybolursa_tavan_asilmaz(o):
    o.vast.teklifler = [teklif(5, 0.50)]
    assert o.baslat("--teklif", "2", "--max-saatlik", "0.33")[0] == 1
    assert o.vast.say("PUT", "/asks/") == 0


def test_hatalar_ingilizce_ve_json(o):
    kod, v = j(o, "ara", "yok/model")
    assert kod == 1 and "not in the Ollama library" in v["hata"]
    o.vast.teklifler = []
    assert "No machine fits" in j(o, "ara", "qwen3:32b")[1]["hata"]
    assert "Nothing to cancel" in j(o, "iptal")[1]["hata"]


def test_anahtar_stdin(o):
    import subprocess
    from conftest import KOK
    env = {k: v for k, v in (o.env | EN).items() if k != "VAST_API_KEY"}

    def kur(girdi):
        p = subprocess.run([str(KOK / "bulut-model"), "kur", "--stdin", "--json"], env=env, input=girdi,
                           capture_output=True, text=True, timeout=30)
        return p.returncode, json.loads(p.stdout), p.stdout + p.stderr
    dosya = o.tmp / "c/bulut-model/api_key"
    kod, v, hepsi = kur("yanlis-anahtar\n")
    assert kod == 1 and "401" in v["hata"] and "yanlis" not in hepsi and not dosya.exists()
    assert kur("iki kelime\n")[0] == 1
    assert kur("test-anahtari\n")[:2] == (0, {"kredi": 10.0})
    assert dosya.read_text() == "test-anahtari" and dosya.stat().st_mode & 0o777 == 0o600


def test_ayar_kaydet(o):
    kod, v = j(o, "ayar", "max_saatlik_usd=0.4", "haric_ulkeler=cn, ru")
    assert kod == 0 and v["max_saatlik_usd"] == 0.4 and v["haric_ulkeler"] == ["CN", "RU"]
    assert j(o, "ayar", "saat=0")[0] == 1 and j(o, "ayar", "olmayan=1")[0] == 1
    kod, v = j(o, "ayar", "saat=2")
    assert v["saat"] == 2 and v["max_saatlik_usd"] == 0.4


def test_durum_ilerleme_ve_iptal(o):
    kod, v = j(o, "durum", VAST_API_KEY="")
    assert kod == 0 and v["anahtar"] is False and v["oturum"] is None
    o.vast.durumlar = ["loading"]
    p = o.surec("baslat", "qwen3:32b", "--evet", "--port", str(o.port), **EN, BULUT_MODEL_HIZ="0.05")
    assert bekle(lambda: any(m["sorgu"] > 2 for m in list(o.vast.makineler.values())))
    n = len(o.vast.istekler)
    v = j(o, "durum", "--yerel")[1]
    assert v["ilerleme"]["durum"] == "calisiyor" and "starting" in v["ilerleme"]["metin"] and v["acik"]
    assert not any(y == "GET" and "users" in yol for y, yol, _, _ in o.vast.istekler[n:])
    assert j(o, "iptal")[0] == 0
    p.communicate(timeout=60)
    v = j(o, "durum")[1]
    assert temiz(o) and v["ilerleme"]["durum"] == "hata" and "Cancelled" in v["ilerleme"]["hata"]
    assert v["acik_kalan"] == [] and v["kredi"] == 10.0


def test_silme_surerken_iptal_ikinci_makineyi_engeller(o):
    o.vast.durumlar = ["exited"]
    o.vast.silme_bozuk = 6
    p = o.surec("baslat", "qwen3:32b", "--evet", "--port", str(o.port), **EN, BULUT_MODEL_HIZ="0.05")
    assert bekle(lambda: o.vast.say("DELETE", "") >= 1)
    p.send_signal(signal.SIGTERM)
    cikti, _ = p.communicate(timeout=60)
    assert "Cancelled" in cikti and temiz(o) and o.vast.say("PUT", "/asks/") == 1


def test_olen_kurulum_yarim_gorunur(o):
    o.vast.durumlar = ["loading"]
    p = o.surec("baslat", "qwen3:32b", "--evet", "--port", str(o.port))
    assert bekle(lambda: o.vast.makineler)
    p.kill()
    p.communicate()
    v = j(o, "durum")[1]
    assert v["ilerleme"]["durum"] == "yarim" and v["acik"] and v["makine_acik"]
    assert o.calistir("bitir", "--evet")[0] == 0 and temiz(o)


def test_hazirken_gpu_ve_bitir(o):
    assert o.baslat()[0] == 0
    (o.makine_dizini / "gpu").write_text("37, 21000, 24576, 61, 244.5\n")
    v = j(o, "durum", "--gpu")[1]
    assert v["gpu"] == {"yuzde": 37, "vram_mib": 21000, "vram_toplam_mib": 24576, "isi": 61, "guc_w": 244.5}
    assert v["makine_acik"] and v["tunel"] and v["ilerleme"]["durum"] == "bitti"
    (o.makine_dizini / "gpu").write_text("bozuk\n")
    assert j(o, "durum", "--gpu")[1]["gpu"] is None
    assert o.calistir("bitir", "--evet", "--json", **EN)[0] == 0
    v = j(o, "durum")[1]
    assert not v["acik"] and v["kapanis"] == "ended by you" and v["ilerleme"]["islem"] == "bitir"


def test_silinemeyince_arayuz_uyarilir(o):
    assert o.baslat()[0] == 0
    o.vast.silme_bozuk = 10 ** 6
    assert o.calistir("bitir", "--evet", "--json", **EN)[0] == 1
    v = j(o, "durum")[1]
    assert v["acik"] and v["oturum"]["asama"] == "silinemedi" and "still running" in v["ilerleme"]["hata"]
    o.vast.silme_bozuk = 0


def test_bozuk_ilerleme_kaydi_durumu_engellemez(o):
    assert o.baslat()[0] == 0
    f = next(o.tmp.rglob("ilerleme.json"))
    for metin in ('{"metin": "x", "pid": 1}', "[]", "yarım"):
        f.write_text(metin)
        kod, cikti = o.calistir("durum", "--json", "--yerel")
        assert kod == 0 and json.loads(cikti)["ilerleme"] is None
