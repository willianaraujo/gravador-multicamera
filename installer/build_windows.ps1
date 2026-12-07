<#
  Compila o Gravador Multicamera no Windows: executavel (PyInstaller) + instalador (Inno Setup).
  Builds Gravador Multicamera on Windows: executable (PyInstaller) + installer (Inno Setup).

  Uso / Usage (PowerShell, na raiz do repositorio / from the repository root):
      powershell -ExecutionPolicy Bypass -File installer\build_windows.ps1
  Requisitos / Requirements: Python 3.10+ e Inno Setup 6 (winget install JRSoftware.InnoSetup)
#>
param([string]$Python = "python")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$version = (Get-Content VERSION -Raw).Trim()

Write-Host "== 1/4 Dependencias Python / Python dependencies"
& $Python -m pip install --upgrade pip | Out-Null
& $Python -m pip install -r requirements-build.txt

Write-Host "== 2/4 FFmpeg"
& "$PSScriptRoot\fetch_ffmpeg.ps1" -Dest "build\ffmpeg"

Write-Host "== 3/4 Executavel / Executable (PyInstaller)"
& $Python -m PyInstaller --noconfirm --clean --windowed `
  --name GravadorMulticamera `
  --icon "$root\assets\icon.ico" `
  --add-data "$root\assets\icon.ico;assets" `
  --distpath build\dist --workpath build\work --specpath build `
  src\gravador_multicamera.py

Write-Host "== 4/4 Instalador / Installer (Inno Setup)"
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
  foreach ($p in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
                   "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")) { if (Test-Path $p) { $iscc = $p; break } }
}
if (-not $iscc) { throw "Inno Setup 6 nao encontrado / not found (winget install JRSoftware.InnoSetup)" }
& $iscc "/DAppVersion=$version" installer\gravador-multicamera.iss
Write-Host "Pronto / Done: out\GravadorMulticamera-Setup-$version.exe"
