"""Paketlenmiş programın giriş noktası: argümansız açılınca pencere, argümanla komut satırı."""
import sys
import traceback

try:
    from bulut_model.cli import ana
    kod = ana(sys.argv[1:] or ["pencere"])
except Exception:
    if sys.stderr is not None:
        raise
    import ctypes  # konsol yok: hata sessizce kaybolmasın
    ctypes.WinDLL("user32").MessageBoxW(None, traceback.format_exc()[-1500:], "Bulut Model açılamadı", 0x10)
    kod = 1
sys.exit(kod)
