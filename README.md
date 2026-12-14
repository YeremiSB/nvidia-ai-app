# BAST AI

Chat con IA (NVIDIA `nvidia/nemotron-3.5-super-vl-120b-a12b`) hecho con Flet 1.1.4:
Markdown + LaTeX en las respuestas, streaming palabra por palabra, historial local
SQLite por dispositivo, chats múltiples (renombrar/eliminar) y adjuntos de imagen
o archivo de texto/código con el botón clip.

## Correr local

```bash
pip install flet==1.1.4
python main.py
```

Sin dependencias extra: las peticiones HTTP usan `urllib` (en WASM, `pyfetch`).
La clave NVIDIA se puede dejar en la variable de entorno `NVIDIA_API_KEY`
(desktop) o pegarla en la app: engranaje de arriba → Configuración (en web se
guarda en `localStorage`; en desktop/Android en `api_key.txt` junto a la BD).
Sácala gratis en https://build.nvidia.com — no la compartas ni la subas al repo.

## Web

```bash
flet build web                   # renderer skwasm y exclusiones en pyproject.toml
                                 # (la BD, la clave y los logs NUNCA van al build)
python serve_gzip.py 8001        # servidor estatico con gzip + cache (recomendado)
# o: flet serve                  # simple, sin gzip: carga mucho mas lenta
```

En web los chats se guardan en `localStorage` (clave `bast_db_v1`); en
desktop/Android en `bast_ai.db` (SQLite) junto a `main.py`.

Las llamadas del navegador a la API de NVIDIA pasan por el worker de
`proxy/` (`bast-proxy.yeremisebastian15.workers.dev`): la API solo manda
headers CORS para `build.nvidia.com`, así que sin proxy el navegador
bloquea la petición ("Failed to fetch"). El worker reenvía el POST tal
cual (streaming incluido) y solo acepta los orígenes de la app.
Para actualizarlo: `cd proxy; npx wrangler deploy`.

## Publicar como servicio en ai.yeremisb.com

El build web se publica en el repo `YeremiSB/bast.yeremisb.com` (GitHub Pages)
sirviendo el dominio `ai.yeremisb.com` (`ia.yeremisb.com` redirige ahí):

```powershell
.\deploy.ps1
```

La primera vez: crear ese repo (`gh repo create YeremiSB/bast.yeremisb.com --public`)
y agregar en el DNS de `yeremisb.com` los registros
`CNAME ai -> YeremiSB.github.io` (proxy de Cloudflare **apagado**, para el certificado de Pages)
e `ia -> yeremisb.github.io` (proxy **encendido**: ahí manda el worker de `proxy-redirect/`, que redirige a `ai`).
El script compila con skwasm, copia
`build/web` al repo clonado al lado (`..\bast.yeremisb.com`), pone el archivo
`CNAME` (`ai.yeremisb.com`) y hace push. La BD y la clave nunca van al build (ver
`tool.flet.app.exclude` en `pyproject.toml`).

## Archivos privados (nunca al repo)

`bast_ai.db*`, `api_key.txt` — ya están en `.gitignore`.
