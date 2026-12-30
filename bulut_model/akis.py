"""Kiralama akışı. Kural: kurulum hangi noktada bozulursa bozulsun makine silinir."""
import http.client
import json
import re
import secrets
import signal
import socket
import time
import urllib.error
import urllib.request

from . import ayar, bekci, oturum, secim, sistem, uzak
from .ayar import ETIKET_ON, Hata, c, sn
from .vast import BelirsizHata, VastHata

PANEL = "https://cloud.vast.ai/instances/"
EN_FAZLA_MAKINE = 3
VRAM_PAYI = 768  # MiB; uzun girdi ve görsel işlerken bellek taşmasın
_yerel = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class MakineHata(Hata):
    """Bu makine olmadı; silinip sıradaki denenebilir."""


class ButceHata(Hata):
    """Harcama sınırı ya da kredi yetmiyor."""


class Iptal(BaseException):
    """Ctrl-C, terminalin kapanması ya da kill."""


def yaz(metin="", **k):
    try:
        print(metin, flush=True, **k)
    except OSError:
        pass  # terminal kapanmış olabilir; temizlik yine de sürmeli


_ilerleme = {}


def ilerle(**alanlar):
    """Ollama Manager'ın gösterdiği ilerleme kaydı."""
    _ilerleme.update(alanlar)
    if "islem" not in _ilerleme:
        return  # arayüzün izlediği bir işlem değil; kaydın üstüne yazma
    try:
        oturum.ilerleme_yaz(**_ilerleme)
    except OSError:
        pass  # disk dolu olsa bile makineyi silmek sürmeli


def adim(tr, en, no=0):
    """no: pencerede gösterilen kurulum adımı (1 kirala, 2 aç, 3 bağlan, 4 indir, 5 yükle)."""
    yaz("  " + c(tr, en))
    ilerle(metin=c(tr, en), inen=0, toplam=0, **({"adim": no} if no else {}))


def _iptal(*_):
    raise Iptal


SINYALLER = sistem.SINYALLER


def iptal_dosyasi():
    return ayar.durum_dizini() / "iptal"


def port_bos_mu(port):
    with socket.socket() as s:
        # Windows'ta SO_REUSEADDR kullanılan portu da "boş" gösterir.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE if sistem.WINDOWS else socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def hazirla(vast, a, model):
    """Model boyutu, bütçe ve uygun makineler. Hiçbir şey kiralamaz."""
    boyut = secim.model_boyutu(model)
    vram, disk = secim.gereken(boyut, a["baglam"])
    kredi = vast.kredi()
    butce = a["max_oturum_usd"] if kredi is None else min(a["max_oturum_usd"], kredi * 0.95)
    teklifler = secim.sirala(vast.ara(secim.sorgu(a, vram, disk)), a, vram, disk, boyut, butce) if butce > 0 else []
    return {"boyut": boyut, "vram": vram, "disk": disk, "kredi": kredi, "butce": butce, "teklifler": teklifler}


def sure_metni(saat):
    dk = max(0, round(saat * 60))
    return f"{dk // 60} sa {dk % 60} dk" if dk >= 60 else f"{dk} dk"


def en_cok_usd(t, h, a):
    saat = secim.azami_saat(t, h["boyut"], a["saat"], h["butce"])
    return saat, saat * float(t["dph_total"]) + secim.indirme_usd(t, h["boyut"])


def teklif_metni(t, h, a):
    saat, usd = en_cok_usd(t, h, a)
    return (f"{t['gpu_name']} {float(t['gpu_ram']) / 1024:.0f} GB, {t.get('geolocation') or 'konum yok'}, "
            f"${float(t['dph_total']):.3f}/saat, en fazla {sure_metni(saat)}, en çok ${usd:.2f}, "
            f"indirme ~{max(1, round(secim.indirme_saat(t, h['boyut']) * 60))} dk")


def baslat(vast, a, model, onayla, teklif_id=None):
    iptal_dosyasi().unlink(missing_ok=True)
    eski = {s: signal.signal(s, _iptal) for s in SINYALLER}
    dinleme_bitti = sistem.iptal_dinle(iptal_dosyasi())
    try:
        return _baslat(vast, a, model, onayla, teklif_id)
    finally:
        dinleme_bitti()
        for s, eskisi in eski.items():
            signal.signal(s, eskisi)


def _baslat(vast, a, model, onayla, teklif_id):
    if not port_bos_mu(a["yerel_port"]):
        raise Hata(c(f"Yerel port {a['yerel_port']} dolu. --port ile başka bir port seç.",
                     f"Local port {a['yerel_port']} is already in use.",
                     f"Bu bilgisayarda {a['yerel_port']} numaralı port dolu. Ayarlardan başka bir port seç."))
    if oturum.acik():
        raise Hata(c("Zaten açık bir oturum var. Bak: bulut-model durum  Kapat: bulut-model bitir",
                     "A cloud session is already open.", "Zaten açık bir oturum var."))
    kalan = vast.makinelerim()
    if kalan:
        raise Hata(c(f"Hesapta önceden açık kalmış {len(kalan)} bulut-model makinesi var ve ücret işliyor olabilir. "
                     "Önce sil: bulut-model bitir --hepsi",
                     f"{len(kalan)} machine(s) from an earlier session are still running. Delete them first.",
                     f"Önceden açık kalmış {len(kalan)} makine var ve ücret işliyor olabilir. Önce onları sil."))
    acik_anahtar = uzak.anahtar_uret()
    adim("Uygun makine aranıyor...", "Looking for a machine...")
    h = hazirla(vast, a, model)
    if not h["teklifler"]:
        raise Hata(uygun_yok(h, a))
    # Arayüzde seçilen makine hâlâ boştaysa o, değilse aynı fiyat sınırındaki en uygunu.
    ilk = next((t for t in h["teklifler"] if t["id"] == teklif_id), h["teklifler"][0])
    # Onay, gösterilen fiyat için geçerli; yedekler bundan pahalı olamaz.
    adaylar = [ilk] + [t for t in h["teklifler"]
                       if t is not ilk and float(t["dph_total"]) <= float(ilk["dph_total"]) * 1.10]
    tavan = max(float(t["dph_total"]) for t in adaylar[:EN_FAZLA_MAKINE])
    if not onayla(h, ilk, tavan):
        yaz("Vazgeçildi, hiçbir şey kiralanmadı.")
        return None
    son_hata = None
    for n, t in enumerate(adaylar[:EN_FAZLA_MAKINE], 1):
        yaz(f"\n[{n}. makine] {teklif_metni(t, h, a)}")
        ilerle(deneme=n, gpu=t["gpu_name"], dph=float(t["dph_total"]))
        try:
            return _kur(vast, a, model, h, t, acik_anahtar)
        except MakineHata as e:
            son_hata = e
            yaz(c(f"  Olmadı: {e}", f"  Failed: {e}"))
    raise Hata(c("Denenen makinelerin hiçbiri kullanılamadı. Açık makine kalmadı; birazdan yeniden dene. "
                 f"Son neden: {son_hata}",
                 f"None of the machines worked and none is left running. Try again shortly. Last reason: {son_hata}"))


def uygun_yok(h, a):
    if h["kredi"] is not None and h["kredi"] < 0.5:
        return c(f"Vast.ai kredin yetersiz görünüyor (${h['kredi']:.2f}).",
                 f"Your Vast.ai credit looks too low (${h['kredi']:.2f}).")
    return c(f"Uygun makine yok: en az {h['vram'] / 1024:.0f} GB VRAM, en çok ${a['max_saatlik_usd']}/saat, "
             f"oturum bütçesi ${h['butce']:.2f}. --max-saatlik ile sınırı artırabilir ya da daha küçük model seçebilirsin.",
             f"No machine fits: at least {h['vram'] / 1024:.0f} GB VRAM, up to ${a['max_saatlik_usd']}/hour, "
             f"session budget ${h['butce']:.2f}. Raise the limits or pick a smaller model.",
             f"Şu an uygun makine yok. Aranan: en az {h['vram'] / 1024:.0f} GB ekran kartı belleği, saati en çok "
             f"${a['max_saatlik_usd']:.2f}, oturum bütçesi ${h['butce']:.2f}. Daha küçük bir model seç ya da ayarlardan "
             "sınırları yükselt.")


def _etiketten_bul(vast, etiket, deneme=6):
    for n in range(deneme):
        try:
            for m in vast.makinelerim():
                if m.get("label") == etiket:
                    return m["id"]
        except Hata:
            pass
        if n < deneme - 1:
            time.sleep(sn(5))
    return None


_gec_iptal = []  # silme sürerken gelen iptal istekleri


def _temizle(vast, etiket, kimlik, istek_gitti):
    """Kurulum bozulunca makineyi siler. Temizken True."""
    for s in SINYALLER:  # silme yarıda kesilemesin ama iptal isteği de unutulmasın
        signal.signal(s, lambda *_: _gec_iptal.append(True))
    ilerle(temizlik=True)
    try:
        d = oturum.oku()
        if d and d["etiket"] == etiket:
            bekci.durdur(d)
        if kimlik is None and istek_gitti:
            kimlik = _etiketten_bul(vast, etiket)
            if kimlik is None:
                oturum.guncelle(etiket, asama="belirsiz")
                yaz(f"  DİKKAT: Kiralama isteğinin sonucu bilinmiyor. Kontrol et: {PANEL}\n"
                    "  Sonra şunu çalıştır: bulut-model bitir")
                return False
        if kimlik is not None:
            adim(f"Makine {kimlik} siliniyor...", f"Deleting machine {kimlik}...")
            if not vast.sil(kimlik):
                oturum.guncelle(etiket, asama="silinemedi", instance_id=kimlik)
                yaz(f"  DİKKAT: Makine {kimlik} SİLİNEMEDİ, ücret işliyor olabilir. Elle sil: {PANEL}")
                return False
            yaz("  Silindi ve doğrulandı.")
        oturum.guncelle(etiket, asama=oturum.KAPALI, kapanis="kurulum", kapandi=time.time())
        return True
    finally:
        ilerle(temizlik=False)
        for s in SINYALLER:
            signal.signal(s, _iptal)


def _kur(vast, a, model, h, t, acik_anahtar):
    etiket = ETIKET_ON + secrets.token_hex(4)
    saat = secim.azami_saat(t, h["boyut"], a["saat"], h["butce"])
    govde = {
        "image": a["imaj"], "disk": h["disk"], "label": etiket, "runtype": "ssh_direct",
        "target_state": "running", "cancel_unavail": True, "env": {"OLLAMA_HOST": "127.0.0.1:11434"},
        "onstart": uzak.acilis_betigi(acik_anahtar, saat * 3600, a["kurulum_dakika"] * 60,
                                      a["bosta_dakika"] * 60, a["baglam"] or secim.EN_AZ_BAGLAM),
    }
    simdi = time.time()
    oturum.yeni(etiket=etiket, model=model, asama="kiralaniyor", instance_id=None, gpu=t["gpu_name"],
                dph=float(t["dph_total"]), indirme_usd=secim.indirme_usd(t, h["boyut"]), baslangic=simdi,
                bitis=simdi + saat * 3600, yerel_port=a["yerel_port"], bosta_dakika=a["bosta_dakika"],
                butce=a.get("butce"), onceki_usd=a.get("onceki_usd", 0))
    kimlik, istek_gitti = None, False
    try:
        istek_gitti = True
        adim("Makine kiralanıyor...", "Renting the machine...", 1)
        try:
            kimlik = vast.olustur(t["id"], govde)
        except BelirsizHata as e:
            yaz(f"  {e}\n  Makine açılmış mı diye bakıyorum...")
            kimlik = _etiketten_bul(vast, etiket)
            if kimlik is None:
                raise Hata(c("Kiralama sonucu doğrulanamadı, yeni makine denenmedi.",
                             "Could not confirm the rental, so no other machine was tried.")) from e
        except VastHata as e:
            istek_gitti = False  # açıkça reddedildi
            if e.kod in (401, 402, 403) or "credit" in str(e).lower():
                raise
            raise MakineHata(str(e)) from e
        oturum.guncelle(etiket, instance_id=kimlik, asama="kuruluyor")
        son = time.time() + sn(a["kurulum_dakika"] * 60)
        makine = _bekle_calissin(vast, kimlik, min(son, time.time() + sn(15 * 60)))
        gercek = makine.get("dph_total")
        if isinstance(gercek, (int, float)) and gercek > float(t["dph_total"]) * 1.10 + 0.005:
            raise MakineHata(c(f"Gerçek fiyat (${gercek:.3f}/saat) onaylanandan yüksek.",
                               f"The real price (${gercek:.3f}/hour) is higher than the one you approved."))
        bitis = time.time() + saat * 3600
        try:
            vast.anahtar_ekle(kimlik, acik_anahtar)
        except Hata as e:
            yaz(f"  Not: SSH anahtarı API ile eklenemedi ({e}); açılış betiğindeki kullanılacak.")
        adres = _bekle_ssh(vast, etiket, kimlik)
        _bekle_koruma(etiket, adres)
        oturum.guncelle(etiket, ssh=list(adres), bitis=bitis)
        bekci.baslat(etiket)
        kok = f"http://127.0.0.1:{a['yerel_port']}"
        _bekle_ollama(kok)
        _gpu_kontrol(etiket, adres)
        _indir(kok, model, son)
        uyari = _yukle(kok, model, son)
        baglam = a["baglam"] or secim.EN_AZ_BAGLAM
        if not a["baglam"] and not uyari:
            try:
                baglam = en_genis_baglam(kok, model, etiket, adres, min(son, time.time() + 10 * 60))
            except (Hata, *AG_HATASI, KeyError) as e:
                uyari = c(f"Bağlam büyütülemedi, {baglam} token ile çalışıyor ({e}).",
                          f"Could not enlarge the context, it runs with {baglam} tokens ({e}).")
        if uzak.calistir(etiket, adres, f"touch {uzak.UZAK_DIZIN}/hazir && echo tamam") is None:
            raise MakineHata(c("Makineye 'hazır' bilgisi iletilemedi.", "Lost contact with the machine."))
        return oturum.guncelle(etiket, asama="hazir", baglam=baglam) | {"uyari": uyari}
    except BaseException as e:
        if not isinstance(e, MakineHata):
            yaz("\n  İptal edildi." if isinstance(e, Iptal) else f"\n  Durduruldu: {e}")
        if not _temizle(vast, etiket, kimlik, istek_gitti):
            raise Hata(c("Makinenin silindiği doğrulanamadı.",
                         f"The machine may still be running and costing money. Check {PANEL}")) from e
        if isinstance(e, Iptal) or _gec_iptal:
            raise Hata(c("İptal edildi, açık makine kalmadı.", "Cancelled. No machine is left running.")) from None
        raise


def _bekle_calissin(vast, kimlik, son):
    onceki = None
    while time.time() < son:
        m = vast.makine(kimlik)
        durum = m and m.get("actual_status")
        if durum != onceki:
            adim(f"Makine durumu: {durum or 'hazırlanıyor'}", f"Machine is starting ({durum or 'preparing'})...", 2)
            onceki = durum
        if durum == "running":
            return m
        if durum in ("exited", "unknown", "offline"):
            raise MakineHata(c(f"Makine açılamadı ({durum}).", f"The machine did not start ({durum})."))
        time.sleep(sn(10))
    raise MakineHata(c("Makine zamanında açılmadı.", "The machine did not start in time."))


def _bekle_ssh(vast, etiket, kimlik):
    adim("SSH bağlantısı bekleniyor...", "Waiting for the secure connection...", 3)
    son = time.time() + max(3, sn(5 * 60))
    while time.time() < son:
        for adres in uzak.ssh_adresleri(vast.makine(kimlik) or {}):
            if uzak.calistir(etiket, adres, "echo tamam") is not None:
                return adres
        time.sleep(sn(10))
    raise MakineHata(c("SSH bağlantısı kurulamadı.", "The secure (SSH) connection failed."))


def _bekle_koruma(etiket, adres):
    """Makine kendini silebildiğini kanıtlamadan devam etme."""
    adim("Otomatik silme koruması doğrulanıyor...", "Checking that the machine can delete itself...")
    son = time.time() + max(3, sn(5 * 60))
    durum = ""
    while time.time() < son:
        durum = (uzak.calistir(etiket, adres, f"cat {uzak.UZAK_DIZIN}/durum") or "").strip()
        if durum.endswith("tamam"):
            return
        if "hata" in durum:
            break
        time.sleep(sn(5))
    raise MakineHata(c(f"Otomatik silme koruması çalışmıyor ({durum or 'yanıt yok'}).",
                       f"The automatic delete protection does not work ({durum or 'no answer'})."))


def _json(adres, govde=None, sure=10):
    istek = urllib.request.Request(adres, data=None if govde is None else json.dumps(govde).encode(),
                                   headers={"Content-Type": "application/json"})
    with _yerel.open(istek, timeout=sure) as y:
        return json.load(y)


AG_HATASI = (OSError, http.client.HTTPException, ValueError)


def _bekle_ollama(kok):
    adim("Ollama bekleniyor...", "Waiting for Ollama...")
    son = time.time() + max(5, sn(3 * 60))
    while time.time() < son:
        try:
            yaz(f"  Ollama {_json(kok + '/api/version')['version']} hazır.")
            return
        except (*AG_HATASI, KeyError):
            time.sleep(sn(3))
    raise MakineHata(c("Ollama yanıt vermedi.", "Ollama did not answer."))


def _gpu_kontrol(etiket, adres):
    """Ollama kartı kullanamıyorsa (ör. eski sürücü) sessizce işlemciye düşer; modeli indirmeden anla."""
    adim("GPU kontrol ediliyor...", "Checking that Ollama can use the GPU...")
    son = time.time() + max(3, sn(40))
    while time.time() < son:
        satirlar = uzak.calistir(etiket, adres, f"grep -E 'inference compute|too old' {uzak.UZAK_DIZIN}/ollama.log") or ""
        if "inference compute" in satirlar:
            if re.search(r"library=(?!cpu\b)\w", satirlar):
                return
            eski = "too old" in satirlar
            raise MakineHata(c("Ollama bu makinenin ekran kartını kullanamıyor" + (" (NVIDIA sürücüsü eski)." if eski else "."),
                               "Ollama cannot use this machine's GPU" + (" (its NVIDIA driver is too old)." if eski else ".")))
        time.sleep(sn(3))
    yaz("  Not: GPU bilgisi okunamadı, model yüklenince yeniden bakılacak.")


def _indir(kok, model, son):
    """İndirme bağlantı kopsa da kaldığı yerden sürer."""
    adim(f"{model} indiriliyor...", f"Downloading {model}...", 4)
    son_yazi = 0
    while time.time() < son:
        katman = {}
        try:
            istek = urllib.request.Request(kok + "/api/pull", data=json.dumps({"model": model}).encode(),
                                           headers={"Content-Type": "application/json"})
            with _yerel.open(istek, timeout=max(5, sn(120))) as y:
                for satir in y:
                    v = json.loads(satir)
                    if v.get("error"):
                        raise MakineHata(c(f"İndirme hatası: {v['error']}", f"Download error: {v['error']}"))
                    if v.get("status") == "success":
                        yaz("  İndirme tamam.          ")
                        return
                    if v.get("total"):
                        katman[v.get("digest")] = (v.get("completed", 0), v["total"])
                    if katman and time.time() - son_yazi > 2:
                        son_yazi = time.time()
                        inen, toplam = (sum(x) for x in zip(*katman.values()))
                        yaz(f"  %{100 * inen / toplam:.0f}  {inen / 1e9:.1f} / {toplam / 1e9:.1f} GB", end="\r")
                        ilerle(inen=inen, toplam=toplam)
                    if time.time() > son:
                        break
        except AG_HATASI as e:
            yaz(f"  Bağlantı koptu, devam ediliyor ({e})")
        time.sleep(sn(5))
    raise MakineHata(c("Model kurulum süresi içinde indirilemedi.", "The model did not download in time."))


def _yukle(kok, model, son):
    """Modeli GPU'ya yükler; tamamı sığmadıysa uyarı metni döner."""
    adim("Model GPU'ya yükleniyor...", "Loading the model into GPU memory...", 5)
    try:
        _json(kok + "/api/generate", {"model": model}, max(5, min(600, son - time.time())))
        for m in _json(kok + "/api/ps").get("models") or []:
            if m.get("size") and m.get("size_vram", 0) < m["size"]:
                yuzde = f"{100 * m.get('size_vram', 0) / m['size']:.0f}"
                return c(f"Modelin yalnızca %{yuzde} kadarı GPU'da, yavaş çalışır. Daha küçük --baglam dene.",
                         f"Only {yuzde}% of the model is on the GPU, so it will be slow. Try a smaller context.",
                         f"Modelin yalnızca %{yuzde} kadarı ekran kartına sığdı, yavaş çalışır. Daha küçük bir model seç.")
    except urllib.error.HTTPError as e:
        return c(f"Model indirildi ama ön yükleme başarısız oldu (HTTP {e.code}).",
                 f"The model was downloaded but could not be preloaded (HTTP {e.code}).")
    except AG_HATASI as e:
        return c(f"Model indirildi ama ön yükleme doğrulanamadı ({e}).",
                 f"The model was downloaded but preloading could not be confirmed ({e}).")
    return None


def _yuklu(kok, model):
    for m in _json(kok + "/api/ps").get("models") or []:
        if m.get("name") in (model, model + ":latest"):
            return m
    return None


def _dene_baglam(kok, model, etiket, adres, baglam, son):
    """Modeli bu bağlamla yükler. Tamamı GPU'ya sığdıysa (dolu, toplam) MiB, sığmadıysa None."""
    try:
        _json(kok + "/api/generate", {"model": model, "options": {"num_ctx": baglam}}, max(5, min(300, son - time.time())))
    except urllib.error.HTTPError:
        return None
    m, g = _yuklu(kok, model), uzak.gpu(etiket, adres)
    if not m or not g:
        raise Hata(c("GPU belleği okunamadı", "could not read the GPU memory"))
    dolu, toplam = g["vram_mib"], g["vram_toplam_mib"]
    return (dolu, toplam) if m["size_vram"] >= m["size"] and toplam - dolu >= VRAM_PAYI else None


def en_genis_baglam(kok, model, etiket, adres, son):
    """GPU'ya tam sığan en büyük bağlamı deneyerek bulur ve makinedeki modele kaydeder.

    Bellek ihtiyacı modele göre çok değiştiği için hesaplanmaz, ölçülür: iki yüklemeden token başına bellek
    bulunur, kalan yere göre büyütülür. Değer modelin kendi num_ctx'i olur; her istemci onu kullanır."""
    adim("GPU'ya sığan en büyük bağlam aranıyor...", "Finding the largest context that fits the GPU...")
    bilgi = _json(kok + "/api/show", {"model": model}).get("model_info") or {}
    ust = max([int(v) for k, v in bilgi.items() if k.endswith(".context_length")] or [secim.EN_AZ_BAGLAM])
    iyi = min(secim.EN_AZ_BAGLAM, ust)
    olcu = _dene_baglam(kok, model, etiket, adres, iyi, son)
    if not olcu:
        raise Hata(c("model karta tam sığmıyor", "the model does not fully fit the card"))
    egim, kotu, aday = None, None, min(4 * iyi, ust)
    for _ in range(8):
        if aday <= iyi or time.time() > son:
            break
        yeni = _dene_baglam(kok, model, etiket, adres, aday, son)
        yaz(f"  {aday} token: {'sığdı' if yeni else 'sığmadı'}")
        if yeni:
            egim = (yeni[0] - olcu[0]) / (aday - iyi)
            iyi, olcu = aday, yeni
            sonraki = iyi + (olcu[1] - olcu[0] - VRAM_PAYI) / egim if egim > 0 else ust
        else:
            kotu = aday
            sonraki = aday * 0.94 if egim else (iyi + aday) / 2
        sonraki = min(sonraki, ust, kotu - 1 if kotu else ust)
        aday = ust if sonraki >= ust else int(sonraki) // 4096 * 4096
        if aday < iyi * 1.04:
            break
    baglam_kaydet(kok, model, iyi, son)
    return iyi


def baglam_kaydet(kok, model, baglam, son):
    """Bağlamı makinedeki modelin varsayılanı yapar ve gerçekten öyle yüklendiğini doğrular."""
    adim(f"Bağlam {baglam} token olarak ayarlanıyor...", f"Setting the context to {baglam} tokens...")
    _json(kok + "/api/create", {"model": model, "from": model, "parameters": {"num_ctx": baglam}, "stream": False}, 60)
    _json(kok + "/api/generate", {"model": model}, max(5, min(300, son - time.time())))
    m = _yuklu(kok, model)
    if not m or m.get("context_length") != baglam or m["size_vram"] < m["size"]:
        raise Hata(c("ayar doğrulanamadı", "the setting could not be confirmed"))


def baglam_ayarla(model, baglam):
    """Açık oturumda bir modelin bağlamını ayarlar; 0 = sığan en büyük."""
    d = oturum.acik()
    if not d or d["asama"] != "hazir":
        raise Hata(c("Hazır bir oturum yok.", "There is no running cloud session."))
    model, kok, son = model or d["model"], f"http://127.0.0.1:{d['yerel_port']}", time.time() + 10 * 60
    try:
        adlar = [m["name"] for m in _json(kok + "/api/tags").get("models") or []]
        if model not in adlar and model + ":latest" not in adlar:
            raise Hata(c(f"{model} bu makinede yok. Olanlar: {', '.join(adlar)}", f"{model} is not on this machine."))
        for m in _json(kok + "/api/ps").get("models") or []:
            if m["name"] not in (model, model + ":latest"):
                _json(kok + "/api/generate", {"model": m["name"], "keep_alive": 0}, 60)  # bellek boşalsın
        if baglam:
            baglam_kaydet(kok, model, baglam, son)
        else:
            baglam = en_genis_baglam(kok, model, d["etiket"], tuple(d["ssh"]), son)
    except (*AG_HATASI, KeyError) as e:
        raise Hata(c(f"Bağlam ayarlanamadı: {e}", f"Could not set the context: {e}")) from e
    if model == d["model"]:
        oturum.guncelle(d["etiket"], baglam=baglam)
    return model, baglam


def uzat(vast, a, ek_saat, onayla):
    """Açık oturumun silinme saatini ileri alır. Modele ve tünele dokunmaz."""
    d = oturum.acik()
    if not d or d["asama"] != "hazir":
        raise Hata(c("Hazır bir oturum yok.", "There is no running cloud session."))
    m = vast.makine(d["instance_id"])
    if not m:
        raise Hata(c("Makine artık yok.", "The machine is gone."))
    simdi, yeni, etiket, adres = time.time(), d["bitis"] + ek_saat * 3600, d["etiket"], tuple(d["ssh"])
    kalan_usd = max(0, yeni - simdi) / 3600 * d["dph"]
    toplam = harcama(d) + kalan_usd
    if toplam > a["max_oturum_usd"]:
        raise ButceHata(c(f"Oturum toplamı ${toplam:.2f} olur, sınırın ${a['max_oturum_usd']:.2f}.",
                     f"The session would cost ${toplam:.2f}, your limit is ${a['max_oturum_usd']:.2f}."))
    kredi = vast.kredi()
    if kredi < kalan_usd * 1.1:
        raise ButceHata(c(f"Kredin yetersiz (${kredi:.2f}).", f"Not enough credit (${kredi:.2f})."))
    if m.get("end_date") and m["end_date"] < yeni + 600:
        raise Hata(c("Makinenin sahibi bu kadar uzun süre vermiyor.", "The host does not offer the machine for that long."))
    if not onayla(yeni, ek_saat * d["dph"], toplam):
        return None
    # Koruma süreci bitiş saatini açılışta okur: dosyayı yaz, süreci kapat; açılış betiği onu hemen yeniden başlatır.
    D = uzak.UZAK_DIZIN
    if uzak.calistir(etiket, adres, f"D={D}; ! grep -q siliniyor $D/durum && echo {int(yeni)} >$D/bitis.t && "
                                    f"mv $D/bitis.t $D/bitis && echo 'bekle uzatma' >$D/durum && "
                                    f'pkill -f "^bash $D/nobetci[.]sh"') is None:
        raise Hata(c("Makinedeki bitiş saati değiştirilemedi, eski saat geçerli.", "Could not change the end time on the machine."))
    son = time.time() + max(20, sn(90))
    while time.time() < son:
        yanit = (uzak.calistir(etiket, adres, f'D={D}; cat $D/bitis $D/durum; pgrep -f "^bash $D/nobetci[.]sh"') or "").split()
        if yanit[:2] == [str(int(yeni)), "tamam"] and len(yanit) == 3:
            return oturum.guncelle(etiket, bitis=yeni)
        time.sleep(max(0.5, sn(3)))
    # Yerel saat değişmedi: makinedeki koruma çalışmasa bile bekçi eski saatte siler.
    raise Hata(c("Makinedeki koruma doğrulanamadı; bu bilgisayar makineyi eski saatte silecek.",
                 "Could not confirm the protection on the machine; this computer deletes it at the old time."))


def bitir(vast, hepsi, onayla):
    """Oturumu kapatır. Yalnızca bulut-model etiketli makinelere dokunur."""
    d = oturum.acik()
    tamam = True
    if d:
        kimlik = d["instance_id"] or _etiketten_bul(vast, d["etiket"], deneme=3)
        if kimlik is None:
            yaz("Bu oturuma ait makine bulunamadı, kayıt kapatılıyor.")
        else:
            adim(f"Makine {kimlik} siliniyor...", f"Deleting machine {kimlik}...")
            tamam = vast.sil(kimlik)
        # Bekçi en son durur: silme başarısızsa denemeyi sürdürsün.
        if tamam:
            bekci.durdur(d)
            oturum.guncelle(d["etiket"], asama=oturum.KAPALI, kapanis="kullanici", kapandi=time.time())
            if kimlik is not None:
                yaz(f"Silindi ve doğrulandı. Tahmini harcama: ${harcama(d):.2f}")
        else:
            oturum.guncelle(d["etiket"], asama="silinemedi", instance_id=kimlik)
            yaz(f"DİKKAT: Makine {kimlik} SİLİNEMEDİ, ücret işliyor olabilir. Elle sil: {PANEL}")
    kalan = [m for m in vast.makinelerim() if not d or m.get("label") != d["etiket"]]
    if kalan and hepsi:
        for m in kalan:
            yaz(f"Açık kalmış: {m['id']} {m.get('gpu_name')} ({m.get('label')})")
        if onayla(len(kalan)):
            for m in kalan:
                silindi = vast.sil(m["id"])
                tamam = tamam and silindi
                yaz(f"{m['id']}: {'silindi' if silindi else 'SİLİNEMEDİ, elle sil: ' + PANEL}")
    elif kalan:
        yaz(f"Açık kalmış {len(kalan)} bulut-model makinesi daha var. Silmek için: bulut-model bitir --hepsi")
        tamam = False
    elif not d:
        yaz("Açık bulut-model makinesi yok.")
    return tamam


def kapanis_metni(kod):
    return {"sure": c("süre doldu", "time limit reached"),
            "yok": c("makine kendini sildi (süre ya da boşta kalma)", "machine deleted itself (time or idle limit)"),
            "kurulum": c("kurulum tamamlanmadı", "setup did not finish"),
            "kullanici": c("sen bitirdin", "ended by you")}.get(kod, "")


def harcama(d, simdi=None):
    """Kiralama anından itibaren saatlik ücret + tahmini indirme trafiği + yerine geçtiği makinelerin harcaması."""
    son = d.get("kapandi") or simdi or time.time()
    return max(0, son - d["baslangic"]) / 3600 * d["dph"] + d["indirme_usd"] + d.get("onceki_usd", 0)
