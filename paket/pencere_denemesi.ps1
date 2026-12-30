# .exe'yi çift tıklanmış gibi açar: Edge penceresi gelmeli, pencere kapanınca program da kapanmalı.
$ErrorActionPreference = 'Stop'
$env:LOCALAPPDATA = Join-Path $env:RUNNER_TEMP 'Ömer Şahin'
New-Item -ItemType Directory -Force $env:LOCALAPPDATA | Out-Null
$profil = Join-Path $env:LOCALAPPDATA 'bulut-model\durum\pencere'
function Pencereler { @(Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" | Where-Object { $_.CommandLine -like "*$profil*" }) }

$p = Start-Process dist\BulutModel.exe -PassThru
$son = (Get-Date).AddSeconds(60)
while (-not (Get-Process msedge -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -like '*Bulut Model*' })) {
  if ((Get-Date) -gt $son) { throw "Pencere açılmadı. Edge süreci: $((Pencereler).Count), program kapandı mı: $($p.HasExited)" }
  Start-Sleep -Milliseconds 500
}
Start-Sleep 3
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$e = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$r = New-Object System.Drawing.Bitmap $e.Width, $e.Height
[System.Drawing.Graphics]::FromImage($r).CopyFromScreen(0, 0, 0, 0, $r.Size)
$r.Save("$PWD\pencere.png")
if ($p.HasExited) { throw 'Program pencere açıkken kapandı.' }

Pencereler | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
if (-not $p.WaitForExit(40000)) { throw 'Pencere kapandı ama program kapanmadı.' }
"Pencere açıldı ve kapanınca program da kapandı."
