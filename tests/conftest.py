"""Sahte Vast.ai. Kiralanan 'makine', gerçek açılış betiğini bu bilgisayarda geçici klasörde çalıştırır."""
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parent.parent
BIN = Path(__file__).parent / "sahte_bin"
sys.path.insert(0, str(KOK))
WINDOWS = os.name == "nt"
# Paketlenmiş programı sınamak için: BULUT_MODEL_EXE=dist/BulutModel.exe
PROGRAM = [os.environ["BULUT_MODEL_EXE"]] if os.environ.get("BULUT_MODEL_EXE") else [sys.executable, str(KOK / "bulut-model")]


from bulut_model import sistem  # noqa: E402


def teklif(kimlik, dph=0.20, **k):
    return {"id": kimlik, "gpu_name": "RTX 3090", "gpu_ram": 24576, "num_gpus": 1, "dph_total": dph,
            "disk_space": 500.0, "reliability": 0.995, "inet_down": 900.0, "inet_down_cost": 0.002,
            "rentable": True, "gpu_mem_bw": 850.0, "compute_cap": 860, "driver_vers": 580_095_005, "geolocation": "Sweden, SE", **k}


class SahteVast:
    def __init__(self, dizin):
        self.dizin = dizin
        self.sshd = None
        self.teklifler = [teklif(1), teklif(2, 0.21), teklif(3, 0.215)]
        self.kredi = 10.0
        self.boyut = 20_201_252_068
        self.makineler = {}
        self.istekler = []
        self.sonraki = 1000
        # Davranışlar
        self.olustur = {}        # teklif id -> (kod, mesaj)
        self.yanit_kaybet = False  # makine açılır ama yanıt 502 olur
        self.gizle = False       # kiralanan makine listede görünmesin
        self.yavas_yanit = 0     # kiralama yanıtı bu kadar saniye geciksin
        self.gec_gorunur = 0     # listede kaç sorgu boyunca görünmesin
        self.durumlar = [None, "loading", "running"]
        self.gercek_fiyat = None
        self.silme_bozuk = 0     # kaç DELETE başarısız olsun
        self.konteyner_yetkisi = True
        self.hiz_siniri = 0      # kaç istek 429 alsın
        self.betik_degis = lambda b: b
        self.kilit = threading.RLock()
        dis = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def isle(self):
                n = int(self.headers.get("Content-Length") or 0)
                govde = json.loads(self.rfile.read(n)) if n else None
                kod, veri = dis.yanitla(self.command, self.path, govde, self.headers)
                if "/asks/" in self.path:
                    time.sleep(dis.yavas_yanit)
                b = json.dumps(veri).encode()
                self.send_response(kod)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                try:
                    self.end_headers()
                    self.wfile.write(b)
                except OSError:
                    pass  # istemci iptal etmiş
            do_GET = do_POST = do_PUT = do_DELETE = isle
        self.sunucu = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.adres = f"http://127.0.0.1:{self.sunucu.server_port}"
        threading.Thread(target=self.sunucu.serve_forever, daemon=True).start()

    def say(self, yontem, parca):
        return sum(1 for y, p, _, _ in self.istekler if y == yontem and parca in p)

    def yanitla(self, y, yol, g, baslik):
        with self.kilit:
            if yol.startswith("/v2/"):
                if "/yok/" in yol:
                    return 404, {}
                return 200, {"layers": [{"size": self.boyut}]}
            kim = baslik.get("Authorization", "").removeprefix("Bearer ")
            self.istekler.append((y, yol, g, kim))
            m = re.fullmatch(r"/api/v0/instances/(\d+)/", yol)
            if kim.startswith("konteyner-"):
                if not self.konteyner_yetkisi or not m or kim != f"konteyner-{m[1]}":
                    return 403, {"success": False, "msg": "yetki yok"}
            elif kim != "test-anahtari":
                return 401, {"success": False, "msg": "Invalid user key"}
            elif self.hiz_siniri:
                self.hiz_siniri -= 1
                return 429, {"detail": "API requests too frequent"}
            if yol == "/api/v0/users/current/":
                return 200, {"id": 1, "credit": self.kredi}
            if yol == "/api/v0/bundles/":
                return 200, {"offers": self.teklifler}
            if yol.startswith("/api/v1/instances/"):
                if self.gec_gorunur:
                    self.gec_gorunur -= 1
                    return 200, {"success": True, "instances": [], "next_token": None}
                hepsi = [x["veri"] for x in self.makineler.values()]
                n = int(yol.partition("after_token=")[2] or 0)  # her sayfada bir makine
                return 200, {"success": True, "instances": hepsi[n:n + 1],
                             "next_token": str(n + 1) if n + 1 < len(hepsi) else None}
            if re.fullmatch(r"/api/v0/instances/\d+/ssh/", yol):
                if self.sshd:
                    self.sshd.anahtar = g["ssh_key"]
                return 200, {"success": True}
            if (a := re.fullmatch(r"/api/v0/asks/(\d+)/", yol)) and y == "PUT":
                return self.kirala(int(a[1]), g)
            if m:
                return self.makine_istegi(y, int(m[1]), g)
            return 404, {"success": False, "msg": "bilinmeyen uç"}

    def kirala(self, tid, g):
        if tid in self.olustur:
            kod, mesaj = self.olustur[tid]
            return kod, {"success": False, "msg": mesaj}
        self.sonraki += 1
        k = self.sonraki
        t = next(t for t in self.teklifler if t["id"] == tid)
        self.makineler[k] = {"veri": {
            "id": k, "label": g["label"], "actual_status": None, "gpu_name": t["gpu_name"],
            "dph_total": self.gercek_fiyat or t["dph_total"], "public_ipaddr": "203.0.113.5\n",
            "ports": {"22/tcp": [{"HostIp": "0.0.0.0", "HostPort": "40022"}]},
            "ssh_host": "ssh5.vast.ai", "ssh_port": 12345}, "sorgu": 0, "istek": g, "surec": None}
        if WINDOWS:  # orada gerçek ssh.exe, gerçek bir SSH sunucusuna bağlanır
            from sahte_sshd import SahteSshd
            self.sshd = SahteSshd(self.dizin)
            self.makineler[k]["veri"] |= {"public_ipaddr": "127.0.0.1", "ports": {"22/tcp": [{"HostPort": str(self.sshd.port)}]}}
        if self.gizle:
            self.gec_gorunur = 10 ** 6
        if self.yanit_kaybet:
            return 502, {"msg": "bad gateway"}
        return 200, {"success": True, "new_contract": k}

    def makine_istegi(self, y, k, g):
        m = self.makineler.get(k)
        if y == "GET":
            if m:
                m["veri"]["actual_status"] = self.durumlar[min(m["sorgu"], len(self.durumlar) - 1)]
                m["sorgu"] += 1
                if m["veri"]["actual_status"] == "running" and not m["surec"]:
                    self.ac(k)
            return 200, {"instances": m and m["veri"]}
        if not m:
            return 404, {"success": False, "msg": "Instance not found"}
        if y == "DELETE":
            if self.silme_bozuk:
                self.silme_bozuk -= 1
                return 500, {"success": False, "msg": "sunucu hatası"}
            self.kapat(k)
        return 200, {"success": True}

    def ac(self, k):
        """Konteyneri açar: gerçek açılış betiği, sahte ollama/nvidia-smi ile."""
        if WINDOWS:
            (self.dizin / "acik").touch()
            with open(self.dizin / "ollama.log", "w") as f:
                self.makineler[k]["surec"] = subprocess.Popen(
                    [sys.executable, str(BIN / "ollama"), "serve"], stdin=subprocess.DEVNULL, stdout=f, stderr=f,
                    env=os.environ | {"SAHTE_MAKINE": str(self.dizin), "OLLAMA_CONTEXT_LENGTH": "8192"})
            return
        betik = self.makineler[k]["istek"]["onstart"].replace("D=/root/.bm", f"D={self.dizin}/bm")
        betik = self.betik_degis(betik.replace("sleep 20", "sleep 0.1"))
        (self.dizin / "acik").touch()
        self.makineler[k]["surec"] = subprocess.Popen(
            ["bash", "-c", betik], start_new_session=True, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={"PATH": f"{BIN}:/usr/bin:/bin", "HOME": str(self.dizin), "SAHTE_MAKINE": str(self.dizin),
                 "SAHTE_VRAM": os.environ.get("SAHTE_VRAM", "100"),
                 "CONTAINER_ID": str(k), "CONTAINER_API_KEY": f"konteyner-{k}"})

    def kapat(self, k):
        m = self.makineler.pop(k)
        (self.dizin / "acik").unlink(missing_ok=True)
        if m["surec"]:
            try:
                m["surec"].kill() if WINDOWS else os.killpg(m["surec"].pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            m["surec"].wait()


def bekle(kosul, sure=15):
    son = time.time() + sure
    while time.time() < son:
        if kosul():
            return True
        time.sleep(0.05)
    return False


class Ortam:
    def __init__(self, tmp):
        self.makine_dizini = tmp / "makine"
        self.makine_dizini.mkdir()
        self.tmp = tmp
        self.vast = SahteVast(self.makine_dizini)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.env = {
            "PATH": f"{BIN}:/usr/bin:/bin", "HOME": str(tmp), "XDG_CONFIG_HOME": str(tmp / "c"),
            "XDG_STATE_HOME": str(tmp / "s"), "BULUT_MODEL_API": self.vast.adres,
            "BULUT_MODEL_KAYIT": self.vast.adres, "BULUT_MODEL_HIZ": "0.02", "VAST_API_KEY": "test-anahtari",
            "SAHTE_MAKINE": str(self.makine_dizini), "SAHTE_SSH_GUNLUK": str(tmp / "ssh.log"),
            "PYTHONUNBUFFERED": "1"}
        self.ayar_dizini, self.durum_dizini = tmp / "c/bulut-model", tmp / "s/bulut-model"
        if WINDOWS:  # varsayılan klasörler; boşluklu ve Türkçe harfli kullanıcı adıyla
            for ad in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "PATH"):
                del self.env[ad]
            self.env = {k: v for k, v in os.environ.items() if k != "BULUT_MODEL_EXE"} | self.env
            self.env["LOCALAPPDATA"] = str(tmp / "Ömer Şahin")
            self.ayar_dizini = tmp / "Ömer Şahin/bulut-model"
            self.durum_dizini = self.ayar_dizini / "durum"

    def surec(self, *arg, program=PROGRAM, **env):
        return subprocess.Popen([*program, *arg], env=self.env | env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")

    def calistir(self, *arg, **env):
        p = self.surec(*arg, **env)
        cikti, _ = p.communicate(timeout=60)
        return p.returncode, cikti

    def baslat(self, *arg, **env):
        return self.calistir("baslat", "qwen3:32b", "--evet", "--port", str(self.port), *arg, **env)

    @property
    def oturum(self):
        return json.loads(sistem.metin_oku(self.durum_dizini / "oturum.json"))

    def oturum_yaz(self, **alan):
        (self.durum_dizini / "oturum.json").write_text(json.dumps(self.oturum | alan))

    def tuneller(self):
        iz = "known_hosts." + self.oturum["etiket"]
        satirlar = ((p, sistem.komut_satiri(p)) for p in sistem.surecler())
        return [p for p, s in satirlar if "-N" in s and any(iz in x for x in s)]

    def bekci_var(self):
        return "_bekci" in sistem.komut_satiri(self.oturum["bekci_pid"])


@pytest.fixture
def o(tmp_path):
    ort = Ortam(tmp_path)
    yield ort
    try:
        os.kill(ort.oturum["bekci_pid"], signal.SIGTERM)
    except (OSError, KeyError):
        pass
    if WINDOWS:  # bekçi orada tünelini kapatamadan ölür
        try:
            for p in ort.tuneller():
                sistem.durdur(p)
        except OSError:
            pass
    for k in list(ort.vast.makineler):
        ort.vast.kapat(k)
    ort.vast.sunucu.shutdown()
