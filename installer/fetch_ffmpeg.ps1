<#
  Baixa a versao estavel mais recente do FFmpeg para Windows (64 bits, build "gpl-shared")
  publicada pelo projeto BtbN/FFmpeg-Builds no GitHub e extrai em -Dest.
  Downloads the latest stable FFmpeg Windows build (64-bit, "gpl-shared") published by
  BtbN/FFmpeg-Builds on GitHub and extracts it into -Dest.

  Esse build inclui tudo o que o Gravador Multicamera usa / this build includes everything we use:
  dshow (cameras/microfones), h264_qsv + mjpeg_qsv (Intel Quick Sync), libx264, libmp3lame, AAC.
#>
param(
  [string]$Dest = "build\ffmpeg",
  [ValidateSet("stable","master")][string]$Channel = "stable"
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$headers = @{ "User-Agent" = "gravador-multicamera-build" }
$tok = if ($env:GH_TOKEN) { $env:GH_TOKEN } else { $env:GITHUB_TOKEN }
if ($tok) { $headers["Authorization"] = "Bearer $tok" }

$rel = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/tags/latest"
$assets = $rel.assets | Where-Object { $_.name -like "*win64-gpl-shared*.zip" }

if ($Channel -eq "stable") {
  # ex.: ffmpeg-n7.1-latest-win64-gpl-shared-7.1.zip -> escolhe a maior versao n<maior>.<menor>
  $stable = $assets | Where-Object { $_.name -match '^ffmpeg-n(\d+)\.(\d+)-latest-win64-gpl-shared' } |
    Sort-Object { [int]([regex]::Match($_.name,'^ffmpeg-n(\d+)\.(\d+)').Groups[1].Value) },
                { [int]([regex]::Match($_.name,'^ffmpeg-n(\d+)\.(\d+)').Groups[2].Value) } -Descending
  $asset = $stable | Select-Object -First 1
}
if (-not $asset) { $asset = $assets | Where-Object { $_.name -like "ffmpeg-master-latest-*" } | Select-Object -First 1 }
if (-not $asset) { throw "Nenhum build do FFmpeg encontrado / no FFmpeg build found" }

Write-Host "FFmpeg: $($asset.name)"
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("ffmpeg_" + [guid]::NewGuid())
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$zip = Join-Path $tmp "ffmpeg.zip"
Invoke-WebRequest -Headers $headers -Uri $asset.browser_download_url -OutFile $zip
Expand-Archive -Path $zip -DestinationPath $tmp -Force
$root = Get-ChildItem -Path $tmp -Directory | Where-Object { Test-Path (Join-Path $_.FullName "bin\ffmpeg.exe") } | Select-Object -First 1
if (-not $root) { throw "ffmpeg.exe nao encontrado no pacote / ffmpeg.exe not found in archive" }

if (Test-Path $Dest) { Remove-Item -Recurse -Force $Dest }
New-Item -ItemType Directory -Force -Path (Join-Path $Dest "bin") | Out-Null
Copy-Item (Join-Path $root.FullName "bin\*") (Join-Path $Dest "bin") -Recurse -Force
Copy-Item (Join-Path $root.FullName "LICENSE.txt") $Dest -ErrorAction SilentlyContinue
Set-Content -Path (Join-Path $Dest "FFMPEG_BUILD.txt") -Value @(
  "Build: $($asset.name)",
  "Origem / Source: https://github.com/BtbN/FFmpeg-Builds/releases/tag/latest",
  "Codigo-fonte do FFmpeg / FFmpeg source code: https://github.com/FFmpeg/FFmpeg",
  "Licenca / License: GPL v3 (veja LICENSE.txt)"
) -Encoding UTF8
& (Join-Path $Dest "bin\ffmpeg.exe") -hide_banner -version | Select-Object -First 1
Remove-Item -Recurse -Force $tmp
