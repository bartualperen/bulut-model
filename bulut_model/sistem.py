"""İşletim sistemine göre değişen her şey: kilitler, süreçler, bildirim, pencere. Linux ve Windows."""
import functools
import os
import shutil
import signal
import ssl
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

WINDOWS = os.name == "nt"
DONUK = bool(getattr(sys, "frozen", False))  # PyInstaller ile paketlenmiş .exe
# Penceresiz çalışırken her ssh çağrısı siyah bir konsol açmasın.
GIZLI = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
SINYALLER = tuple(getattr(signal, ad) for ad in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK") if hasattr(signal, ad))
SSH_YOK = ("Windows'un OpenSSH istemcisi bulunamadı. Ayarlar > Sistem > İsteğe bağlı özellikler > Özellik ekle "
           "bölümünden 'OpenSSH İstemcisi'ni kur, sonra programı yeniden aç."
           if WINDOWS else "ssh ve ssh-keygen bulunamadı. OpenSSH istemcisini kur (örnek: sudo apt install openssh-client).")


def ssh_var():
    return bool(shutil.which("ssh") and shutil.which("ssh-keygen"))


@functools.cache
def https():
    """Windows kök sertifikaları ancak gerektikçe indirir; yeni bir bilgisayarda Python onları göremeyebilir.
    Bu yüzden Windows paketine Mozilla'nın listesi (kokler.pem) de konur."""
    b = ssl.create_default_context()
    ek = Path(__file__).with_name("kokler.pem")
    if ek.exists():
        b.load_verify_locations(cadata=ek.read_text(encoding="ascii"))
    return b


# ── dosyalar ──
def _israrla(is_):
    """Windows'ta dosyayı o anda başka bir süreç okuyorsa kısa süre izin hatası gelir."""
    for _ in range(60 if WINDOWS else 0):
        try:
            return is_()
        except PermissionError:
            time.sleep(0.03)
    return is_()


def metin_oku(dosya):
    return _israrla(lambda: Path(dosya).read_text(encoding="utf-8"))


def yerine_koy(gecici, dosya):
    _israrla(lambda: os.replace(gecici, dosya))


def kilitle(f, bekle):
    """Dosya kapanınca ya da süreç ölünce kendiliğinden bırakılır. Dolu ve beklenmeyecekse BlockingIOError."""
    if not WINDOWS:
        import fcntl
        return fcntl.flock(f, fcntl.LOCK_EX | (0 if bekle else fcntl.LOCK_NB))
    import msvcrt
    while True:
        f.seek(0)
        try:
            return msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            if not bekle:
                raise BlockingIOError from None
            time.sleep(0.05)


# ── süreçler ──
def kendi_komutu(*arg):
    return [sys.executable, *arg] if DONUK else [sys.executable, "-m", "bulut_model", *arg]


def arka_planda(arg, gunluk):
    """bulut-model'i ayrı bir süreç olarak çalıştırır; onu açan program kapansa da sürer."""
    ortam = dict(os.environ)
    if DONUK:  # açan .exe kapanınca silinen geçici klasörü paylaşmasın
        ortam["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    ek = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS \
        else {"start_new_session": True}
    with open(gunluk, "a", encoding="utf-8") as f:
        return subprocess.Popen(kendi_komutu(*arg), stdin=subprocess.DEVNULL, stdout=f, stderr=f, env=ortam,
                                cwd=Path(gunluk).parent if DONUK else Path(__file__).resolve().parent.parent, **ek)


def surecler():
    """Çalışan süreçlerin numaraları."""
    if not WINDOWS:
        return [int(p.name) for p in Path("/proc").glob("[0-9]*")]
    import ctypes
    from ctypes import wintypes as w
    dizi, dolu = (w.DWORD * 65536)(), w.DWORD()
    ctypes.WinDLL("kernel32").K32EnumProcesses(ctypes.byref(dizi), ctypes.sizeof(dizi), ctypes.byref(dolu))
    return [p for p in dizi[:dolu.value // ctypes.sizeof(w.DWORD)] if p]


def komut_satiri(pid):
    """Sürecin komut satırı parçaları; süreç yoksa ya da okunamıyorsa boş liste."""
    try:
        pid = int(pid)
        if not WINDOWS:
            return Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace").split("\0")
        return _win_komut_satiri(pid)
    except (OSError, ValueError, TypeError):
        return []


def _win_komut_satiri(pid):
    import ctypes
    from ctypes import wintypes as w

    class Metin(ctypes.Structure):
        _fields_ = [("bayt", w.USHORT), ("en_cok", w.USHORT), ("yer", ctypes.c_void_p)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes, k.OpenProcess.restype = (w.DWORD, w.BOOL, w.DWORD), w.HANDLE
    k.GetExitCodeProcess.argtypes = (w.HANDLE, ctypes.POINTER(w.DWORD))
    k.CloseHandle.argtypes = (w.HANDLE,)
    k.LocalFree.argtypes, k.LocalFree.restype = (ctypes.c_void_p,), ctypes.c_void_p
    nt = ctypes.WinDLL("ntdll").NtQueryInformationProcess
    nt.argtypes = (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.ULONG, ctypes.POINTER(w.ULONG))
    nt.restype = ctypes.c_long
    ayir = ctypes.WinDLL("shell32").CommandLineToArgvW
    ayir.argtypes, ayir.restype = (w.LPCWSTR, ctypes.POINTER(ctypes.c_int)), ctypes.POINTER(w.LPWSTR)

    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return []
    try:
        kod = w.DWORD()
        if not k.GetExitCodeProcess(h, ctypes.byref(kod)) or kod.value != 259:  # STILL_ACTIVE
            return []
        boy = w.ULONG(0)
        nt(h, 60, None, 0, ctypes.byref(boy))  # ProcessCommandLineInformation
        tampon = ctypes.create_string_buffer(boy.value or 1)
        if not boy.value or nt(h, 60, tampon, boy, ctypes.byref(boy)) < 0:
            return []
        m = Metin.from_buffer(tampon)
        satir = ctypes.wstring_at(m.yer, m.bayt // 2) if m.yer else ""
    finally:
        k.CloseHandle(h)
    if not satir.strip():
        return []
    n = ctypes.c_int()
    parca = ayir(satir, ctypes.byref(n))
    try:
        return [parca[i] for i in range(n.value)]
    finally:
        k.LocalFree(parca)


def durdur(pid, zorla=False):
    """Süreci kapatır. Windows'ta süreç uyarılmaz, hemen kapanır."""
    os.kill(int(pid), signal.SIGKILL if zorla and not WINDOWS else signal.SIGTERM)


# ── süren kurulumu iptal etme ──
def iptal_iste(pid, dosya):
    if WINDOWS:  # orada sürece sinyal gönderilemiyor; kurulum bu dosyayı izler
        return Path(dosya).write_text(str(int(pid)), encoding="utf-8")
    os.kill(pid, signal.SIGTERM)


def iptal_dinle(dosya):
    """Windows'ta iptal dosyasını sinyale çevirir. Dönen işlev dinlemeyi bitirir."""
    if not WINDOWS:
        return lambda: None
    dosya, bitti = Path(dosya), threading.Event()

    def izle():
        while not bitti.wait(0.3):
            try:
                benim = metin_oku(dosya).strip() == str(os.getpid())
                if benim:
                    _israrla(dosya.unlink)
            except OSError:
                continue
            if benim:
                signal.raise_signal(signal.SIGINT)
    threading.Thread(target=izle, daemon=True).start()
    return bitti.set


# ── masaüstü ──
def kutu(metin):
    """Konsolu olmayan program hatasını yalnızca böyle gösterebilir."""
    if WINDOWS:
        import ctypes
        ctypes.WinDLL("user32").MessageBoxW(None, metin, "Bulut Model", 0x10)


_TOAST = """$ErrorActionPreference='Stop'
[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02')
$t=$x.GetElementsByTagName('text')
[void]$t.Item(0).AppendChild($x.CreateTextNode($env:BM_BASLIK))
[void]$t.Item(1).AppendChild($x.CreateTextNode($env:BM_METIN))
$b=[Windows.UI.Notifications.ToastNotification]::new($x)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('BulutModel').Show($b)"""


def bildirim(baslik, metin):
    """Masaüstü bildirimi. Gösterilemezse sessizce geçer; True = gösterildi."""
    try:
        if not WINDOWS:
            return subprocess.run(["notify-send", "-a", "bulut-model", baslik, metin], timeout=5, check=False).returncode == 0
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AppUserModelId\BulutModel") as k:
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Bulut Model")
        return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _TOAST], timeout=30, check=False,
                              env={**os.environ, "BM_BASLIK": baslik, "BM_METIN": metin}, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **GIZLI).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _tarayici():
    """Adres çubuğu olmadan pencere açabilen tarayıcı (Windows'ta Edge hep vardır)."""
    if WINDOWS:
        for kok in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"):
            for yol in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
                if os.environ.get(kok) and (p := Path(os.environ[kok]) / yol).exists():
                    return str(p)
        return None
    adlar = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser")
    return next(filter(None, map(shutil.which, adlar)), None)


def pencere_ac(adres, profil):
    """Uygulama penceresini açar; uygun tarayıcı yoksa varsayılan tarayıcıda sekme açar."""
    if t := _tarayici():
        if t.startswith("/snap/"):  # snap tarayıcılar gizli klasörlere yazamaz
            profil = Path.home() / "snap" / Path(t).name / "common/bulut-model"
        try:
            subprocess.Popen([t, f"--app={adres}", f"--user-data-dir={profil}", "--no-first-run",
                              "--no-default-browser-check", "--window-size=1120,820"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=not WINDOWS)
            return
        except OSError:
            pass
    webbrowser.open(adres)
