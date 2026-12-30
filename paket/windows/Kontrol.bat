@echo off
if not exist "%~dp0python\python.exe" goto cikar
"%~dp0python\python.exe" "%~dp0uygulama\baslat.py" kontrol
pause
exit /b
:cikar
echo Once zip dosyasinin tamamini bir klasore cikar: sag tik, Tumunu Ayikla.
pause
