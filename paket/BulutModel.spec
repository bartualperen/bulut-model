# Tek dosyalık Windows programı:  pyinstaller paket/BulutModel.spec
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                 VarStruct, VSVersionInfo)

KOK = Path(SPECPATH).parent
surum = (0, 4, 0, 0)
bilgi = VSVersionInfo(ffi=FixedFileInfo(filevers=surum, prodvers=surum), kids=[
    StringFileInfo([StringTable("041f04b0", [StringStruct("ProductName", "Bulut Model"), StringStruct("FileDescription", "Bulut Model"),
                                             StringStruct("ProductVersion", "0.4.0"), StringStruct("FileVersion", "0.4.0")])]),
    VarFileInfo([VarStruct("Translation", [0x041F, 1200])])])
a = Analysis([str(KOK / "paket/baslat.py")], pathex=[str(KOK)],
             datas=[(str(KOK / "bulut_model/web"), "bulut_model/web"), (str(KOK / "bulut_model/nobetci.sh"), "bulut_model")],
             excludes=["tkinter", "unittest", "pydoc", "sqlite3"])
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name="BulutModel", console=False, upx=False,
          icon=str(KOK / "paket/simge.ico"), version=bilgi)
