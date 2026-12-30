"""İşletim sistemine bağlı parçalar. Aynı testler Linux'ta ve Windows'ta çalışır."""
import os
import socket
import subprocess
import sys
import time

import pytest
from conftest import BIN, KOK, WINDOWS, bekle

from bulut_model import akis, ayar, sistem, uzak


def python(kod, *arg):
    return subprocess.Popen([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(KOK)!r})\n{kod}", *arg],
                            stdout=subprocess.PIPE, text=True)


def test_kilit_surecler_arasi(tmp_path):
    kod = "from bulut_model import sistem; f = open(sys.argv[1], 'a'); sistem.kilitle(f, True); print('tamam', flush=True); sys.stdin.read()"
    p = subprocess.Popen([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(KOK)!r}); {kod}", str(tmp_path / "k")],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline() == "tamam\n"
    with open(tmp_path / "k", "a") as f:
        with pytest.raises(BlockingIOError):
            sistem.kilitle(f, False)
        p.kill()  # ölen sürecin kilidi kalmaz
        p.wait()
        sistem.kilitle(f, True)


def test_komut_satiri_ve_durdur():
    p = python("import time; print(1, flush=True); time.sleep(60)", "_bekci", "boşluklu ad ğ", 'a"b\\')
    p.stdout.readline()
    assert sistem.komut_satiri(p.pid)[-3:] == ["_bekci", "boşluklu ad ğ", 'a"b\\'] or \
        sistem.komut_satiri(p.pid)[-4:-1] == ["_bekci", "boşluklu ad ğ", 'a"b\\']
    assert p.pid in sistem.surecler() and os.getpid() in sistem.surecler()
    sistem.durdur(p.pid)
    p.wait(timeout=10)
    assert sistem.komut_satiri(p.pid) == [] and sistem.komut_satiri(None) == [] and sistem.komut_satiri(0) == []


def test_dolu_port_bos_gorunmez():
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
        assert not akis.port_bos_mu(port)
    assert akis.port_bos_mu(port)


def test_dosya_okunurken_degistirilir(tmp_path):
    """Pencere durumu sürekli okurken kurulum süreci aynı dosyayı yazar."""
    dosya = tmp_path / "ilerleme.json"
    ayar.gizli_yaz(dosya, "0" * 5000)
    p = python("from bulut_model import sistem; import time\nson = time.time() + 2\nprint(1, flush=True)\n"
               "while time.time() < son: assert len(sistem.metin_oku(sys.argv[1])) == 5000", str(dosya))
    p.stdout.readline()
    while p.poll() is None:
        ayar.gizli_yaz(dosya, "ş" * 5000)
    assert p.returncode == 0


def test_ssh_yolu_bosluk_ve_turkce(tmp_path, monkeypatch):
    """Gerçek ssh, içinde boşluk ve Türkçe harf olan kullanıcı klasörünü doğru okur."""
    kok = tmp_path / "Ömer Şahin"
    for ad in ("XDG_STATE_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(ad, str(kok))
    assert uzak.anahtar_uret().startswith("ssh-ed25519 ")
    k = uzak.ssh_komutu("x", ("127.0.0.1", 22), "-G")
    cikti = subprocess.run(k, capture_output=True, timeout=20).stdout.decode("utf-8", "replace").replace("\\", "/")
    satir = next(s for s in cikti.lower().splitlines() if s.startswith("userknownhostsfile"))
    assert satir.strip().strip('"').endswith("/bulut-model/known_hosts.x") and satir.count("known_hosts") == 1


def test_kontrol_kiralamaz_ve_oturuma_dokunmaz(o):
    env = {"BULUT_MODEL_HIZ": "1", "VAST_API_KEY": ""}
    if not WINDOWS:  # gerçek ssh, sahte bildirim
        (o.tmp / "bin").mkdir()
        (o.tmp / "bin/notify-send").symlink_to(BIN / "notify-send")
        env["PATH"] = f"{o.tmp / 'bin'}:/usr/bin:/bin"
    kod, cikti = o.calistir("kontrol", **env)
    assert kod == 0 and "Her şey hazır." in cikti and cikti.count("[TAMAM]") + cikti.count("[UYARI] Bildirim") == 10, cikti
    assert not (o.durum_dizini / "oturum.json").exists() and not o.ayar_dizini.exists()
    assert {y for y, *_ in o.vast.istekler} == {"GET"}
    kod, cikti = o.calistir("kontrol", **env, BULUT_MODEL_KAYIT="http://127.0.0.1:9")
    assert kod == 1 and "[SORUN] Ollama kütüphanesi" in cikti and "1 sorun var" in cikti


@pytest.mark.skipif(not WINDOWS, reason="yalnızca Windows")
def test_windows_bildirimi():
    print("bildirim gösterildi:", sistem.bildirim("Bulut Model denemesi", "Türkçe: ğüşıöç <b>"))


@pytest.mark.skipif(not WINDOWS, reason="yalnızca Windows")
def test_windows_iptal_dosyasi(tmp_path):
    p = python("import signal, time, os\nfrom bulut_model import sistem\n"
               "def y(*_): print('iptal', flush=True); os._exit(5)\nsignal.signal(signal.SIGINT, y)\n"
               "sistem.iptal_dinle(sys.argv[1]); print('hazir', flush=True); time.sleep(30)", str(tmp_path / "iptal"))
    p.stdout.readline()
    basla = time.time()
    sistem.iptal_iste(p.pid, tmp_path / "iptal")
    assert p.wait(timeout=10) == 5 and time.time() - basla < 5
    assert bekle(lambda: not (tmp_path / "iptal").exists())
