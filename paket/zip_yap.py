"""Windows paketini üretir. Windows gerekmez:

    python3 paket/zip_yap.py python-3.14.11-embed-amd64.zip

Python'un resmi taşınabilir Windows paketini (python.org) programla ve kök sertifika listesiyle birleştirir."""
import hashlib
import sys
import zipfile
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))
from bulut_model import __version__  # noqa: E402

PYTHON_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"  # 3.14.11, python.org'daki değer
SERTIFIKALAR = Path("/usr/share/ca-certificates/mozilla")  # Debian/Ubuntu: ca-certificates paketi
ZAMAN = (2026, 12, 31, 0, 0, 0)


def main(python_zip):
    ham = Path(python_zip).read_bytes()
    if hashlib.sha256(ham).hexdigest() != PYTHON_SHA256:
        sys.exit("Python paketi beklenen dosya değil (SHA-256 uyuşmuyor).")
    kokler = [f.read_text(encoding="ascii").strip() for f in sorted(SERTIFIKALAR.glob("*.crt"))]
    if len(kokler) < 100:
        sys.exit(f"Kök sertifikalar bulunamadı: {SERTIFIKALAR}")
    cikti = KOK / "dist" / f"BulutModel-{__version__}-windows.zip"
    cikti.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(cikti, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        def ekle(ad, veri):
            z.writestr(zipfile.ZipInfo("BulutModel/" + ad, ZAMAN), veri, zipfile.ZIP_DEFLATED, 9)

        def metin(ad, kaynak, bom=""):
            ekle(ad, (bom + kaynak.read_text(encoding="utf-8").replace("\n", "\r\n")).encode())
        for ad in ("BulutModel.bat", "Kontrol.bat"):
            metin(ad, KOK / "paket/windows" / ad)
        metin("OKU.txt", KOK / "paket/windows/OKU.txt", "\ufeff")
        with zipfile.ZipFile(python_zip) as p:
            for ad in p.namelist():
                veri = p.read(ad)
                if ad == "python314._pth":  # yalnızca kendi kitaplığı ve bizim klasör
                    veri = b"python314.zip\r\n.\r\n..\\uygulama\r\n"
                ekle("python/" + ad, veri)
        ekle("uygulama/baslat.py", (KOK / "paket/baslat.py").read_bytes())
        for f in sorted((KOK / "bulut_model").rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                ekle("uygulama/" + f.relative_to(KOK).as_posix(), f.read_bytes())
        ekle("uygulama/bulut_model/kokler.pem", ("\n".join(kokler) + "\n").encode())
    print(f"{cikti}  {cikti.stat().st_size / 1e6:.1f} MB  sha256 {hashlib.sha256(cikti.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main(*sys.argv[1:]) if len(sys.argv) == 2 else sys.exit(__doc__)
