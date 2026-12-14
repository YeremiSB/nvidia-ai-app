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
flet build web --exclude tmp     # renderer skwasm ya va en pyproject.toml
python serve_gzip.py 8001        # servidor estatico con gzip + cache (recomendado)
# o: flet serve                  # simple, sin gzip: carga mucho mas lenta
```

En web los chats se guardan en `localStorage` (clave `bast_db_v1`); en
desktop/Android en `bast_ai.db` (SQLite) junto a `main.py`.

## Archivos privados (nunca al repo)

`bast_ai.db*`, `api_key.txt` — ya están en `.gitignore`.
