"""Model boyutu, gereken donanım ve makine seçimi."""
import json
import math
import re
import urllib.error
import urllib.request

from . import ayar, sistem
from .ayar import Hata, c

GB = 10 ** 9
MIB = 2 ** 20
EN_ESKI_NESIL = 800  # RTX 30 serisi ve sonrası; eskiler ucuz ama yavaş ve desteği bitiyor
EN_ESKI_SURUCU = 550_000_000  # Ollama daha eski NVIDIA sürücüsünde kartı atlayıp işlemciye düşüyor
EN_AZ_BAGLAM = 8192
KART_PAYI = 0.97  # "24 GB" kartlar 24576 MB'tan biraz az bildirebiliyor


def model_ayir(model):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9._-]+)?(:[A-Za-z0-9._-]+)?", model):
        raise Hata(c(f"Geçersiz model adı: {model!r} (örnek: qwen3:32b veya kullanici/model:etiket)",
                     f"Invalid model name: {model!r} (example: qwen3:32b or user/model:tag)"))
    ad, _, etiket = model.partition(":")
    return (ad if "/" in ad else f"library/{ad}"), etiket or "latest"


def model_boyutu(model):
    """Ollama kaydından bayt cinsinden indirme boyutu."""
    ad, etiket = model_ayir(model)
    istek = urllib.request.Request(
        f"{ayar.kayit_adresi()}/v2/{ad}/manifests/{etiket}",
        headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json"})
    try:
        with urllib.request.urlopen(istek, timeout=30, context=sistem.https()) as y:
            katmanlar = json.load(y)["layers"]
        toplam = sum(int(k["size"]) for k in katmanlar)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise Hata(c(f"'{model}' Ollama kütüphanesinde bulunamadı. "
                         "Yalnızca bu bilgisayarda olan modeller buluta indirilemez.",
                         f"'{model}' is not in the Ollama library. "
                         "Models that exist only on this computer cannot run in the cloud.")) from e
        raise Hata(c(f"Model bilgisi alınamadı (HTTP {e.code}).", f"Could not read model info (HTTP {e.code}).")) from e
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Hata(c(f"Model bilgisi alınamadı: {e}", f"Could not read model info: {e}")) from e
    if toplam < 20 * 10 ** 6:
        raise Hata(c(f"'{model}' indirilebilir bir model değil (Ollama'nın kendi bulut modeli olabilir).",
                     f"'{model}' is not a downloadable model (it may be one of Ollama's own cloud models)."))
    return toplam


def gereken(boyut, baglam):
    """(VRAM MiB, disk GB). Bağlam payı yaklaşık: 8K için 4 GiB, 32K için 10 GiB. Otomatikte en az 8K sığmalı."""
    baglam = baglam or EN_AZ_BAGLAM
    vram = boyut / MIB + 2048 + 2048 * baglam / 8192
    return math.ceil(vram), max(40, math.ceil(boyut / GB * 1.5 + 20))


def sorgu(a, vram, disk):
    s = {
        "verified": {"eq": True}, "external": {"eq": False},
        "rentable": {"eq": True}, "rented": {"eq": False},
        "num_gpus": {"eq": 1}, "gpu_arch": {"eq": "nvidia"}, "cpu_arch": {"eq": "amd64"},
        "gpu_ram": {"gte": math.floor(vram * KART_PAYI)},
        "disk_space": {"gte": disk}, "direct_port_count": {"gte": 1},
        "reliability": {"gte": a["min_guvenilirlik"]},
        "inet_down": {"gte": a["min_indirme_mbps"]},
        "dph_total": {"lte": a["max_saatlik_usd"]},
        "gpu_mem_bw": {"gte": a["min_bellek_hizi"]}, "compute_cap": {"gte": EN_ESKI_NESIL},
        "driver_vers": {"gte": EN_ESKI_SURUCU},
        "duration": {"gte": a["saat"] * 3600 + 3600},
        "order": [["dph_total", "asc"]], "type": "on-demand",
        "allocated_storage": disk, "limit": 64,
    }
    if a["haric_ulkeler"]:
        s["geolocation"] = {"notin": [u.upper() for u in a["haric_ulkeler"]]}
    return s


def indirme_usd(teklif, boyut):
    return boyut / GB * float(teklif.get("inet_down_cost") or 0)


def indirme_saat(teklif, boyut):
    return boyut * 8 / (float(teklif["inet_down"]) * 10 ** 6) / 3600


def azami_saat(teklif, boyut, saat, butce):
    """Bütçe yetmiyorsa süre kısalır; toplam bütçeyi aşamaz."""
    return min(saat, (butce - indirme_usd(teklif, boyut)) / float(teklif["dph_total"]))


def sirala(teklifler, a, vram, disk, boyut, butce):
    """Filtreyi burada da uygular (sunucuya güvenmez), toplam maliyete göre sıralar."""
    uygun = []
    haric = {u.upper() for u in a["haric_ulkeler"]}
    for t in teklifler:
        try:
            tamam = (isinstance(t["id"], int)
                     and 0 < float(t["dph_total"]) <= a["max_saatlik_usd"]
                     and t["num_gpus"] == 1
                     and float(t["gpu_ram"]) >= math.floor(vram * KART_PAYI)
                     and float(t["disk_space"]) >= disk
                     and float(t.get("reliability") or t.get("reliability2") or 0) >= a["min_guvenilirlik"]
                     and float(t["inet_down"]) >= max(1, a["min_indirme_mbps"])
                     and float(t["gpu_mem_bw"]) >= a["min_bellek_hizi"]
                     and float(t["compute_cap"]) >= EN_ESKI_NESIL
                     and int(t["driver_vers"]) >= EN_ESKI_SURUCU
                     and t.get("rentable") is not False
                     and str(t.get("geolocation") or "").strip()[-2:].upper() not in haric)
            # Kurulumdan sonra kullanmaya yarım saat bile kalmıyorsa anlamı yok.
            tamam = tamam and azami_saat(t, boyut, a["saat"], butce) >= min(a["saat"], 0.5 + indirme_saat(t, boyut))
        except (KeyError, TypeError, ValueError):
            continue
        if tamam:
            uygun.append(t)

    def maliyet(t):
        return float(t["dph_total"]) * (a["saat"] + indirme_saat(t, boyut)) + indirme_usd(t, boyut)
    return sorted(uygun, key=maliyet)
