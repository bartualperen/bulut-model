@echo off
if not exist "%~dp0python\pythonw.exe" goto cikar
start "" "%~dp0python\pythonw.exe" "%~dp0uygulama\baslat.py"
exit /b
:cikar
echo Once zip dosyasinin tamamini bir klasore cikar: sag tik, Tumunu Ayikla.
echo Sonra cikan klasordeki BulutModel.bat dosyasina cift tikla.
pause
