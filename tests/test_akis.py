"""Uçtan uca: gerçek komut satırı + gerçek açılış betiği + sahte Vast.ai."""
import json
import time
import re
import os
import signal
import subprocess
import urllib.request

import pytest
from conftest import bekle, teklif


def temiz(o):
    return not o.vast.makineler and o.oturum["asama"] == "kapandi"


def test_baslat_kullan_bitir(o):
    kod, cikti = o.baslat()
    assert kod == 0, cikti
    assert f"http://127.0.0.1:{o.port}" in cikti
    assert o.oturum["asama"] == "hazir"
    v = json.load(urllib.request.urlopen(f"http://127.0.0.1:{o.port}/api/version"))
    assert v["version"] == "0.0-sahte"
    assert (o.makine_dizini / "inen").read_text() == "qwen3:32b\n"
    kod, cikti = o.calistir("durum")
    assert kod == 0 and "Vast.ai'de açık: evet" in cikti and "çalışıyor" in cikti
    pid_vardi = o.bekci_var()
    kod, cikti = o.calistir("bitir")
    assert kod == 0 and "Silindi ve doğrulandı" in cikti
    assert pid_vardi and bekle(lambda: not o.bekci_var())
    assert temiz(o)
    assert o.calistir("durum")[0] == 0


def test_ollama_internete_acilmaz_ve_anahtar_sizmaz(o):
    assert o.baslat()[0] == 0
    m = next(iter(o.vast.makineler.values()))
    assert json.loads((o.makine_dizini / "ollama_env").read_text())["OLLAMA_HOST"] == "127.0.0.1:11434"
    assert m["istek"]["env"] == {"OLLAMA_HOST": "127.0.0.1:11434"}  # port yayını yok
    assert "test-anahtari" not in json.dumps(m["istek"])
    assert "test-anahtari" not in (o.tmp / "ssh.log").read_text()
    assert (o.tmp / "s/bulut-model/oturum.json").stat().st_mode & 0o077 == 0


def test_onaysiz_kiralanmaz(o):
    kod, cikti = o.calistir("baslat", "qwen3:32b", "--port", str(o.port))
    assert kod == 1 and "Onay" in cikti
    assert o.vast.say("PUT", "/asks/") == 0


def test_ara_kiralamaz(o):
    kod, cikti = o.calistir("ara", "qwen3:32b")
    assert kod == 0 and "Hiçbir şey kiralanmadı" in cikti
    assert o.vast.say("PUT", "") == 0


def test_kapilan_makineden_sonrakine_gecer(o):
    o.vast.olustur = {1: (404, "no_such_ask"), 2: (410, "no_such_ask")}
    assert o.baslat()[0] == 0
    assert len(o.vast.makineler) == 1 and o.vast.say("PUT", "/asks/3/") == 1


def test_yedek_makine_onaylanandan_pahali_olamaz(o):
    o.vast.teklifler = [teklif(1, 0.20), teklif(2, 0.40)]
    o.vast.olustur = {1: (404, "no_such_ask")}
    assert o.baslat()[0] == 1
    assert o.vast.say("PUT", "/asks/2/") == 0 and temiz(o)


def test_yanit_kaybolursa_makine_etiketinden_bulunur(o):
    o.vast.yanit_kaybet = True
    kod, cikti = o.baslat()
    assert kod == 0, cikti
    assert o.vast.say("PUT", "/asks/") == 1 and len(o.vast.makineler) == 1


def test_yanit_kaybolur_ve_makine_gorunmezse_yenisi_kiralanmaz(o):
    o.vast.yanit_kaybet = o.vast.gizle = True
    kod, cikti = o.baslat()
    assert kod == 1 and "DİKKAT" in cikti
    assert o.oturum["asama"] == "belirsiz" and o.vast.say("PUT", "/asks/") == 1
    assert "Zaten açık" in o.baslat()[1]
    o.vast.gec_gorunur = 0
    assert o.calistir("bitir")[0] == 0 and temiz(o)


@pytest.mark.parametrize("durum", ["exited", "unknown", "offline"])
def test_acilamayan_makine_silinir(o, durum):
    o.vast.durumlar = ["loading", durum]
    assert o.baslat()[0] == 1
    assert o.vast.say("PUT", "/asks/") == 3 and temiz(o)


def test_fiyat_yukselirse_silinir(o):
    o.vast.gercek_fiyat = 0.55
    kod, cikti = o.baslat()
    assert kod == 1 and "onaylanandan yüksek" in cikti and temiz(o)


def test_kendini_silemeyen_makine_kabul_edilmez(o):
    o.vast.konteyner_yetkisi = False
    kod, cikti = o.baslat()
    assert kod == 1 and "koruması çalışmıyor" in cikti and temiz(o)


def test_ssh_kurulamazsa_silinir(o):
    (o.makine_dizini / "ssh_kapali").touch()
    kod, cikti = o.baslat()
    assert kod == 1 and "SSH" in cikti and temiz(o)


def test_indirme_hatasinda_silinir(o):
    (o.makine_dizini / "pull_hata").touch()
    kod, cikti = o.baslat()
    assert kod == 1 and "disk dolu" in cikti and temiz(o)


def test_gpu_kullanilamiyorsa_model_indirilmeden_silinir(o):
    (o.makine_dizini / "gpu_yok").touch()
    kod, cikti = o.baslat()
    assert kod == 1 and "sürücüsü eski" in cikti and temiz(o)
    assert o.vast.say("PUT", "/asks/") == 3 and not (o.makine_dizini / "inen").exists()


def test_kopan_indirme_surer(o):
    (o.makine_dizini / "bir_kez_kop").touch()
    assert o.baslat()[0] == 0


def test_silinemeyince_ikinci_makine_kiralanmaz(o):
    o.vast.gercek_fiyat = 0.55
    o.vast.silme_bozuk = 10 ** 6
    kod, cikti = o.baslat()
    assert kod == 1 and "SİLİNEMEDİ" in cikti
    assert o.vast.say("PUT", "/asks/") == 1 and o.oturum["asama"] == "silinemedi"
    assert o.calistir("bitir")[0] == 2
    o.vast.silme_bozuk = 0
    assert o.calistir("bitir")[0] == 0 and temiz(o)


def test_gecici_silme_hatasi_ve_hiz_siniri_atlatilir(o):
    o.vast.hiz_siniri = 3
    assert o.baslat()[0] == 0
    o.vast.silme_bozuk, o.vast.hiz_siniri = 3, 2
    assert o.calistir("bitir")[0] == 0 and temiz(o)


@pytest.mark.parametrize("sinyal", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
@pytest.mark.parametrize("an", ["acilirken", "ssh"])
def test_iptal_makineyi_siler(o, sinyal, an):
    if an == "acilirken":
        o.vast.durumlar = ["loading"]
    else:
        (o.makine_dizini / "ssh_kapali").touch()
    p = o.surec("baslat", "qwen3:32b", "--evet", "--port", str(o.port), BULUT_MODEL_HIZ="0.05")
    assert bekle(lambda: any(m["sorgu"] > 2 for m in list(o.vast.makineler.values())))
    p.send_signal(sinyal)
    cikti, _ = p.communicate(timeout=60)
    assert p.returncode == 1 and "açık makine kalmadı" in cikti, cikti
    assert temiz(o) and o.vast.say("PUT", "/asks/") == 1


def test_kiralama_istegi_sirasinda_iptal(o):
    """Makine açıldı ama numarası henüz gelmedi: etiketinden bulunup silinmeli."""
    o.vast.yavas_yanit = 5
    p = o.surec("baslat", "qwen3:32b", "--evet", "--port", str(o.port))
    assert bekle(lambda: o.vast.makineler)
    p.send_signal(signal.SIGINT)
    cikti, _ = p.communicate(timeout=60)
    assert p.returncode == 1 and "açık makine kalmadı" in cikti and temiz(o)


@pytest.mark.parametrize("yanit,kiralanir", [("e", True), ("h", False), ("", False)])
def test_fiyat_onayi_terminalde(o, yanit, kiralanir):
    import os
    import pty
    import subprocess
    from conftest import KOK
    ana, uc = pty.openpty()
    p = subprocess.Popen([str(KOK / "bulut-model"), "baslat", "qwen3:32b", "--port", str(o.port)], env=o.env,
                         stdin=uc, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    os.write(ana, f"{yanit}\n".encode())
    cikti, _ = p.communicate(timeout=60)
    os.close(ana), os.close(uc)
    assert "$0.200/saat" in cikti and "en çok $" in cikti
    assert (p.returncode == 0) == kiralanir
    assert o.vast.say("PUT", "/asks/") == int(kiralanir)


def test_ikinci_oturum_ve_acik_kalan_engellenir(o):
    assert o.baslat()[0] == 0
    kod, cikti = o.calistir("baslat", "qwen3:32b", "--evet", "--port", str(o.port + 1))
    assert kod == 1 and "Zaten açık" in cikti
    (o.tmp / "s/bulut-model/oturum.json").rename(o.tmp / "yedek.json")  # kayıt kaybolsa bile
    kod, cikti = o.calistir("baslat", "qwen3:32b", "--evet", "--port", str(o.port + 1))
    assert kod == 1 and "--hepsi" in cikti
    assert o.calistir("durum")[0] == 2
    (o.tmp / "yedek.json").rename(o.tmp / "s/bulut-model/oturum.json")


def test_hepsi_baskasinin_makinesine_dokunmaz(o):
    o.vast.makineler = {k: {"veri": {"id": k, "label": e}, "sorgu": 0, "surec": 0}
                        for k, e in ((5, "baska-is"), (6, "bulut-model-eski"), (7, None), (8, "bulut-model-eski2"))}
    o.vast.ac = lambda k: None
    assert o.calistir("bitir")[0] == 2 and len(o.vast.makineler) == 4
    assert o.calistir("bitir", "--hepsi", "--evet")[0] == 0
    assert set(o.vast.makineler) == {5, 7}


def test_tunel_koparsa_geri_gelir(o):
    assert o.baslat()[0] == 0
    import os
    import subprocess
    cocuk = subprocess.run(["pgrep", "-P", str(o.oturum["bekci_pid"])], capture_output=True, text=True).stdout.split()
    os.kill(int(cocuk[0]), signal.SIGKILL)

    def acik():
        try:
            return urllib.request.urlopen(f"http://127.0.0.1:{o.port}/api/version", timeout=1).status == 200
        except OSError:
            return False
    assert bekle(acik)


def test_bekci_olurse_baglan_geri_getirir(o):
    assert o.baslat()[0] == 0
    import os
    os.kill(o.oturum["bekci_pid"], signal.SIGTERM)
    assert bekle(lambda: not o.bekci_var())
    assert "ÇALIŞMIYOR" in o.calistir("durum")[1]
    assert o.calistir("baglan")[0] == 0 and bekle(o.bekci_var)


def test_makine_kendini_silince_oturum_kapanir(o):
    assert o.baslat()[0] == 0
    with o.vast.kilit:
        o.vast.kapat(next(iter(o.vast.makineler)))
    assert bekle(lambda: o.oturum["asama"] == "kapandi", 30)


def test_makine_kendini_silemezse_bekci_siler(o):
    assert o.baslat()[0] == 0
    o.vast.konteyner_yetkisi = False
    o.oturum_yaz(bitis=0)
    assert bekle(lambda: temiz(o), 30)
    assert o.oturum["kapanis"] == "sure"


def test_yarim_gpu_uyarisi(o, monkeypatch):
    monkeypatch.setenv("SAHTE_VRAM", "60")
    kod, cikti = o.baslat()
    assert kod == 0 and "%60" in cikti


def test_kredi_ve_eksik_model(o):
    o.vast.kredi = 0.02
    kod, cikti = o.baslat()
    assert kod == 1 and "kredin yetersiz" in cikti
    kod, cikti = o.calistir("ara", "yok/model")
    assert kod == 1 and "bulunamadı" in cikti
    assert o.vast.say("PUT", "/asks/") == 0


def test_yanlis_anahtar(o):
    kod, cikti = o.calistir("durum", VAST_API_KEY="yanlis")
    assert kod == 1 and "401" in cikti and "yanlis" not in cikti


def test_baglam_gpuya_sigacak_kadar_buyur(o):
    kod, cikti = o.baslat()
    n = o.oturum["baglam"]
    bos = 24576 - int((o.makine_dizini / "vram").read_text())
    assert kod == 0 and n % 4096 == 0 and 768 <= bos < 1500, (n, bos, cikti)
    # Sonradan: elle değer, geri otomatik, olmayan model
    kod, cikti = o.calistir("baglam", "--token", "16384")
    assert kod == 0 and o.oturum["baglam"] == 16384, cikti
    kod, cikti = o.calistir("baglam")
    assert kod == 0 and o.oturum["baglam"] == n, cikti
    assert o.calistir("baglam", "yok:1b")[0] == 1 and o.calistir("baglam", "--token", "100")[0] == 1


@pytest.mark.parametrize("dosya, deger, kosul", [
    ("model_ust", "40960", lambda n: n == 40960),       # model daha fazlasını desteklemiyor
    ("model_ust", "2048", lambda n: n == 2048),
    ("egri", "0.5", lambda n: 24576 <= n < 65536),      # tahmin tutmaz, geri çekilir
    ("egri", "0.05", lambda n: n == 16384)])            # 32K hiç sığmaz
def test_baglam_sinirlari(o, dosya, deger, kosul):
    (o.makine_dizini / dosya).write_text(deger)
    kod, cikti = o.baslat()
    assert kod == 0 and kosul(o.oturum["baglam"]) and "UYARI" not in cikti, (o.oturum["baglam"], cikti)
    assert int((o.makine_dizini / "vram").read_text()) <= 24576 - 768


def test_baglam_buyutulemezse_makine_yine_kullanilir(o):
    (o.makine_dizini / "create_bozuk").touch()
    kod, cikti = o.baslat()
    assert kod == 0 and "Bağlam büyütülemedi" in cikti and o.oturum["asama"] == "hazir"


def test_sabit_baglam(o):
    assert o.baslat("--baglam", "9000")[0] == 0
    assert json.loads((o.makine_dizini / "ollama_env").read_text())["OLLAMA_CONTEXT_LENGTH"] == "9000"
    assert o.oturum["baglam"] == 9000


def test_uzat(o):
    assert o.baslat("--saat", "1", "--baglam", "8192")[0] == 0
    f, eski = o.makine_dizini / "bm/bitis", o.oturum["bitis"]
    ollama = (o.makine_dizini / "ollama_port").stat().st_mtime_ns
    # Onaysız, bütçe üstü ve geçersiz istekler hiçbir şeyi değiştirmez
    for arg in (("2",), ("40", "--evet"), ("0", "--evet"), ("-1", "--evet")):
        assert o.calistir("uzat", *arg)[0] != 0
    assert o.oturum["bitis"] == eski and abs(int(f.read_text()) - eski) < 60
    kod, cikti = o.calistir("uzat", "2", "--evet")
    assert kod == 0 and o.oturum["bitis"] == eski + 7200 and int(f.read_text()) == int(eski + 7200), cikti
    # Model yeniden başlamadı, koruma çalışıyor ve yeni saatte gerçekten siliyor
    assert (o.makine_dizini / "ollama_port").stat().st_mtime_ns == ollama and o.bekci_var()
    assert o.calistir("durum", "--json")[0] == 0 and (o.makine_dizini / "bm/durum").read_text() == "tamam\n"
    f.write_text("1\n")
    subprocess.run(["pkill", "-f", f"^bash {o.makine_dizini}/bm/nobetci[.]sh"])
    assert bekle(lambda: temiz(o), 40)


def test_uzatma_dogrulanamazsa_eski_saat_kalir(o):
    assert o.baslat("--saat", "1", "--baglam", "8192")[0] == 0
    eski = o.oturum["bitis"]
    o.vast.konteyner_yetkisi = False  # yeniden başlayan koruma silme yetkisini kanıtlayamaz
    kod, cikti = o.calistir("uzat", "1", "--evet")
    assert kod == 1 and "eski saatte" in cikti and o.oturum["bitis"] == eski


def _bitise(o, saniye, **alan):
    o.oturum_yaz(bitis=time.time() + saniye, **alan)
    return o.oturum["bitis"]


def test_kullanilan_oturum_kendiliginden_uzar(o):
    assert o.baslat("--saat", "1", "--baglam", "8192")[0] == 0
    bitis, tunel = _bitise(o, 60), o.tuneller()
    assert bekle(lambda: o.oturum["bitis"] > bitis + 3000, 30)
    assert o.oturum["bitis"] == pytest.approx(bitis + 3600, abs=1)
    assert int((o.makine_dizini / "bm/bitis").read_text()) == int(o.oturum["bitis"])
    assert o.tuneller() == tunel and o.vast.say("PUT", "/asks/") == 1


@pytest.mark.parametrize("neden", ["bosta", "butce", "kapali"])
def test_uzatilmamasi_gereken_oturum_kapanir(o, neden):
    assert o.baslat("--saat", "1", "--baglam", "8192")[0] == 0
    if neden == "bosta":
        f = o.makine_dizini / "bm/ollama.log"
        f.write_text(re.sub(r"\d{4}/\d\d/\d\d - ", "2026/01/01 - ", f.read_text()))
    if neden == "kapali":
        assert o.calistir("ayar", "oto_uzat=0")[0] == 0
    _bitise(o, 6, **({"butce": 0.05} if neden == "butce" else {}))
    assert bekle(lambda: temiz(o), 30)
    time.sleep(1)
    assert o.oturum["kapanis"] == "sure" and o.vast.say("PUT", "/asks/") == 1


def test_uzatilamayan_makinenin_yerine_yenisi_acilir(o):
    assert o.baslat("--saat", "1", "--baglam", "8192")[0] == 0
    eski = o.oturum
    o.vast.makineler[eski["instance_id"]]["veri"]["end_date"] = time.time() + 20  # sahibi uzatmaya izin vermiyor
    _bitise(o, 6, onceki_usd=0.5)
    assert bekle(lambda: o.oturum["etiket"] != eski["etiket"] and o.oturum["asama"] == "hazir", 40)
    y = o.oturum
    assert list(o.vast.makineler) == [y["instance_id"]] and y["instance_id"] != eski["instance_id"]
    assert y["yerel_port"] == eski["yerel_port"] and y["onceki_usd"] >= 0.5 + eski["indirme_usd"]
    assert urllib.request.urlopen(f"http://127.0.0.1:{o.port}/api/version", timeout=5).status == 200
    assert o.calistir("bitir", "--evet")[0] == 0 and temiz(o)


def test_butce_bitince_yeni_makine_acilmaz(o):
    assert o.baslat("--saat", "1", "--baglam", "8192", "--max-oturum", "1")[0] == 0
    o.vast.makineler[o.oturum["instance_id"]]["veri"]["end_date"] = time.time() + 20
    _bitise(o, 6, onceki_usd=0.9)
    assert bekle(lambda: temiz(o), 30)
    time.sleep(1)
    assert o.vast.say("PUT", "/asks/") == 1 and not o.vast.makineler


def test_yeni_bekci_calisan_tuneli_kesmeden_devralir(o):
    assert o.baslat("--saat", "1", "--baglam", "8192")[0] == 0
    tunel = o.tuneller()
    os.kill(o.oturum["bekci_pid"], signal.SIGKILL)
    assert len(tunel) == 1 and bekle(lambda: not o.bekci_var())
    assert o.calistir("baglan")[0] == 0 and o.bekci_var()
    time.sleep(1)
    assert o.tuneller() == tunel
    assert urllib.request.urlopen(f"http://127.0.0.1:{o.port}/api/version", timeout=5).status == 200
    assert o.calistir("bitir", "--evet")[0] == 0 and temiz(o) and bekle(lambda: not o.tuneller())
