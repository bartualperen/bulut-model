"""Vast.ai REST istemcisi. Yalnızca bu aracın kullandığı uçlar."""
import http.client
import json
import time
import urllib.error
import urllib.request

from . import ayar, sistem
from .ayar import ETIKET_ON, Hata, c, sn


class VastHata(Hata):
    def __init__(self, kod, mesaj):
        super().__init__(c(f"Vast.ai hatası ({kod}): {mesaj}", f"Vast.ai error ({kod}): {mesaj}"))
        self.kod = kod


class BelirsizHata(Hata):
    """İstek gönderildi ama sonucu bilinmiyor: makine kiralanmış olabilir."""


class _Yonlendirme(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # API anahtarı başka bir adrese taşınmasın


class Vast:
    def __init__(self, anahtar):
        self._anahtar = anahtar
        self._kok = ayar.api_adresi()
        self._ac = urllib.request.build_opener(_Yonlendirme(), urllib.request.HTTPSHandler(context=sistem.https()))

    def _tek(self, yontem, yol, govde, sure=30):
        istek = urllib.request.Request(
            self._kok + yol, method=yontem,
            data=None if govde is None else json.dumps(govde).encode(),
            headers={"Authorization": f"Bearer {self._anahtar}",
                     "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with self._ac.open(istek, timeout=sure) as y:
                ham = y.read()
        except urllib.error.HTTPError as e:
            ham = e.read()
            try:
                j = json.loads(ham)
                mesaj = j.get("msg") or j.get("message") or j.get("detail") or j.get("error")
            except (ValueError, AttributeError):
                mesaj = ham.decode(errors="replace")[:200]
            raise VastHata(e.code, mesaj or c("açıklama yok", "no description")) from e
        veri = json.loads(ham)
        if not isinstance(veri, dict):
            raise ValueError("beklenmeyen yanıt")
        if veri.get("success") is False:
            raise VastHata(200, veri.get("msg") or veri.get("error") or "başarısız")
        return veri

    def _istek(self, yontem, yol, govde=None, deneme=5):
        """Tekrarlanması zararsız istekler için."""
        for n in range(deneme):
            try:
                return self._tek(yontem, yol, govde)
            except VastHata as e:
                if (e.kod != 429 and e.kod < 500) or n == deneme - 1:
                    raise
            except (OSError, http.client.HTTPException, ValueError) as e:
                if n == deneme - 1:
                    raise Hata(c(f"Vast.ai'ye ulaşılamadı: {e}", f"Could not reach Vast.ai: {e}")) from e
            time.sleep(sn(2 * 2 ** n))

    def kredi(self):
        """Hesaptaki kredi; yanıtta yoksa None."""
        deger = self._istek("GET", "/api/v0/users/current/").get("credit")
        return float(deger) if isinstance(deger, (int, float)) else None

    def ara(self, sorgu):
        sonuc = self._istek("POST", "/api/v0/bundles/", sorgu).get("offers") or []
        return [sonuc] if isinstance(sonuc, dict) else sonuc

    def olustur(self, teklif_id, govde):
        """Makineyi kiralar. Sonucu belirsiz bir istek asla tekrarlanmaz."""
        for n in range(4):
            try:
                kimlik = self._tek("PUT", f"/api/v0/asks/{int(teklif_id)}/", govde, 60).get("new_contract")
            except VastHata as e:
                if e.kod == 429 and n < 3:  # hız sınırı: istek işlenmedi
                    time.sleep(sn(5 * 2 ** n))
                    continue
                if e.kod >= 500:
                    raise BelirsizHata(str(e)) from e
                raise
            except (OSError, http.client.HTTPException, ValueError) as e:
                raise BelirsizHata(c(f"Kiralama yanıtı alınamadı: {e}", f"No answer to the rental request: {e}")) from e
            if not isinstance(kimlik, int):
                raise BelirsizHata(c("Kiralama yanıtında makine numarası yok.", "The rental answer has no machine number."))
            return kimlik

    def makine(self, kimlik):
        """Makine bilgisi; makine yoksa None."""
        try:
            return self._istek("GET", f"/api/v0/instances/{int(kimlik)}/").get("instances") or None
        except VastHata as e:
            if e.kod == 404:
                return None
            raise

    def makinelerim(self):
        """Yalnızca bu aracın etiketlediği makineler."""
        bulunan, imlec = [], None
        for _ in range(40):
            yol = "/api/v1/instances/" + (f"?after_token={urllib.request.quote(str(imlec), safe='')}" if imlec else "")
            veri = self._istek("GET", yol)
            if not isinstance(veri.get("instances"), list):
                raise Hata(c("Vast.ai makine listesi beklenen biçimde değil.", "Unexpected machine list from Vast.ai."))
            bulunan += [m for m in veri["instances"] if str(m.get("label") or "").startswith(ETIKET_ON)]
            imlec = veri.get("next_token")
            if not imlec:
                return bulunan
        raise Hata(c("Vast.ai makine listesi beklenenden uzun.", "The Vast.ai machine list is longer than expected."))

    def anahtar_ekle(self, kimlik, acik_anahtar):
        self._istek("POST", f"/api/v0/instances/{int(kimlik)}/ssh/", {"ssh_key": acik_anahtar}, deneme=3)

    def yok_mu(self, kimlik):
        """İki ayrı uç da makineyi göstermiyorsa gerçekten silinmiştir."""
        return self.makine(kimlik) is None and all(m.get("id") != kimlik for m in self.makinelerim())

    def sil(self, kimlik, deneme=8):
        """Siler ve silindiğini doğrular. Doğrulayamazsa False döner."""
        for n in range(deneme):
            try:
                self._istek("DELETE", f"/api/v0/instances/{int(kimlik)}/", {}, deneme=2)
            except VastHata as e:
                if e.kod in (401, 403):
                    return False
            except Hata:
                pass
            time.sleep(sn(2))
            try:
                if self.yok_mu(kimlik):
                    return True
            except Hata:
                pass
            time.sleep(sn(min(30, 3 * 2 ** n)))
        return False
