"""Komut satırı."""
import argparse
import contextlib
import getpass
import json
import os
import signal
import sys
import time

from . import akis, ayar, bekci, oturum, secim, sistem, uzak
from .ayar import Hata, c
from .vast import Vast


def _evet_mi(soru):
    if not sys.stdin.isatty():
        raise Hata("Onay için terminal gerekli. Sorusuz çalıştırmak için --evet kullan.")
    return input(f"{soru} [e/H] ").strip().lower() in ("e", "evet")


def _ozet(h, a):
    kredi = "bilinmiyor" if h["kredi"] is None else f"${h['kredi']:.2f}"
    print(f"Model: {h['boyut'] / 1e9:.1f} GB   Gereken VRAM: ~{h['vram'] / 1024:.0f} GB   Disk: {h['disk']} GB   "
          f"Kredi: {kredi}   Oturum bütçesi: ${h['butce']:.2f}")


def _ayarlar(s):
    a = ayar.yukle(saat=s.saat, max_saatlik_usd=s.max_saatlik, max_oturum_usd=s.max_oturum,
                   baglam=s.baglam, yerel_port=getattr(s, "port", None))
    a["butce"] = s.max_oturum  # komutla verilen sınırı otomatik uzatma da aşamaz
    a["onceki_usd"] = getattr(s, "onceki", 0)
    a["max_oturum_usd"] -= a["onceki_usd"]
    return a


def _json_yaz(veri):
    print(json.dumps(veri, ensure_ascii=False))


def anahtar_kaydet(anahtar):
    """Anahtarı Vast.ai'de dener, çalışıyorsa kaydeder. Kredi döner."""
    if not anahtar or not anahtar.isascii() or not anahtar.isprintable() or " " in anahtar:
        raise Hata(c("Anahtar boş ya da geçersiz.", "The key is empty or not valid."))
    v = Vast(anahtar)
    kredi = v.kredi()
    v.makinelerim()
    ayar.gizli_yaz(ayar.anahtar_dosyasi(), anahtar)
    uzak.anahtar_uret()
    return kredi


def kur(s):
    if s.stdin:
        anahtar = sys.stdin.readline().strip()
    else:
        print("Anahtarı https://cloud.vast.ai/manage-keys/ sayfasından al. Yazarken ekranda görünmez.")
        anahtar = getpass.getpass("Vast.ai API anahtarı: ").strip()
    kredi = anahtar_kaydet(anahtar)
    if s.json:
        return _json_yaz({"kredi": kredi})
    print(f"Kaydedildi: {ayar.anahtar_dosyasi()}" + ("" if kredi is None else f"  Kredi: ${kredi:.2f}"))


def _teklif_json(t, h, a):
    saat, usd = akis.en_cok_usd(t, h, a)
    dph = float(t["dph_total"])
    return {"id": t["id"], "gpu": t["gpu_name"], "vram_gb": round(float(t["gpu_ram"]) / 1024),
            "konum": t.get("geolocation") or "", "dph": dph, "saat": saat, "en_cok_usd": usd,
            "guvenilirlik": float(t.get("reliability") or t.get("reliability2")),
            "indirme_dk": max(1, round(secim.indirme_saat(t, h["boyut"]) * 60)),
            # Onaylanan makine kapılırsa yerine geçecek olanın üst sınırı
            "tavan": min(a["max_saatlik_usd"], dph * 1.10)}


def ara_verisi(model, a):
    """Arayüzlerin gösterdiği makine listesi."""
    h = akis.hazirla(Vast(ayar.api_anahtari()), a, model)
    if not h["teklifler"]:
        raise Hata(akis.uygun_yok(h, a))
    return {k: h[k] for k in ("boyut", "vram", "disk", "kredi", "butce")} | {
        "model": model, "teklifler": [_teklif_json(t, h, a) for t in h["teklifler"][:8]]}


def ara(s):
    a = _ayarlar(s)
    if s.json:
        return _json_yaz(ara_verisi(s.model, a))
    h = akis.hazirla(Vast(ayar.api_anahtari()), a, s.model)
    _ozet(h, a)
    for n, t in enumerate(h["teklifler"][:5], 1):
        print(f"{n}. {akis.teklif_metni(t, h, a)}")
    if not h["teklifler"]:
        raise Hata(akis.uygun_yok(h, a))
    print("Hiçbir şey kiralanmadı.")


@contextlib.contextmanager
def _izle(islem, model=None):
    """İşlemin sonucunu arayüz için kaydeder."""
    akis.ilerle(islem=islem, model=model, durum="calisiyor", metin="", hata=None, adim=0, basla=time.time())
    try:
        yield
    except BaseException as e:
        iptal = isinstance(e, (akis.Iptal, KeyboardInterrupt))
        akis.ilerle(durum="hata", hata=c("İptal edildi.", "Cancelled.") if iptal else str(e))
        raise
    akis.ilerle(durum="bitti")


def baslat(s):
    a = _ayarlar(s)

    def onayla(h, t, tavan):
        _ozet(h, a)
        print(f"Seçilen: {akis.teklif_metni(t, h, a)}")
        print(f"Açılmazsa en fazla ${tavan:.3f}/saat olan başka makine denenir. "
              f"{a['bosta_dakika']} dk kullanılmazsa kendiliğinden silinir.")
        if a["oto_uzat"]:
            print(f"Süre dolarken kullanılıyorsa toplam ${a['max_oturum_usd']:.2f} sınırına kadar uzatılır.")
        return s.evet or _evet_mi("Kiralansın mı?")
    try:
        with oturum.komut_kilidi(), _izle("baslat", s.model):
            d = akis.baslat(Vast(ayar.api_anahtari()), a, s.model, onayla, s.teklif)
            akis.ilerle(uyari=d and d["uyari"])
    except Hata as e:
        if s.oto:
            bekci.bildir(c("Bulut modeli yeniden açılamadı", "The cloud model could not be restarted"), str(e))
        raise
    if s.oto and d:
        bekci.bildir(c("Bulut modeli yeniden hazır", "The cloud model is ready again"), d["model"])
    if not d:
        return 1
    print(f"\nHazır: {d['model']}  ({d['gpu']})")
    print(f"Bağlam: {d['baglam']} token")
    if d["uyari"]:
        print(f"UYARI: {d['uyari']}")
    print(f"Ollama adresi: http://127.0.0.1:{d['yerel_port']}")
    print("Ollama Manager'da sol alttan 'Cloud'u seç, ya da:")
    print(f"  OLLAMA_HOST=127.0.0.1:{d['yerel_port']} ollama run {d['model']}")
    print(f"En geç {time.strftime('%d.%m %H:%M', time.localtime(d['bitis']))} saatinde silinir. "
          "İşin bitince: bulut-model bitir")


def durum_verisi(yerel=False, gpu=False):
    """Arayüzlerin okuduğu tek özet. yerel: ağa çıkmaz."""
    d = oturum.oku()
    acik = bool(d) and d["asama"] != oturum.KAPALI
    sonuc = {"anahtar": bool(os.environ.get("VAST_API_KEY")) or ayar.anahtar_dosyasi().exists(),
             "oturum": d, "acik": acik, "ilerleme": oturum.ilerleme(), "ayarlar": ayar.yukle(),
             "tahmini_usd": akis.harcama(d) if d else 0, "tunel": acik and bekci.calisiyor(d),
             "kapanis": akis.kapanis_metni(d.get("kapanis")) if d else ""}
    if not yerel and sonuc["anahtar"]:
        v = Vast(ayar.api_anahtari())
        makineler = v.makinelerim()
        bizim = [m for m in makineler if acik and m.get("label") == d["etiket"]]
        sonuc |= {"kredi": v.kredi(), "makine_acik": bool(bizim),
                  "acik_kalan": [m["id"] for m in makineler if m not in bizim]}
        if gpu and bizim and d["asama"] == "hazir":
            sonuc["gpu"] = uzak.gpu(d["etiket"], tuple(d["ssh"]))
    return sonuc


def durum(s):
    if s.json:
        return _json_yaz(durum_verisi(s.yerel, s.gpu))
    v = Vast(ayar.api_anahtari())
    d = oturum.oku()
    makineler = v.makinelerim()
    acik = bool(d) and d["asama"] != oturum.KAPALI
    bizim = [m for m in makineler if acik and m.get("label") == d["etiket"]]
    baska = [m for m in makineler if m not in bizim]
    if acik:
        print(f"{d['model']} - {d['asama']} - {d['gpu']} ${d['dph']:.3f}/saat - makine {d['instance_id']}")
        print(f"Vast.ai'de açık: {'evet' if bizim else 'HAYIR'}   "
              f"Tünel süreci: {'çalışıyor' if bekci.calisiyor(d) else 'ÇALIŞMIYOR (bulut-model baglan)'}")
        print(f"Kalan: {akis.sure_metni((d['bitis'] - time.time()) / 3600)}   "
              f"Tahmini harcama: ${akis.harcama(d):.2f}   Adres: http://127.0.0.1:{d['yerel_port']}")
    elif d:
        print(f"Açık oturum yok. Son oturum: {d['model']}, {akis.kapanis_metni(d.get('kapanis'))}, ~${akis.harcama(d):.2f}")
    else:
        print("Açık oturum yok.")
    if baska:
        print(f"DİKKAT: Açık kalmış {len(baska)} makine var, ücret işliyor olabilir: bulut-model bitir --hepsi")
        return 2
    return 0


def baglan(s):
    tuneli_kur()
    if s.json:
        _json_yaz({"tamam": True})


def tuneli_kur():
    with oturum.komut_kilidi():
        d = oturum.acik()
        if not d or d["asama"] != "hazir":
            raise Hata(c("Bağlanacak hazır bir oturum yok.", "There is no running cloud session."))
        if bekci.calisiyor(d):
            print("Tünel zaten çalışıyor.", file=sys.stderr)
            return
        m = Vast(ayar.api_anahtari()).makine(d["instance_id"])
        if not m:
            oturum.guncelle(d["etiket"], asama=oturum.KAPALI, kapanis="yok", kapandi=time.time())
            raise Hata(c("Makine artık yok (süresi dolmuş ya da boşta kalıp silinmiş).", "The machine is gone (time or idle limit)."))
        for adres in uzak.ssh_adresleri(m):
            if uzak.calistir(d["etiket"], adres, "echo tamam") is not None:
                oturum.guncelle(d["etiket"], ssh=list(adres))
                bekci.baslat(d["etiket"])
                print(f"Bağlandı: http://127.0.0.1:{d['yerel_port']}", file=sys.stderr)
                return
        raise Hata(c("Makineye SSH ile ulaşılamadı. Ücret işliyor; gerekirse: bulut-model bitir",
                     "Could not reach the machine. It still costs money; end the session if you do not need it.",
                     "Makineye ulaşılamadı. Ücret işlemeye devam ediyor; ihtiyacın yoksa oturumu bitir."))


def bitir(s):
    with oturum.komut_kilidi(), _izle("bitir"):
        # Terminal ya da arayüz kapansa da silme sürsün.
        if hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
        tamam = akis.bitir(Vast(ayar.api_anahtari()), s.hepsi,
                           lambda n: s.evet or _evet_mi(f"Bu {n} makine kalıcı olarak silinsin mi?"))
        if not tamam and s.evet:
            bekci.bildir(c("DİKKAT: makine silinemedi", "WARNING: machine not deleted"), akis.PANEL)
            raise Hata(c("Açık kalan makine var.", f"A machine is still running and costing money. Check {akis.PANEL}"))
    return 0 if tamam else 2


def baglam(s):
    with oturum.komut_kilidi():
        model, n = akis.baglam_ayarla(s.model, ayar.dogrula("baglam", s.token))
    _json_yaz({"model": model, "baglam": n}) if s.json else print(f"{model}: {n} token bağlam, tamamı GPU'da.")


def uzat(s):
    if not 0 < s.saat <= ayar.SAYILAR["saat"][2]:
        raise Hata(c("Kaç saat uzatılacağını yaz, örnek: bulut-model uzat 2", "Enter how many hours to add."))

    def onayla(yeni, ek, toplam):
        print(f"Yeni silinme saati {time.strftime('%d.%m %H:%M', time.localtime(yeni))}, ek ücret ~${ek:.2f}, "
              f"oturum toplamı en çok ~${toplam:.2f}.", file=sys.stderr)
        return s.evet or _evet_mi("Uzatılsın mı?")
    with oturum.komut_kilidi():
        d = akis.uzat(Vast(ayar.api_anahtari()), ayar.yukle(), s.saat, onayla)
    if not d:
        return 1
    _json_yaz({"bitis": d["bitis"]}) if s.json else print(
        f"Uzatıldı ve makineden doğrulandı: {time.strftime('%d.%m %H:%M', time.localtime(d['bitis']))}")


def kurulumu_iptal():
    """Süren kurulumu durdurur; makineyi kurulumu yapan süreç kendisi siler."""
    i = oturum.ilerleme()
    if not i or i["durum"] != "calisiyor" or i["islem"] != "baslat":
        raise Hata(c("Süren bir kurulum yok.", "Nothing to cancel."))
    sistem.iptal_iste(i["pid"], akis.iptal_dosyasi())


def iptal(s):
    kurulumu_iptal()
    if s.json:
        _json_yaz({"tamam": True})


def ayarla(s):
    """'ad=deger' ile kaydeder; değer verilmezse gösterir."""
    yeni = {}
    for parca in s.deger:
        ad, esit, metin = parca.partition("=")
        if not esit or ad not in {**ayar.SAYILAR, **ayar.DIGER}:
            raise Hata(c(f"Bilinmeyen ayar: {ad}", f"Unknown setting: {ad}"))
        if ad == "haric_ulkeler":
            yeni[ad] = [u.strip().upper() for u in metin.split(",") if u.strip()]
        elif ad == "imaj":
            yeni[ad] = metin
        else:
            try:
                yeni[ad] = json.loads(metin)
            except ValueError:
                raise Hata(c(f"Ayar '{ad}' bir sayı olmalı.", f"Setting '{ad}' must be a number.")) from None
    a = ayar.kaydet(yeni) if yeni else ayar.yukle()
    _json_yaz(a) if s.json else print("\n".join(f"{k} = {v}" for k, v in a.items()))


def pencere(s):
    from . import pencere as p
    p.calis(s.acma)


def kontrol(s):
    from . import kontrol as k
    return k.calis()


def ayristirici():
    p = argparse.ArgumentParser(prog="bulut-model", description="Vast.ai'de Ollama modeli kiralar, çalıştırır, siler.")
    alt = p.add_subparsers(dest="komut", required=True, metavar="KOMUT")
    k = alt.add_parser("kur", help="API anahtarını kaydet")
    k.add_argument("--stdin", action="store_true", help="anahtarı standart girdiden oku")
    k.set_defaults(is_=kur)
    for ad, yardim, is_ in (("ara", "uygun makineleri göster, kiralama", ara),
                            ("baslat", "makine kirala ve modeli çalıştır", baslat)):
        k = alt.add_parser(ad, help=yardim)
        k.add_argument("model", help="örnek: qwen3:32b")
        k.add_argument("--saat", type=float, help="en uzun süre")
        k.add_argument("--max-saatlik", type=float, metavar="USD", help="saatlik fiyat sınırı")
        k.add_argument("--max-oturum", type=float, metavar="USD", help="oturumun toplam sınırı")
        k.add_argument("--baglam", type=int, help="bağlam uzunluğu (token); 0 = GPU'ya sığan en büyük")
        k.set_defaults(is_=is_)
        if ad == "baslat":
            k.add_argument("--port", type=int, help="yerel port")
            k.add_argument("--evet", action="store_true", help="fiyat onayı sorma")
            k.add_argument("--oto", action="store_true", help=argparse.SUPPRESS)  # bekçi başlattı
            k.add_argument("--onceki", type=float, default=0, help=argparse.SUPPRESS)  # önceki makinenin harcaması
            k.add_argument("--teklif", type=int, help="'ara' çıktısından seçilen makine")
    k = alt.add_parser("durum", help="açık makine, kalan süre, harcama")
    k.add_argument("--yerel", action="store_true", help="(--json ile) internete çıkmadan")
    k.add_argument("--gpu", action="store_true", help="(--json ile) kiralık GPU'nun canlı durumu")
    k.set_defaults(is_=durum)
    alt.add_parser("baglan", help="kopan tüneli yeniden kur").set_defaults(is_=baglan)
    k = alt.add_parser("uzat", help="açık oturumu uzat (örnek: uzat 2 = 2 saat daha)")
    k.add_argument("saat", type=float, help="eklenecek saat")
    k.add_argument("--evet", action="store_true", help="onay sorma")
    k.set_defaults(is_=uzat)
    k = alt.add_parser("baglam", help="açık makinedeki modelin bağlamını GPU'ya sığan en büyüğe getir")
    k.add_argument("model", nargs="?", help="verilmezse oturumun modeli")
    k.add_argument("--token", type=int, default=0, help="belirli bir değer")
    k.set_defaults(is_=baglam)
    k = alt.add_parser("pencere", help="pencere uygulamasını aç")
    k.add_argument("--acma", metavar="DOSYA", help=argparse.SUPPRESS)  # pencere açmaz, adresi dosyaya yazar (testler)
    k.set_defaults(is_=pencere)
    alt.add_parser("kontrol", help="bu bilgisayarda gerekenler çalışıyor mu bak (kiralamaz)").set_defaults(is_=kontrol)
    alt.add_parser("iptal", help="süren kurulumu durdur ve makineyi sil").set_defaults(is_=iptal)
    k = alt.add_parser("ayar", help="kalıcı ayarları göster ya da değiştir (örnek: max_saatlik_usd=0.4)")
    k.add_argument("deger", nargs="*", metavar="AD=DEGER")
    k.set_defaults(is_=ayarla)
    k = alt.add_parser("bitir", help="makineyi sil")
    k.add_argument("--hepsi", action="store_true", help="açık kalmış bulut-model makinelerini de sil")
    k.add_argument("--evet", action="store_true", help="onay sorma")
    k.set_defaults(is_=bitir)
    for k in alt.choices.values():
        k.add_argument("--json", action="store_true", help="makine okuması için çıktı")
    return p


def ana(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if sistem.WINDOWS:  # dosyaya ve boruya da Türkçe karakter yazılabilsin
        for f in (sys.stdout, sys.stderr):
            if f and not f.isatty():
                f.reconfigure(encoding="utf-8", errors="replace")
    if sistem.DONUK and not argv:
        argv = ["pencere"]
    try:
        if len(argv) == 2 and argv[0] == "_bekci":
            bekci.calis(argv[1])
        if argv == ["_dene"]:
            from . import kontrol as k
            k.bekle()
        s = ayristirici().parse_args(argv)
        return s.is_(s) or 0
    except Hata as e:
        if "--json" in argv:
            _json_yaz({"hata": str(e)})
        print(f"Hata: {e}", file=sys.stderr)
        if sys.stderr is None:  # Windows'ta çift tıklanarak açılmış
            sistem.kutu(str(e))
        return 1
    except (KeyboardInterrupt, EOFError, akis.Iptal):
        print("\nİptal edildi.", file=sys.stderr)
        return 130
