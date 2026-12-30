"""Bu bilgisayarda gereken her parçayı dener. Hiçbir şey kiralamaz, anahtar istemez, kayıtlı oturuma dokunmaz."""
import os
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, akis, ayar, oturum, pencere, secim, sistem, uzak


def _bekle(kosul, sure=20):
    son = time.time() + sure
    while time.time() < son:
        if kosul():
            return True
        time.sleep(0.1)
    return False


def _gerek(kosul, neden):
    if not kosul:
        raise RuntimeError(neden)


class Uyari(Exception):
    """Eksik ama programın çalışmasına engel değil."""


def ssh():
    _gerek(sistem.ssh_var(), sistem.SSH_YOK)
    s = subprocess.run(["ssh", "-V"], capture_output=True, stdin=subprocess.DEVNULL, timeout=20, **sistem.GIZLI)
    return (s.stderr or s.stdout).decode(errors="replace").strip()


def ssh_dosyalari():
    _gerek(uzak.anahtar_uret().startswith("ssh-ed25519 "), "anahtar üretilemedi")
    s = subprocess.run(uzak.ssh_komutu("x", ("127.0.0.1", 22), "-G"), capture_output=True, stdin=subprocess.DEVNULL,
                       timeout=20, **sistem.GIZLI)
    cikti = s.stdout.decode(errors="replace").lower()
    satir = next((x for x in cikti.splitlines() if x.startswith("userknownhostsfile")), "")
    _gerek(satir.strip().strip('"').endswith("known_hosts.x") and satir.count("known_hosts") == 1,
           f"ssh klasör yolunu yanlış okudu: {satir or s.stderr.decode(errors='replace')}")


def dosyalar():
    dosya = ayar.durum_dizini() / "deneme"
    for n in range(20):
        ayar.gizli_yaz(dosya, f"ğüş {n}")
        _gerek(sistem.metin_oku(dosya) == f"ğüş {n}", "yazılan dosya aynı okunmadı")
    with oturum.komut_kilidi():
        try:
            with oturum.komut_kilidi():
                pass
        except oturum.Mesgul:
            return
    raise RuntimeError("kilit ikinci işlemi durdurmadı")


def _surec():
    gunluk = ayar.durum_dizini() / "deneme.log"
    gunluk.unlink(missing_ok=True)
    p = sistem.arka_planda(["_dene"], gunluk)
    if not _bekle(lambda: "hazır" in sistem.metin_oku(gunluk)):
        raise RuntimeError(f"arka plan süreci açılmadı (kod {p.poll()}): {sistem.metin_oku(gunluk)[-300:]}")
    return p


def surec_izleme():
    p = _surec()
    _gerek("_dene" in sistem.komut_satiri(p.pid) and p.pid in sistem.surecler(), "sürecin komut satırı okunamadı")
    sistem.durdur(p.pid)
    p.wait(timeout=15)
    _gerek(not sistem.komut_satiri(p.pid), "kapanan süreç hâlâ çalışıyor görünüyor")


def iptal():
    p = _surec()
    basla = time.time()
    sistem.iptal_iste(p.pid, akis.iptal_dosyasi())
    _gerek(p.wait(timeout=20) == 130, f"iptal isteği düzgün işlenmedi (kod {p.returncode})")
    return f"{time.time() - basla:.1f} sn"


def bekle():
    """'_dene' süreci: kurulumun iptal düzeneğiyle bekler."""
    for s in sistem.SINYALLER:
        signal.signal(s, akis._iptal)
    sistem.iptal_dinle(akis.iptal_dosyasi())
    print("hazır", flush=True)
    time.sleep(40)
    sys.exit(1)


def port():
    with socket.create_server(("127.0.0.1", 0)) as s:
        _gerek(not akis.port_bos_mu(s.getsockname()[1]), "dolu port boş görünüyor")


def sayfa():
    u = pencere.Uygulama()
    threading.Thread(target=u.sunucu.serve_forever, daemon=True).start()
    try:
        ac = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for yol in pencere.DOSYALAR:
            with ac.open(u.adres + yol, timeout=10) as y:
                _gerek(y.status == 200 and len(y.read()) > 100, f"{yol} açılmadı")
    finally:
        u.sunucu.shutdown()
    t = sistem._tarayici()
    return Path(t).stem if t else "Edge ya da Chrome yok, varsayılan tarayıcıda açılacak"


def vast():
    try:
        urllib.request.urlopen(ayar.api_adresi() + "/api/v0/users/current/", timeout=30, context=sistem.https()).close()
    except urllib.error.HTTPError as e:
        _gerek(e.code in (401, 403), f"beklenmeyen yanıt: {e.code}")  # anahtarsız istek: reddedilmesi doğru


def kayit():
    return f"gpt-oss:20b {secim.model_boyutu('gpt-oss:20b') / 1e9:.1f} GB"


def bildirim():
    if not sistem.bildirim("Bulut Model", "Bildirimler çalışıyor."):
        raise Uyari("gösterilemedi, program yine de çalışır")


KONTROLLER = (("OpenSSH", ssh), ("SSH anahtarı ve klasör adı", ssh_dosyalari), ("Dosya yazma ve kilit", dosyalar),
              ("Arka plan süreci", surec_izleme), ("Kurulumu iptal etme", iptal), ("Yerel port", port),
              ("Pencere", sayfa), ("Vast.ai bağlantısı", vast), ("Ollama kütüphanesi", kayit), ("Bildirim", bildirim))


def calis():
    satirlar, hatali = [], 0

    def yaz(s):
        satirlar.append(s)
        print(s, flush=True)
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if pythonw.exists():  # pencere uygulaması da bununla çalışır
        sys.executable = str(pythonw)
    yaz(f"Bulut Model {__version__}, {platform.platform()}, Python {platform.python_version()}")
    yaz("Hiçbir şey kiralanmaz.\n")
    eski = {ad: os.environ.get(ad) for ad in ("XDG_CONFIG_HOME", "XDG_STATE_HOME")}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as g:
        for ad in eski:  # gerçek ayar ve oturuma dokunma; boşluklu ve Türkçe harfli klasörle dene
            os.environ[ad] = str(Path(g) / "Ömer Şahin" / ad)
        try:
            for ad, is_ in KONTROLLER:
                try:
                    ek = is_()
                    yaz(f"[TAMAM] {ad}" + (f": {ek}" if ek else ""))
                except Uyari as e:
                    yaz(f"[UYARI] {ad}: {e}")
                except Exception as e:
                    hatali += 1
                    yaz(f"[SORUN] {ad}: {e or type(e).__name__}")
        finally:
            for ad, deger in eski.items():
                os.environ.pop(ad) if deger is None else os.environ.__setitem__(ad, deger)
    yaz("\nHer şey hazır." if not hatali else f"\n{hatali} sorun var.")
    dosya = ayar.durum_dizini() / "kontrol.txt"
    dosya.write_text("\n".join(satirlar), encoding="utf-8")
    print(f"Sonuç şu dosyada da var: {dosya}")
    return 1 if hatali else 0
