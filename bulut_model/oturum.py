"""Açık oturumun kaydı. Makine kiralanmadan ÖNCE yazılır ki hiçbir makine kaybolmasın."""
import contextlib
import json
import os
import time

from . import ayar, sistem
from .ayar import Hata, c

KAPALI = "kapandi"


class Mesgul(Hata):
    """Başka bir komut çalışıyor."""


def _dosya():
    return ayar.durum_dizini() / "oturum.json"


@contextlib.contextmanager
def _kilit(ad, bekle):
    with open(ayar.durum_dizini() / ad, "a") as f:
        try:
            sistem.kilitle(f, bekle)
        except BlockingIOError:
            raise Mesgul(c("Başka bir bulut-model komutu çalışıyor. Bitmesini bekle.",
                           "Another cloud operation is still running.")) from None
        yield


def komut_kilidi():
    return _kilit("komut.kilit", False)


def oku():
    """Son oturum ya da None. Bozuk dosya 'oturum yok' sayılmaz."""
    try:
        return json.loads(sistem.metin_oku(_dosya()))
    except FileNotFoundError:
        return None
    except ValueError as e:
        raise Hata(c(f"{_dosya()} bozuk ({e}). Açık makine olabilir: https://cloud.vast.ai/instances/",
                     f"{_dosya()} is damaged ({e}). A machine may be running: https://cloud.vast.ai/instances/")) from e


def acik():
    d = oku()
    return d if d and d["asama"] != KAPALI else None


def yeni(**alanlar):
    with _kilit("oturum.kilit", True):
        ayar.gizli_yaz(_dosya(), json.dumps(alanlar, indent=1, ensure_ascii=False))


def guncelle(etiket, **alanlar):
    """Yalnızca aynı oturumsa günceller; eski bir süreç yenisini ezemez."""
    with _kilit("oturum.kilit", True):
        d = oku()
        if not d or d["etiket"] != etiket:
            return None
        d |= alanlar
        ayar.gizli_yaz(_dosya(), json.dumps(d, indent=1, ensure_ascii=False))
        return d


def surec_mi(pid, *parcalar):
    """pid hâlâ bizim beklediğimiz komut mu? (numara başka bir sürece geçmiş olabilir)"""
    satir = sistem.komut_satiri(pid)
    return all(p in satir for p in parcalar)


# İlerleme: arayüz bunu 'durum --json' ile okur. Yalnızca komut kilidini tutan süreç yazar.
def ilerleme_yaz(**alanlar):
    ayar.gizli_yaz(ayar.durum_dizini() / "ilerleme.json",
                   json.dumps(alanlar | {"pid": os.getpid(), "zaman": time.time()}, ensure_ascii=False))


def ilerleme():
    try:
        i = json.loads(sistem.metin_oku(ayar.durum_dizini() / "ilerleme.json"))
    except (FileNotFoundError, ValueError):
        return None
    if not isinstance(i, dict) or not {"durum", "pid", "islem"} <= i.keys():
        return None  # eksik kayıt durumu görmeyi engellemesin
    if i["durum"] == "calisiyor" and not surec_mi(i["pid"], i["islem"]):
        i["durum"] = "yarim"  # süreç öldürülmüş ya da bilgisayar kapanmış
    return i
