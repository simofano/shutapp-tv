# Crea dist\shutapp-tv.tar.gz da copiare sul Raspberry Pi.
# Uso (nella cartella del progetto):  powershell -ExecutionPolicy Bypass -File .\pacchetto.ps1
$ErrorActionPreference = 'Stop'
Set-Location -Path $PSScriptRoot

$files = @('shutapp_tv', 'tests', 'run.py', 'install.sh', 'uninstall.sh', 'shutapp-tv.service', 'README.md')
foreach ($f in $files) {
    if (-not (Test-Path $f)) { throw "Manca $f" }
}
New-Item -ItemType Directory -Force -Path 'dist' | Out-Null
$stage = 'dist\shutapp-tv'
$out = 'dist\shutapp-tv.tar.gz'
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
if (Test-Path $out) { Remove-Item $out }

# Copia in dist\shutapp-tv, senza i file temporanei di Python.
New-Item -ItemType Directory -Path $stage | Out-Null
foreach ($f in $files) { Copy-Item -Recurse -Path $f -Destination $stage }
Get-ChildItem -Path $stage -Recurse -Force -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force

& "$env:SystemRoot\System32\tar.exe" -czf $out -C 'dist' 'shutapp-tv'
if ($LASTEXITCODE -ne 0) { throw "tar non riuscito" }
Remove-Item -Recurse -Force $stage

$size = [math]::Round((Get-Item $out).Length / 1KB)
Write-Host "Pacchetto pronto: $out ($size KB)"
