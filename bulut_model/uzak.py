"""Kiralık makinenin içi: açılış betiği ve SSH."""
import re
import subprocess
from datetime import datetime
from pathlib import Path

from . import ayar, sistem
from .ayar import Hata, c, sn

UZAK_DIZIN = "/root/.bm"
KULLANICI = "root"


def acilis_betigi(acik_anahtar, sure_sn, kurulum_sn, bosta_sn, baglam, dizin=UZAK_DIZIN, ara=20):
    if not re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/=]+( [A-Za-z0-9@._-]+)?", acik_anahtar):
        raise Hata(c("SSH açık anahtarı beklenen biçimde değil.", "Unexpected SSH public key format."))
    nobetci = Path(__file__).with_name("nobetci.sh").read_text(encoding="utf-8")
    for ad, deger in {"D": dizin, "API": ayar.api_adresi(), "SURE": int(sure_sn), "KURULUM": int(kurulum_sn),
                      "BOSTA": int(bosta_sn), "ARA": ara}.items():
        nobetci = nobetci.replace(f"@{ad}@", str(deger))
    betik = f"""#!/bin/bash
D={dizin}
mkdir -p "$D" ~/.ssh
K='{acik_anahtar}'
grep -qF "$K" ~/.ssh/authorized_keys 2>/dev/null || echo "$K" >>~/.ssh/authorized_keys
chmod 700 ~/.ssh; chmod 600 ~/.ssh/authorized_keys
touch ~/.no_auto_tmux
cat >"$D/nobetci.sh" <<'BMSON'
{nobetci}BMSON
(while :; do bash "$D/nobetci.sh"; sleep 5; done) >>"$D/nobetci.log" 2>&1 &
export OLLAMA_HOST=127.0.0.1:11434 OLLAMA_CONTEXT_LENGTH={int(baglam)} OLLAMA_KEEP_ALIVE=24h
nohup ollama serve >>"$D/ollama.log" 2>&1 &
"""
    if len(betik) > 4048:
        raise Hata(c("Açılış betiği Vast.ai sınırını (4048 karakter) aşıyor.", "The start script is over the Vast.ai limit."))
    return betik


def ssh_adresleri(makine):
    """Önce doğrudan bağlantı, sonra Vast.ai vekili."""
    adaylar = []
    try:
        adaylar.append((makine["public_ipaddr"].strip(), int(makine["ports"]["22/tcp"][0]["HostPort"])))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        pass
    try:
        adaylar.append((makine["ssh_host"].strip(), int(makine["ssh_port"])))
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    # Adres API'den geliyor: tire ile başlayıp ssh seçeneğine dönüşemesin.
    return [(h, p) for h, p in adaylar if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]*", h) and 0 < p < 65536]


def ssh_komutu(etiket, adres, *ek):
    host, port = adres
    bilinen = (ayar.durum_dizini() / f"known_hosts.{etiket}").as_posix()
    return ["ssh", "-F", "none", "-i", str(ayar.ssh_anahtari()),
            "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", f'UserKnownHostsFile="{bilinen}"',
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3", "-o", "LogLevel=ERROR",
            "-p", str(port), *ek, f"{KULLANICI}@{host}"]


def calistir(etiket, adres, komut):
    """Uzakta komut çalıştırır; başarısızsa None."""
    try:
        s = subprocess.run([*ssh_komutu(etiket, adres), komut], stdin=subprocess.DEVNULL,
                           capture_output=True, encoding="utf-8", errors="replace",
                           timeout=max(5, sn(40)), **sistem.GIZLI)
    except subprocess.TimeoutExpired:
        return None
    return s.stdout if s.returncode == 0 else None


def tunel_komutu(etiket, adres, yerel_port):
    return ssh_komutu(etiket, adres, "-N", "-o", "ExitOnForwardFailure=yes",
                      "-L", f"127.0.0.1:{int(yerel_port)}:127.0.0.1:11434")


def anahtar_uret():
    if not sistem.ssh_var():
        raise Hata(c(sistem.SSH_YOK, "The OpenSSH client (ssh, ssh-keygen) is not installed."))
    dosya = ayar.ssh_anahtari()
    if not dosya.exists():
        dosya.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "bulut-model", "-f", str(dosya)],
                       check=True, stdin=subprocess.DEVNULL, **sistem.GIZLI)
    return Path(f"{dosya}.pub").read_text(encoding="utf-8").strip()


def bosta_sn(etiket, adres):
    """Modelin kaç saniyedir kullanılmadığı (o anda çalışıyorsa 0); okunamazsa None."""
    cikti = calistir(etiket, adres, "date '+%Y/%m/%d - %H:%M:%S'; nvidia-smi --query-gpu=utilization.gpu "
                     "--format=csv,noheader,nounits | sort -n | tail -1; grep -E "
                     f"'POST +\"/(api/(chat|generate|embed|embeddings)|v1/)' {UZAK_DIZIN}/ollama.log | tail -1")
    try:
        simdi, yuzde, son = cikti.splitlines()[:3]
        if float(yuzde) >= 10:
            return 0
        kalip = "%Y/%m/%d - %H:%M:%S"
        son = datetime.strptime(re.search(r"\d{4}/\d\d/\d\d - \d\d:\d\d:\d\d", son)[0], kalip)
        return max(0, (datetime.strptime(simdi, kalip) - son).total_seconds())
    except (AttributeError, TypeError, ValueError):
        return None


def gpu(etiket, adres):
    """Kiralık makinenin canlı GPU bilgisi; okunamazsa None."""
    cikti = calistir(etiket, adres, "nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total,"
                                    "temperature.gpu,power.draw --format=csv,noheader,nounits")
    try:
        yuzde, dolu, toplam, isi, guc = (float(x) for x in cikti.splitlines()[0].split(","))
    except (AttributeError, IndexError, ValueError):
        return None
    return {"yuzde": yuzde, "vram_mib": dolu, "vram_toplam_mib": toplam, "isi": isi, "guc_w": guc}
