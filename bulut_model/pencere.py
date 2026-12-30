"""Pencere uygulaması: yalnızca bu bilgisayardan açılan yerel bir sayfa sunar.

Sayfa para harcatabildiği için her istek, açılışta bir kez verilen gizli jetonu taşımak zorundadır; başka bir
sitenin ya da programın isteği reddedilir. Kiralama ve silme ayrı süreçte yürür, pencere kapansa da yarım kalmaz."""
import http.client
import json
import os
import secrets
import socketserver
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import akis, ayar, bekci, cli, oturum, sistem
from .ayar import Hata
from .vast import Vast

WEB = Path(__file__).with_name("web")
DOSYALAR = {"/": ("sayfa.html", "text/html"), "/sayfa.css": ("sayfa.css", "text/css"),
            "/sayfa.js": ("sayfa.js", "text/javascript"), "/simge.svg": ("simge.svg", "image/svg+xml")}
BAGLANTILAR = {"kayit": "https://cloud.vast.ai/", "kredi": "https://cloud.vast.ai/billing/",
               "anahtar": "https://cloud.vast.ai/manage-keys/", "makineler": akis.PANEL,
               "modeller": "https://ollama.com/library"}
GUVENLIK = {"Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
                                       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}
AYARLAR = {"max_saatlik_usd", "max_oturum_usd", "saat", "bosta_dakika", "oto_uzat", "baglam", "yerel_port", "haric_ulkeler"}
KAPANMA = 10  # pencere bu kadar saniye yoksa program kapanır (sayfa yenilemeye yeter)


class _Sunucu(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):  # HTTPServer burada bilgisayarın adını sorar; Windows'ta saniyeler sürebiliyor
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


class Uygulama:
    def __init__(self):
        self.kod = secrets.token_urlsafe(24)  # adreste gider, tek kullanımlık
        self.jeton = secrets.token_urlsafe(32)
        self.kilit = threading.Lock()
        self.pencere, self.gorulme, self.suren = 0, None, 0
        dis = self

        class Istek(_Istek):
            uyg = dis
        self.sunucu = _Sunucu(("127.0.0.1", 0), Istek)
        self.port = self.sunucu.server_port
        self.adres = f"http://127.0.0.1:{self.port}"

    # ── sayfanın çağırdığı işler ──
    def giris(self, g):
        with self.kilit:
            if not self.kod or not secrets.compare_digest(str(g.get("kod")).encode(), self.kod.encode()):
                raise Hata("Bu pencerenin bağlantısı geçersiz. Programı yeniden aç.")
            self.kod = None
        return {"jeton": self.jeton}

    def durum(self, g):
        tam = bool(g.get("tam"))
        return cli.durum_verisi(yerel=not tam, gpu=tam) | {"simdi": time.time(), "ssh": sistem.ssh_var()}

    def kur(self, g):
        return {"kredi": cli.anahtar_kaydet(str(g.get("anahtar") or "").strip())}

    def anahtar_sil(self, g):
        if oturum.acik():
            raise Hata("Açık oturum varken anahtar silinemez. Önce oturumu bitir.")
        ayar.anahtar_dosyasi().unlink(missing_ok=True)
        return {}

    def ara(self, g):
        return cli.ara_verisi(_model(g), ayar.yukle())

    def baslat(self, g):
        a, tavan, teklif = ayar.yukle(), g.get("tavan"), g.get("teklif")
        if not isinstance(teklif, int) or isinstance(tavan, bool) or not isinstance(tavan, (int, float)):
            raise Hata("Önce listeden bir makine seç.")
        port = next((p for p in range(a["yerel_port"], min(a["yerel_port"] + 20, 65536)) if akis.port_bos_mu(p)),
                    a["yerel_port"])
        return self._surec("baslat", _model(g), "--evet", "--teklif", str(teklif), "--max-saatlik", f"{tavan:.6f}",
                           "--port", str(port))

    def bitir(self, g):
        return self._surec("bitir", "--evet", *(["--hepsi"] if g.get("hepsi") else []))

    def iptal(self, g):
        cli.kurulumu_iptal()
        return {}

    def baglan(self, g):
        cli.tuneli_kur()
        return {}

    def uzat(self, g):
        saat = g.get("saat")
        if isinstance(saat, bool) or not isinstance(saat, (int, float)) or not 0 < saat <= 24:
            raise Hata("Kaç saat uzatılacağı anlaşılamadı.")
        with oturum.komut_kilidi():
            return {"bitis": akis.uzat(Vast(ayar.api_anahtari()), ayar.yukle(), saat, lambda *_: True)["bitis"]}

    def ayarla(self, g):
        if not g or set(g) - AYARLAR:
            raise Hata("Bilinmeyen ayar.")
        return ayar.kaydet(g)

    def ac(self, g):
        if g.get("ne") not in BAGLANTILAR:
            raise Hata("Bilinmeyen bağlantı.")
        webbrowser.open(BAGLANTILAR[g["ne"]])
        return {}

    def _surec(self, islem, *arg):
        """Uzun işi ayrı süreçte başlatır; ilk ilerleme kaydı görünene kadar bekler."""
        gunluk = ayar.durum_dizini() / "pencere.log"
        basla, boy = time.time(), gunluk.stat().st_size if gunluk.exists() else 0
        p = sistem.arka_planda([islem, *arg], gunluk)
        while time.time() - basla < 60:
            bitti = p.poll() is not None
            i = oturum.ilerleme()
            if i and i["islem"] == islem and i["zaman"] >= basla:
                return {}
            if bitti:
                break
            time.sleep(0.1)
        with open(gunluk, "rb") as f:
            f.seek(boy)
            satirlar = f.read().decode(errors="replace").splitlines()
        raise Hata(next((s[6:] for s in reversed(satirlar) if s.startswith("Hata: ")),
                        "İşlem başlatılamadı. Başka bir işlem sürüyor olabilir, birazdan yeniden dene."))

    # ── pencerenin ömrü ──
    def bekle(self):
        """Pencere kapanınca döner."""
        acilis = time.time()
        while True:
            time.sleep(0.5)
            with self.kilit:
                bos = not self.pencere and not self.suren
                yok = time.time() - (self.gorulme or acilis)
            if bos and yok > (KAPANMA if self.gorulme else 180):
                return

    def calis(self, acma=None):
        threading.Thread(target=self.sunucu.serve_forever, daemon=True).start()
        adres = f"{self.adres}/#{self.kod}"
        if acma:
            Path(acma).write_text(adres, encoding="utf-8")
        else:
            sistem.pencere_ac(adres, ayar.durum_dizini() / "pencere")
        try:
            self.bekle()
        except KeyboardInterrupt:
            pass
        self.sunucu.shutdown()
        d = oturum.acik()
        if d and d["asama"] == "hazir":
            saat = time.strftime("%H:%M", time.localtime(d["bitis"]))
            bekci.bildir("Bulut modeli açık kaldı",
                         f"{d['model']} çalışıyor ve ücret işliyor ({saat} saatine kadar). Bitirmek için Bulut Model'i aç.")


def _model(g):
    m = str(g.get("model") or "").strip()
    if not m:
        raise Hata("Önce bir model yaz ya da listeden seç.")
    if m.startswith("-"):
        raise Hata(f"Geçersiz model adı: {m}")
    return m


class _Istek(BaseHTTPRequestHandler):
    uyg = None
    timeout = 60

    def log_message(self, *a):
        pass

    def _gonder(self, kod, govde, tur="application/json"):
        self.send_response(kod)
        for ad, deger in {**GUVENLIK, "Content-Type": f"{tur}; charset=utf-8", "Content-Length": str(len(govde))}.items():
            self.send_header(ad, deger)
        self.end_headers()
        self.wfile.write(govde)

    def _json(self, kod, veri):
        self._gonder(kod, json.dumps(veri, ensure_ascii=False).encode())

    def _yerel_mi(self):
        """Başka bir sitenin (DNS oyunu dahil) bu adrese yaptığı isteği ayırt eder."""
        return self.headers.get("Host") == f"127.0.0.1:{self.uyg.port}" and \
            self.headers.get("Origin", self.uyg.adres) == self.uyg.adres

    def do_GET(self):
        if not self._yerel_mi() or self.path not in DOSYALAR:
            return self._gonder(404, b"")
        ad, tur = DOSYALAR[self.path]
        self._gonder(200, (WEB / ad).read_bytes(), tur)

    def do_POST(self):
        u, ad = self.uyg, self.path.removeprefix("/api/")
        jeton = self.headers.get("X-Jeton", "")
        if not self._yerel_mi() or (ad != "giris" and not secrets.compare_digest(jeton.encode(), u.jeton.encode())):
            return self._json(403, {"hata": "Bu pencerenin bağlantısı geçersiz. Programı yeniden aç."})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 <= n <= 20_000_000:
                raise ValueError
            g = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(g, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"hata": "İstek anlaşılamadı."})
        if ad == "canli":
            return self._canli()
        islev = {"giris": u.giris, "durum": u.durum, "kur": u.kur, "anahtar_sil": u.anahtar_sil, "ara": u.ara,
                 "baslat": u.baslat, "bitir": u.bitir, "iptal": u.iptal, "baglan": u.baglan, "uzat": u.uzat,
                 "ayar": u.ayarla, "ac": u.ac, "sohbet": self._sohbet}.get(ad)
        if not islev:
            return self._json(404, {"hata": "Bilinmeyen istek."})
        with u.kilit:
            u.suren += 1
        try:
            sonuc = islev(g)
            if sonuc is not None:
                self._json(200, sonuc)
        except (ConnectionError, TimeoutError):
            pass  # sayfa beklemekten vazgeçti
        except Hata as e:
            self._json(400, {"hata": str(e)})
        except Exception as e:
            with open(ayar.durum_dizini() / "pencere.log", "a", encoding="utf-8") as f:
                traceback.print_exc(file=f)
            self._json(500, {"hata": f"Beklenmeyen hata: {e}"})
        finally:
            with u.kilit:
                u.suren -= 1

    def _akis_basligi(self, tur):
        self.send_response(200)
        for ad, deger in {**GUVENLIK, "Content-Type": tur}.items():
            self.send_header(ad, deger)
        self.end_headers()
        self.close_connection = True

    def _canli(self):
        """Pencere açık olduğu sürece açık kalan bağlantı."""
        u = self.uyg
        with u.kilit:
            u.pencere += 1
            u.gorulme = time.time()
        try:
            self._akis_basligi("text/plain")
            while True:
                self.wfile.write(b".")
                self.wfile.flush()
                time.sleep(1)
        except OSError:
            pass
        finally:
            with u.kilit:
                u.pencere -= 1
                u.gorulme = time.time()

    def _sohbet(self, g):
        """Mesajları açık oturumdaki modele iletir, yanıtı geldiği gibi aktarır."""
        d = oturum.acik()
        if not d or d["asama"] != "hazir":
            raise Hata("Hazır bir model yok.")
        istek = urllib.request.Request(f"http://127.0.0.1:{d['yerel_port']}/api/chat", headers={"Content-Type": "application/json"},
                                       data=json.dumps({"model": d["model"], "messages": g.get("mesajlar") or [], "stream": True}).encode())
        try:
            y = akis._yerel.open(istek, timeout=600)
        except urllib.error.HTTPError as e:
            try:
                neden = json.loads(e.read())["error"]
            except (ValueError, KeyError, TypeError, OSError):
                neden = f"HTTP {e.code}"
            raise Hata(f"Model yanıt vermedi: {neden}") from e
        except (OSError, http.client.HTTPException) as e:
            raise Hata("Modele ulaşılamadı. Bağlantı birkaç saniye içinde geri gelebilir, yeniden dene.") from e
        with y:
            self._akis_basligi("application/x-ndjson")
            try:
                for satir in y:
                    self.wfile.write(satir)
                    self.wfile.flush()
            except ConnectionError:
                pass  # "Durdur" ya da pencere kapandı: bağlantı kapanınca model de durur
            except (OSError, http.client.HTTPException):
                self.wfile.write(b'{"error":"Ba\\u011flant\\u0131 koptu, yan\\u0131t yar\\u0131m kald\\u0131."}\n')


def calis(acma=None):
    os.environ["BULUT_MODEL_PENCERE"] = "1"  # hata metinlerinde komut satırı önerilmesin
    Uygulama().calis(acma)
