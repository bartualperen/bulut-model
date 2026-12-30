"""Arka planda çalışır: SSH tünelini ayakta tutar, süre dolunca makineyi bu taraftan da siler."""
import os
import signal
import subprocess
import time

from . import ayar, oturum, sistem, uzak
from .ayar import Hata, c, sn
from .vast import Vast

UZAT_ONCE = 600  # bitişe bu kadar saniye kala, model kullanılıyorsa süreyi uzat
AKTIF = 900  # son istek bu kadar saniye içindeyse model kullanılıyor sayılır
PAY = 120  # makine kendini silemezse bu kadar saniye sonra biz sileriz


def bildir(baslik, metin):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {baslik}: {metin}", flush=True)
    if not os.environ.get("BULUT_MODEL_API"):
        sistem.bildirim(baslik, metin)


def _bizim_mi(pid, etiket):
    return oturum.surec_mi(pid, "_bekci", etiket)


def baslat(etiket):
    p = sistem.arka_planda(["_bekci", etiket], ayar.durum_dizini() / "bekci.log")
    if not sistem.DONUK:
        oturum.guncelle(etiket, bekci_pid=p.pid)
        return p
    # Tek dosyalık .exe kendini iki süreç olarak açar; gerçek numarayı bekçi açılınca kendisi yazar.
    for _ in range(200):
        d = oturum.oku()
        if p.poll() is not None or not d or d["etiket"] != etiket or calisiyor(d):
            break
        time.sleep(0.1)
    return p


def calisiyor(d):
    return _bizim_mi(d.get("bekci_pid"), d["etiket"])


def _tunel_kapat(etiket):
    """Bu oturumun tünellerini kapatır (önceki bir bekçiden kalan dahil)."""
    iz = "known_hosts." + etiket
    for pid in sistem.surecler():
        satir = sistem.komut_satiri(pid)
        if "-N" in satir and any(iz in x for x in satir):
            try:
                sistem.durdur(pid)
            except OSError:
                pass


def _oto_uzat(vast, d):
    """Süre dolmak üzere: model kullanılıyorsa bütçe içinde en çok 1 saat uzatır."""
    from . import akis
    try:
        a = ayar.yukle()
        if not a["oto_uzat"]:
            return "kapali"
        bosta = uzak.bosta_sn(d["etiket"], tuple(d["ssh"]))
        if bosta is None or bosta > min(AKTIF, d["bosta_dakika"] * 60):
            return "bosta"
        butce = d.get("butce") or a["max_oturum_usd"]
        simdi = time.time()
        son_usd = akis.harcama(d, simdi) + max(0, d["bitis"] - simdi) / 3600 * d["dph"]
        ek = min(1, (butce - son_usd) / d["dph"] - 0.02)
        if ek < 0.25:
            return "butce"
        try:
            with oturum.komut_kilidi():
                akis.uzat(vast, a | {"max_oturum_usd": butce}, ek, lambda *_: True)
            return "uzatildi"
        except oturum.Mesgul:
            return "mesgul"
        except akis.ButceHata:
            return "butce"
    except Hata as e:
        print(e, flush=True)
        return "olmadi"


def _yeniden_olustur(vast, d):
    """Uzatılamayan ama kullanılan makineyi siler, aynı modeli aynı adreste yeni makinede başlatır."""
    from . import akis
    if not vast.sil(d["instance_id"]):
        return False
    d = oturum.guncelle(d["etiket"], asama=oturum.KAPALI, kapanis="sure", kapandi=time.time())
    _tunel_kapat(d["etiket"])
    for _ in range(100):
        if akis.port_bos_mu(d["yerel_port"]):
            break
        time.sleep(0.1)
    bildir(c("Bulut modeli taşınıyor", "Moving the cloud model"),
           c(f"Süre uzatılamadı. {d['model']} için yeni makine açılıyor, birkaç dakika sürer.",
             f"The time could not be extended. A new machine is being set up for {d['model']}."))
    komut = ["baslat", d["model"], "--evet", "--oto", "--saat", "1",
             "--port", str(d["yerel_port"]), "--onceki", f"{akis.harcama(d):.4f}"]
    if d.get("butce"):
        komut += ["--max-oturum", str(d["butce"])]
    sistem.arka_planda(komut, ayar.durum_dizini() / "bekci.log")
    return True


def durdur(d):
    _durdur(d)
    _tunel_kapat(d["etiket"])


def _durdur(d):
    if not calisiyor(d):
        return
    pid = int(d["bekci_pid"])
    sistem.durdur(pid)
    if sistem.WINDOWS:
        return
    for _ in range(50):
        if not _bizim_mi(pid, d["etiket"]):
            return
        try:  # kendi çocuğumuzsa zombi kalmasın
            os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            pass
        time.sleep(0.1)
    sistem.durdur(pid, zorla=True)


def calis(etiket):
    from . import akis
    ssh = None

    def cik(*_):
        _tunel_kapat(etiket)
        os._exit(0)
    signal.signal(signal.SIGTERM, cik)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
    if sistem.DONUK:
        oturum.guncelle(etiket, bekci_pid=os.getpid())
    vast = Vast(ayar.api_anahtari())
    son_kontrol = time.time()
    son_ssh = 0
    yok = 0
    uyarildi = False
    oto, son_oto = None, 0
    while True:
        d = oturum.oku()
        if not d or d["etiket"] != etiket or d["asama"] == oturum.KAPALI:
            cik()
        t = time.time()
        if (ssh is None or ssh.poll() is not None) and t - son_ssh >= sn(5) and akis.port_bos_mu(d["yerel_port"]):
            son_ssh = t
            ssh = subprocess.Popen(uzak.tunel_komutu(etiket, tuple(d["ssh"]), d["yerel_port"]),
                                   stdin=subprocess.DEVNULL, **sistem.GIZLI)
        kalan = d["bitis"] - t
        if d["asama"] == "hazir" and sn(45) < kalan <= UZAT_ONCE and t - son_oto >= sn(60):
            oto, son_oto = _oto_uzat(vast, d), time.time()
            if oto == "uzatildi":
                saat = time.strftime("%H:%M", time.localtime(oturum.oku()["bitis"]))
                bildir(c("Bulut modeli uzatıldı", "Cloud model extended"),
                       c(f"Kullanıldığı için {saat} saatine uzatıldı.", f"It is in use, so it now runs until {saat}."))
                continue
        if kalan <= 0 and d["asama"] == "hazir" and oto == "olmadi" and _yeniden_olustur(vast, d):
            cik()
        uyarildi = uyarildi and kalan <= 600  # süre uzatıldıysa yeniden uyar
        if d["asama"] == "hazir" and not uyarildi and kalan <= 600:
            uyarildi = True
            bildir(c("Bulut modeli kapanıyor", "Cloud model is about to end"),
                   c(f"{d['model']} yaklaşık {max(0, round(kalan / 60))} dk sonra silinecek."
                     + (" Harcama sınırına gelindi." if oto == "butce" else ""),
                     f"{d['model']} will be deleted in about {max(0, round(kalan / 60))} min."
                     + (" The spending limit is reached." if oto == "butce" else "")))
        if kalan <= -sn(PAY):
            if vast.sil(d["instance_id"]):
                oturum.guncelle(etiket, asama=oturum.KAPALI, kapanis="sure", kapandi=time.time())
                bildir(c("Bulut modeli kapandı", "Cloud model ended"), c("Süre doldu, makine silindi.", "Time is up, the machine was deleted."))
                cik()
            oturum.guncelle(etiket, asama="silinemedi")
            bildir(c("DİKKAT: makine silinemedi", "WARNING: machine not deleted"),
                   c("Elle sil: ", "Delete it by hand: ") + "https://cloud.vast.ai/instances/")
        elif t - son_kontrol >= sn(60):
            son_kontrol = t
            try:
                yok = yok + 1 if vast.yok_mu(d["instance_id"]) else 0
            except Hata as e:
                print(e, flush=True)
            if yok >= 3:
                oturum.guncelle(etiket, asama=oturum.KAPALI, kapanis="yok", kapandi=time.time())
                bildir(c("Bulut modeli kapandı", "Cloud model ended"),
                       c("Makine silinmiş (süre ya da boşta kalma sınırı).", "The machine is gone (time or idle limit)."))
                cik()
        time.sleep(sn(2))
