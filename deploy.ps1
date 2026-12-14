# Publica el build web en el repo YeremiSB/BAST-AI (GitHub Pages).
# El dominio servido es ai.yeremisb.com (ia.yeremisb.com redirige ahi).
# Uso:  .\deploy.ps1
# Requisitos: repo YeremiSB/BAST-AI creado (gh lo crea la primera vez),
# clonado al lado de esta carpeta como ..\BAST AI APP, y los registros DNS
# CNAME ai -> YeremiSB.github.io (proxy APAGADO en Cloudflare, para que Pages
# emita el certificado) e ia -> YeremiSB.github.io (proxy ENCENDIDO: worker
# de proxy-redirect/ que redirige a ai).
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false
Set-Location $PSScriptRoot

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
& ".\.venv\Scripts\flet.exe" build web
if ($LASTEXITCODE -ne 0) { throw "flet build web fallo (exit $LASTEXITCODE)" }

$dest = Join-Path (Split-Path $PSScriptRoot) "BAST AI APP"
if (-not (Test-Path $dest)) {
    gh repo clone YeremiSB/BAST-AI $dest
    if ($LASTEXITCODE -ne 0) { throw "No se pudo clonar YeremiSB/BAST-AI" }
}

Copy-Item "build\web\*" $dest -Recurse -Force
Set-Content -Path (Join-Path $dest "CNAME") -Value "ai.yeremisb.com" -NoNewline

git -C $dest add -A
git -C $dest commit -m "Deploy BAST AI web" --allow-empty
if ($LASTEXITCODE -ne 0) { throw "git commit fallo" }
git -C $dest -c credential.helper="!gh auth git-credential" push origin main
# (el credential.helper de gh evita que git se quede esperando la ventana de credenciales)
if ($LASTEXITCODE -ne 0) { throw "git push fallo (exit $LASTEXITCODE)" }

Write-Host "Publicado. Revisa https://ai.yeremisb.com (tarda 1-2 min en desplegar)" -ForegroundColor Green
