"""Ayarlar, dosya yolları ve API anahtarı."""
import json
import os
import urllib.parse
from pathlib import Path

from . import sistem

GERCEK_API = "https://console.vast.ai"
GERCEK_KAYIT = "https://registry.ollama.ai"
ETIKET_ON = "bulut-model-"


def c(tr, en, pencere=None):
    """Mesaj dili. Komut satırı Türkçe; Ollama Manager arayüzü İngilizce olduğu için 'en' ister.
    'pencere': içinde komut geçen mesajın, pencere uygulamasında gösterilecek hâli."""
    if os.environ.get("BULUT_MODEL_DIL") == "en":
        return en
    return pencere if pencere and os.environ.get("BULUT_MODEL_PENCERE") else tr


class Hata(Exception):
    """Kullanıcıya olduğu gibi gösterilecek hata."""


def _adres(degisken, gercek):
    """Test adresi yalnızca bu bilgisayar olabilir; anahtar başka yere gidemez."""
    adres = os.environ.get(degisken)
    if not adres:
        return gercek
    if urllib.parse.urlsplit(adres).hostname != "127.0.0.1":
        raise Hata(f"{degisken} yalnızca 127.0.0.1 adresini gösterebilir.")
    return adres.rstrip("/")


def api_adresi():
    return _adres("BULUT_MODEL_API", GERCEK_API)


def kayit_adresi():
    return _adres("BULUT_MODEL_KAYIT", GERCEK_KAYIT)


def sn(saniye):
    """Bekleme süresi. Testler sahte API ile çalışırken kısaltılır."""
    if os.environ.get("BULUT_MODEL_API"):
        return saniye * float(os.environ.get("BULUT_MODEL_HIZ", "1"))
    return saniye


def _windows_kok():
    return os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local"


def ayar_dizini():
    kok = os.environ.get("XDG_CONFIG_HOME") or (_windows_kok() if sistem.WINDOWS else Path.home() / ".config")
    return Path(kok) / "bulut-model"


def durum_dizini():
    kok = os.environ.get("XDG_STATE_HOME")
    if sistem.WINDOWS and not kok:
        yol = Path(_windows_kok()) / "bulut-model" / "durum"
    else:
        yol = Path(kok or Path.home() / ".local/state") / "bulut-model"
    yol.mkdir(parents=True, exist_ok=True, mode=0o700)
    return yol


# ad: (varsayılan, en az, en çok)
SAYILAR = {
    "max_saatlik_usd": (0.60, 0.01, 20),
    "max_oturum_usd": (3.00, 0.05, 500),
    "saat": (3, 0.25, 72),
    "bosta_dakika": (30, 5, 1440),
    "kurulum_dakika": (60, 10, 240),
    "min_guvenilirlik": (0.99, 0, 1),
    "min_indirme_mbps": (300, 0, 100000),
    "min_bellek_hizi": (600, 0, 100000),  # GB/s; yanıt hızını asıl bu belirler (RTX 3090 ~900, Tesla P40 ~350)
    "baglam": (0, 0, 1048576),  # 0 = GPU'ya sığan en büyük
    "yerel_port": (11435, 1024, 65535),
    "oto_uzat": (1, 0, 1),  # süre dolarken model kullanılıyorsa max_oturum_usd'ye kadar uzat
}
TAM_SAYILAR = {"baglam", "yerel_port", "oto_uzat"}
DIGER = {"imaj": "ollama/ollama:latest", "haric_ulkeler": []}


def dogrula(ad, deger):
    _, az, cok = SAYILAR[ad]
    if isinstance(deger, bool) or not isinstance(deger, (int, float)):
        raise Hata(c(f"Ayar '{ad}' bir sayı olmalı.", f"Setting '{ad}' must be a number."))
    if not az <= deger <= cok or (ad == "baglam" and 0 < deger < 512):
        raise Hata(c(f"Ayar '{ad}' {az} ile {cok} arasında olmalı (verilen: {deger}).", f"Setting '{ad}' must be between {az} and {cok} (got {deger})."))
    return int(deger) if ad in TAM_SAYILAR else deger


def kaydet(degisen):
    """Verilen ayarları doğrulayıp config.json'a ekler."""
    yeni = yukle(**degisen)
    dosya = ayar_dizini() / "config.json"
    okunan = json.loads(sistem.metin_oku(dosya)) if dosya.exists() else {}
    gizli_yaz(dosya, json.dumps(okunan | {ad: yeni[ad] for ad in degisen}, indent=1, ensure_ascii=False))
    return yeni


def yukle(**degisen):
    """Varsayılanlar < config.json < komut satırı."""
    sonuc = {ad: v[0] for ad, v in SAYILAR.items()} | DIGER
    dosya = ayar_dizini() / "config.json"
    if dosya.exists():
        try:
            okunan = json.loads(sistem.metin_oku(dosya))
        except ValueError as e:
            raise Hata(c(f"{dosya} okunamadı: {e}", f"Could not read {dosya}: {e}")) from e
        if not isinstance(okunan, dict):
            raise Hata(c(f"{dosya} bir JSON nesnesi olmalı.", f"{dosya} must be a JSON object."))
        # Yanlış yazılmış bir sınır sessizce yok sayılmasın.
        bilinmeyen = set(okunan) - set(sonuc)
        if bilinmeyen:
            raise Hata(c(f"{dosya} içinde bilinmeyen ayar: {', '.join(sorted(bilinmeyen))}", f"Unknown setting in {dosya}: {', '.join(sorted(bilinmeyen))}"))
        sonuc |= okunan
    sonuc |= {ad: v for ad, v in degisen.items() if v is not None}
    for ad in SAYILAR:
        sonuc[ad] = dogrula(ad, sonuc[ad])
    if not isinstance(sonuc["imaj"], str) or not sonuc["imaj"]:
        raise Hata(c("Ayar 'imaj' boş olamaz.", "Setting 'imaj' cannot be empty."))
    ulkeler = sonuc["haric_ulkeler"]
    if not isinstance(ulkeler, list) or not all(isinstance(u, str) and len(u) == 2 for u in ulkeler):
        raise Hata(c("Ayar 'haric_ulkeler' iki harfli ülke kodları listesi olmalı, örnek: [\"CN\"]", "Excluded countries must be two-letter codes, for example CN"))
    return sonuc


def anahtar_dosyasi():
    return ayar_dizini() / "api_key"


def api_anahtari():
    anahtar = os.environ.get("VAST_API_KEY", "").strip()
    if anahtar:
        return anahtar
    dosya = anahtar_dosyasi()
    if not dosya.exists():
        raise Hata(c("Vast.ai API anahtarı yok. Önce şunu çalıştır: bulut-model kur", "No Vast.ai API key saved yet.",
                     "Vast.ai API anahtarı kayıtlı değil."))
    if not sistem.WINDOWS and dosya.stat().st_mode & 0o077:  # Windows'ta kullanıcı klasörü zaten kişiye özel
        raise Hata(c(f"{dosya} başka kullanıcılara açık. Düzelt: chmod 600 {dosya}", f"{dosya} is readable by other users. Fix: chmod 600 {dosya}"))
    return sistem.metin_oku(dosya).strip()


def gizli_yaz(dosya, metin):
    """Dosyayı en baştan 0600 izniyle, yarım kalmayacak biçimde yaz."""
    dosya.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    gecici = dosya.with_name(f"{dosya.name}.{os.getpid()}.tmp")
    gecici.unlink(missing_ok=True)
    fd = os.open(gecici, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(metin)
        f.flush()
        os.fsync(f.fileno())
    sistem.yerine_koy(gecici, dosya)


def ssh_anahtari():
    return ayar_dizini() / "ssh_anahtari"
