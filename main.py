import flet as ft
import json
import os
import base64
import sqlite3
import sys
import uuid
import asyncio
import re
import urllib.error
import urllib.request
from datetime import datetime

api_key = os.environ.get("NVIDIA_API_KEY")

ES_WEB = sys.platform == "emscripten"

_ls = None

# ft.SharedPreferences (Flet 1.1.4): persistencia oficial resuelta por Flutter
# en el hilo principal. En web es el canal fiable: el puente `js` desde
# pyodide puede no tener acceso a localStorage según el contexto de ejecución.
_prefs = None
_prefs_mirror = {}
_prefs_pendientes = {}
_prefs_diag = ""

# Cuentas opcionales con Google + Supabase (ver supabase/CUENTAS-GOOGLE.md).
# Sin configurar (vacíos) la app funciona igual que hoy: todo local.
# La clave de NVIDIA NUNCA se envía a Supabase; solo se sincronizan chats.
SUPABASE_URL = "https://auth.yeremisb.com"  # proxy Cloudflare -> Supabase (dominio bonito)
SUPABASE_ANON_KEY = "sb_publishable_LacrWDhLgP8tkf0tkDlSGQ_cYlDhAV-"  # clave pública (publishable); la protege RLS
_sesion_bast = None  # dict con access_token/refresh_token/expires_in/saved_at


def _supabase_ok():
    return bool(SUPABASE_URL and SUPABASE_ANON_KEY)


def _jwt_payload(token):
    """Decodifica (sin verificar) el payload de un JWT: solo para leer sub/email."""
    try:
        parte = str(token).split(".")[1]
        parte += "=" * (-len(parte) % 4)
        return json.loads(base64.urlsafe_b64decode(parte.encode()).decode("utf-8", "ignore"))
    except Exception:
        return {}


def _sesion_token():
    """Access token vigente o None (sin sesión, sin configurar, o expirado)."""
    if not _supabase_ok() or not isinstance(_sesion_bast, dict):
        return None
    token = str(_sesion_bast.get("access_token") or "")
    if not token:
        return None
    try:
        vence = float(_sesion_bast.get("saved_at") or 0) + float(_sesion_bast.get("expires_in") or 3600)
        if vence and datetime.now().timestamp() >= vence:
            return None
    except Exception:
        pass
    return token


def _email_sesion():
    token = _sesion_token()
    if not token:
        return ""
    return str(_jwt_payload(token).get("email") or "")


def _guardar_sesion(sesion):
    global _sesion_bast
    _sesion_bast = sesion if isinstance(sesion, dict) and sesion.get("access_token") else None
    if _sesion_bast:
        _ls_set("bast_session", json.dumps(_sesion_bast))
    return _sesion_bast


def _limpiar_sesion():
    global _sesion_bast
    _sesion_bast = None
    _prefs_mirror.pop("bast_session", None)
    _ls_set("bast_session", "")


def _mensajes_de_chat(chat_id):
    conn = _conectar()
    cur = conn.cursor()
    cur.execute(
        "SELECT rol, texto, imagen_path, fecha FROM mensajes WHERE chat_id = ? ORDER BY id",
        (chat_id,),
    )
    filas = cur.fetchall()
    _cerrar(conn)
    return [
        {"rol": r[0], "texto": r[1], "imagen_path": r[2], "fecha": r[3]}
        for r in filas
    ]


def _sincronizar_chats():
    """Sube chats locales y baja los de la cuenta. Nunca rompe la app: ante
    cualquier error devuelve False y todo sigue en modo local."""
    try:
        token = _sesion_token()
        if not token:
            return False
        user_id = str(_jwt_payload(token).get("sub") or "")
        if not user_id:
            return False
        base = SUPABASE_URL.rstrip("/")
        headers = {
            "apikey": SUPABASE_ANON_KEY,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            # Sin User-Agent explicito, Cloudflare (proxy auth.yeremisb.com)
            # responde 403 error 1010 a clientes sin UA de navegador.
            "User-Agent": "BAST-AI/1.0",
        }

        def pedir(ruta, metodo="GET", datos=None, extra=None):
            cab = dict(headers)
            if extra:
                cab.update(extra)
            req = urllib.request.Request(
                base + ruta,
                data=json.dumps(datos).encode("utf-8") if datos is not None else None,
                headers=cab,
                method=metodo,
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                cuerpo = resp.read().decode("utf-8", "ignore")
                return json.loads(cuerpo) if cuerpo.strip() else None

        remotos = pedir("/rest/v1/chats?select=id,titulo,fecha_actualizacion,mensajes") or []
        locales = listar_chats()  # [(id, titulo, fecha_actualizacion)]
        ids_locales = {f[0] for f in locales}

        # Bajar: chats de la cuenta que no existen en este dispositivo.
        ahora = datetime.now().isoformat()
        for remoto in remotos:
            rid = str(remoto.get("id") or "")
            if not rid or rid in ids_locales:
                continue
            conn = _conectar()
            cur = conn.cursor()
            cur.execute(
                "INSERT OR IGNORE INTO chats (id, titulo, fecha_actualizacion) VALUES (?, ?, ?)",
                (rid, str(remoto.get("titulo") or "Nueva conversación"),
                 str(remoto.get("fecha_actualizacion") or ahora)),
            )
            for m in remoto.get("mensajes") or []:
                if isinstance(m, dict):
                    cur.execute(
                        "INSERT INTO mensajes (chat_id, rol, texto, imagen_path, fecha) VALUES (?, ?, ?, ?, ?)",
                        (rid, str(m.get("rol") or "usuario"), str(m.get("texto") or ""),
                         m.get("imagen_path"), str(m.get("fecha") or ahora)),
                    )
            conn.commit()
            _cerrar(conn)
            ids_locales.add(rid)
        if remotos:
            _marcar_sucia()

        # Subir: todos los chats locales (upsert por id; RLS limita a la cuenta).
        filas = [
            {
                "id": f[0],
                "user_id": user_id,
                "titulo": f[1],
                "fecha_actualizacion": f[2],
                "actualizado_en": datetime.now().isoformat(),
                "mensajes": _mensajes_de_chat(f[0]),
            }
            for f in locales
        ]
        if filas:
            pedir(
                "/rest/v1/chats",
                metodo="POST",
                datos=filas,
                extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
        return True
    except Exception:
        return False


def _programar_prefs_set(clave, valor):
    """Agenda una escritura async en SharedPreferences; si no hay loop, queda pendiente."""
    if _prefs is None or not ES_WEB:
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _prefs_pendientes[str(clave)] = str(valor)
        return False
    try:
        loop.create_task(_prefs.set(str(clave), str(valor)))
        return True
    except Exception:
        _prefs_pendientes[str(clave)] = str(valor)
        return False


def _ls_obtener():
    """Obtiene localStorage de JS probando múltiples caminos (pyodide es inconsistente)."""
    global _ls
    if _ls is not None:
        return _ls
    if not ES_WEB:
        return None
    # Camino 1: from js import window -> window.localStorage
    try:
        from js import window as _w
        _ls = _w.localStorage
        _ls.getItem("__bast_test__")
        return _ls
    except Exception:
        _ls = None
    # Camino 2: from js import localStorage
    try:
        from js import localStorage as _ls_mod
        _ls = _ls_mod
        _ls.getItem("__bast_test__")
        return _ls
    except Exception:
        _ls = None
    # Camino 3: import js -> js.window.localStorage
    try:
        import js as _js_mod
        _ls = _js_mod.window.localStorage
        _ls.getItem("__bast_test__")
        return _ls
    except Exception:
        _ls = None
    # Camino 4: js.eval para forzar acceso global
    try:
        import js as _js_mod
        _ls = _js_mod.eval("window.localStorage")
        _ls.getItem("__bast_test__")
        return _ls
    except Exception:
        _ls = None
    return None


def _ls_eval_get(clave):
    """Fallback: lee localStorage vía js.eval si el acceso por objeto falla."""
    if not ES_WEB:
        return None
    try:
        import js as _js_mod
        esc = clave.replace("\\", "\\\\").replace("'", "\\'")
        resultado = _js_mod.eval(f"window.localStorage.getItem('{esc}')")
        if resultado is not None:
            return str(resultado)
    except Exception:
        pass
    # Fallback 2: variable global window.__bast_*
    try:
        import js as _js_mod
        esc = clave.replace("\\", "\\\\").replace("'", "\\'")
        var = f"window.__bast_{esc}"
        resultado = _js_mod.eval(var)
        if resultado is not None:
            return str(resultado)
    except Exception:
        pass
    return None


def _ls_eval_set(clave, valor):
    """Fallback: escribe localStorage vía js.eval si el acceso por objeto falla."""
    if not ES_WEB:
        return
    try:
        import js as _js_mod
        esc_k = clave.replace("\\", "\\\\").replace("'", "\\'")
        esc_v = str(valor).replace("\\", "\\\\").replace("'", "\\'")
        _js_mod.eval(f"window.localStorage.setItem('{esc_k}', '{esc_v}')")
    except Exception:
        pass
    # Fallback 2: variable global window.__bast_*
    try:
        import js as _js_mod
        esc_k = clave.replace("\\", "\\\\").replace("'", "\\'")
        esc_v = str(valor).replace("\\", "\\\\").replace("'", "\\'")
        var = f"window.__bast_{esc_k}"
        _js_mod.eval(f"{var} = '{esc_v}'")
    except Exception:
        pass

URL_NVIDIA = "https://integrate.api.nvidia.com/v1/chat/completions"
# La API de NVIDIA solo manda CORS para build.nvidia.com; desde el navegador
# hay que pasar por nuestro worker (proxy/): reenvia tal cual y pone el ACAO.
URL_PROXY_WEB = "https://bast-proxy.yeremisebastian15.workers.dev/"


def _headers_web():
    return {**headers, "X-Bast-Proxy": "1", "Accept": "text/event-stream"}


def _ls_get(clave):
    if ES_WEB and clave in _prefs_mirror:
        return _prefs_mirror[clave]
    _ls_ref = _ls_obtener()
    if _ls_ref is not None:
        try:
            valor = _ls_ref.getItem(clave)
            return str(valor) if valor is not None else None
        except Exception:
            pass
    # Fallback: js.eval directo si el acceso por objeto falló
    resultado = _ls_eval_get(clave)
    if resultado is not None:
        return resultado
    return _prefs_mirror.get(clave)


def _ls_set(clave, valor):
    if not ES_WEB:
        return
    _prefs_mirror[str(clave)] = str(valor)
    _programar_prefs_set(clave, valor)
    _ls_ref = _ls_obtener()
    if _ls_ref is not None:
        try:
            _ls_ref.setItem(clave, valor)
            return
        except Exception:
            pass
    # Fallback: js.eval directo si el acceso por objeto falló
    _ls_eval_set(clave, valor)


async def _cargar_prefs_iniciales():
    """Lee clave y dump de la DB desde SharedPreferences al arrancar (web).

    Incluye una sonda set/get y deja el resultado en `_prefs_diag` para
    mostrarlo en la UI: así se distingue servicio ausente, error de
    invocación, set rechazado (False) o lectura vacía.
    """
    global _clave_en_uso, _prefs_diag
    partes = []
    if _prefs is None or not ES_WEB:
        _prefs_diag = "sin servicio SharedPreferences"
        return
    partes.append(f"jsLS={'sí' if _ls_obtener() is not None else 'no'}")
    try:
        ok_set = await _prefs.set("__bast_probe__", "ok")
        probe = await _prefs.get("__bast_probe__")
        partes.append(f"sonda set={ok_set!r} get={probe!r}")
    except Exception as ex:
        partes.append(f"sonda ERROR {ex!r}")
    try:
        clave = await _prefs.get("nvidia_key")
        partes.append(f"clave={'sí' if clave else 'no'}")
        if clave:
            _prefs_mirror["nvidia_key"] = str(clave)
            if not _clave_en_uso:
                _clave_en_uso = str(clave)
                _aplicar_clave(_clave_en_uso)
    except Exception as ex:
        partes.append(f"clave ERROR {ex!r}")
    try:
        # Sesión de cuenta (Google+Supabase): la página auth-callback.html la
        # guarda en localStorage como flutter.bast_session (string JSON).
        cruda = await _prefs.get("bast_session")
        if cruda:
            _prefs_mirror["bast_session"] = str(cruda)
            _guardar_sesion(json.loads(str(cruda)))
            partes.append(f"sesion={'sí' if _sesion_bast else 'no'}")
    except Exception as ex:
        partes.append(f"sesion ERROR {ex!r}")
    try:
        dump = await _prefs.get("bast_db_v1")
        if dump:
            _prefs_mirror["bast_db_v1"] = str(dump)
            conn = _conectar()
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM chats")
            if not cur.fetchone()[0]:
                # init_db() ya creó las tablas vacías: hay que soltarlas
                # antes de ejecutar el dump (su CREATE TABLE no lleva IF NOT EXISTS).
                conn.executescript(
                    "DROP TABLE IF EXISTS mensajes; DROP TABLE IF EXISTS chats;"
                )
                conn.executescript(str(dump))
                cur.execute("SELECT COUNT(*) FROM chats")
                partes.append(f"db=sí restaurados={cur.fetchone()[0]} chats")
            else:
                partes.append("db=sí (ya había chats)")
        else:
            partes.append("db=no")
    except Exception as ex:
        partes.append(f"db ERROR {ex!r}")
    _prefs_diag = " · ".join(partes)


async def _descargar_prefs_pendientes():
    """Escribe en SharedPreferences lo que quedó pendiente por falta de loop."""
    if _prefs is None or not ES_WEB:
        return
    pendientes = list(_prefs_pendientes.items())
    _prefs_pendientes.clear()
    for clave, valor in pendientes:
        try:
            await _prefs.set(clave, valor)
        except Exception:
            _prefs_pendientes[clave] = valor


def _pdf_contenido_a_texto(contenido):
    """Extrae el texto de un content stream PDF ya descomprimido (str latin-1)."""
    partes = []
    i = 0
    n = len(contenido)

    def dec_bytes(b):
        if b.startswith(b"\xfe\xff"):
            try:
                return b[2:].decode("utf-16-be", errors="replace")
            except Exception:
                pass
        return b.decode("latin-1", errors="replace")

    while i < n:
        c = contenido[i]
        if c == "(":
            depth = 1
            i += 1
            buf = bytearray()
            while i < n and depth > 0:
                ch = contenido[i]
                if ch == "\\" and i + 1 < n:
                    nxt = contenido[i + 1]
                    escapes = {"n": 10, "r": 13, "t": 9, "b": 8, "f": 12, "(": 40, ")": 41, "\\": 92}
                    if nxt in escapes:
                        buf.append(escapes[nxt])
                        i += 2
                    elif nxt.isdigit():
                        j = i + 1
                        digitos = ""
                        while j < n and len(digitos) < 3 and contenido[j].isdigit():
                            digitos += contenido[j]
                            j += 1
                        buf.append(int(digitos, 8) & 0xFF)
                        i = j
                    elif nxt in "\r\n":
                        i += 2
                        if nxt == "\r" and i < n and contenido[i] == "\n":
                            i += 1
                    else:
                        buf.append(ord(nxt) & 0xFF)
                        i += 2
                elif ch == "(":
                    depth += 1
                    buf.append(40)
                    i += 1
                elif ch == ")":
                    depth -= 1
                    i += 1
                    if depth > 0:
                        buf.append(41)
                else:
                    buf.append(ord(ch) & 0xFF)
                    i += 1
            partes.append(dec_bytes(bytes(buf)))
            continue
        if c == "<":
            if i + 1 < n and contenido[i + 1] == "<":
                i += 2
                continue
            fin = contenido.find(">", i)
            if fin == -1:
                break
            hx = re.sub(r"[^0-9A-Fa-f]", "", contenido[i + 1:fin])
            if len(hx) % 2:
                hx += "0"
            try:
                partes.append(dec_bytes(bytes.fromhex(hx)))
            except Exception:
                pass
            i = fin + 1
            continue
        if c.isalpha() or c in "*'\"":
            j = i
            while j < n and (contenido[j].isalpha() or contenido[j] in "*'\""):
                j += 1
            op = contenido[i:j]
            if op in ("Td", "TD", "T*", "ET"):
                partes.append("\n")
            elif op == "TJ":
                partes.append(" ")
            i = j
            continue
        i += 1
    return "".join(partes)


def _texto_pdf_bytes(data):
    """Extrae texto de un PDF usando solo stdlib (zlib + regex por operador).

    Funciona en pyodide/WASM sin dependencias. Busca todos los streams,
    descomprime los FlateDecode y lee los strings de los operadores de texto
    (Tj, TJ, ', "). Maneja streams con \\n o \\r\\n y comprensión de longitud
    ausente o incorrecta.
    """
    import zlib

    textos = []

    # Buscar streams tolerando \\n o \\r\\n y compresión faltante/incorrecta
    for m in re.finditer(rb"stream\s*\r?\n(.*?)\r?\nendstream", data, re.DOTALL):
        crudo = m.group(1)
        # Si el stream empieza con espacios/encabezado del diccionario, limpiar
        crudo = crudo.lstrip()
        contenido = None
        # Probar descompresión zlib (FlateDecode) y también sin comprimir
        candidatos = [crudo]
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS, 15 + 32):
            try:
                obj = zlib.decompressobj(wbits)
                contenido = obj.decompress(crudo)
                if contenido:
                    break
            except Exception:
                continue
        if contenido is None:
            # Último intento: usar los bytes crudos tal cual (PDF sin comprimir)
            contenido = crudo
        try:
            t = _pdf_contenido_a_texto(contenido.decode("latin-1", errors="replace"))
        except Exception:
            continue
        if t.strip():
            textos.append(t)

    salida = "\n".join(textos)
    salida = re.sub(r"[ \t]+", " ", salida)
    salida = re.sub(r"\n{3,}", "\n\n", salida)
    return salida.strip()[:12000]


NEGRO_YEREMISB = "#0a0e0a"
VERDE_YEREMISB_CLARO = "#43d17a"
COLOR_USUARIO_BG = "#162316"
COLOR_IA_BG = "#111511"
ANCHO_MAX_BURBUJA = 640
MAX_HISTORIAL_API = 10
PAGINA_MENSAJES = 30
EXTS_IMAGEN = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
EXTS_TEXTO = {
    ".txt", ".md", ".py", ".js", ".ts", ".json", ".csv", ".html", ".css",
    ".java", ".c", ".cpp", ".h", ".log", ".xml", ".yml", ".yaml", ".sh",
    ".rb", ".php", ".sql", ".kt", ".swift", ".rs", ".go", ".lua", ".pl",
}
EXTS_OFICINA = {".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls"}
EXTS_PDF = {".pdf"}
_DIR_BASE = os.environ.get("FLET_APP_STORAGE_DATA") or os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(_DIR_BASE, "bast_ai.db")
CLAVE_PATH = os.path.join(_DIR_BASE, "api_key.txt")

headers = {
    "Authorization": f"Bearer {api_key}" if api_key else "",
    "Accept": "application/json",
}

_clave_en_uso = None
_CACHE_B64 = {}


def _aplicar_clave(clave):
    headers["Authorization"] = f"Bearer {clave}" if clave else ""


def _guardar_clave(clave):
    global _clave_en_uso
    _clave_en_uso = clave or ""
    _aplicar_clave(_clave_en_uso)
    if ES_WEB:
        _ls_set("nvidia_key", _clave_en_uso)
    else:
        try:
            with open(CLAVE_PATH, "w", encoding="utf-8") as f:
                f.write(_clave_en_uso)
        except Exception:
            pass


def _leer_clave_guardada():
    if ES_WEB:
        return _ls_get("nvidia_key")
    try:
        with open(CLAVE_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return None


def _obtener_clave():
    global _clave_en_uso
    if _clave_en_uso is None:
        _clave_en_uso = _leer_clave_guardada() or api_key or ""
        _aplicar_clave(_clave_en_uso)
    return _clave_en_uso


_conn_web = None
_conn_local = None
_conn_local_ruta = None
_db_sucia = False


def _conectar():
    global _conn_web, _conn_local, _conn_local_ruta
    if ES_WEB:
        if _conn_web is None:
            _conn_web = sqlite3.connect(":memory:")
            dump = _ls_get("bast_db_v1")
            if dump:
                try:
                    _conn_web.executescript(dump)
                except Exception:
                    pass
        return _conn_web
    if _conn_local is None or _conn_local_ruta != DB_PATH:
        if _conn_local is not None:
            try:
                _conn_local.close()
            except Exception:
                pass
        _conn_local = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn_local.execute("PRAGMA synchronous=NORMAL")
        _conn_local_ruta = DB_PATH
    return _conn_local


def _marcar_sucia():
    global _db_sucia
    _db_sucia = True


def _cerrar(conn):
    global _db_sucia
    if ES_WEB:
        if _db_sucia:
            _db_sucia = False
            try:
                _ls_set("bast_db_v1", "\n".join(conn.iterdump()))
            except Exception:
                pass
    # Sin web: la conexion es persistente y compartida; no se cierra
    # por operacion (eso disparaba un checkpoint WAL en cada escritura).


def init_db():
    conn = _conectar()
    if not ES_WEB:
        conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS chats (
            id TEXT PRIMARY KEY,
            titulo TEXT,
            fecha_actualizacion TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS mensajes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT,
            rol TEXT,
            texto TEXT,
            imagen_path TEXT,
            fecha TEXT,
            FOREIGN KEY (chat_id) REFERENCES chats(id)
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_mensajes_chat ON mensajes(chat_id, id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_chats_fecha ON chats(fecha_actualizacion DESC)")
    conn.commit()
    _cerrar(conn)


def crear_chat(titulo="Nueva conversación"):
    chat_id = str(uuid.uuid4())
    ahora = datetime.now().isoformat()
    conn = _conectar()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO chats (id, titulo, fecha_actualizacion) VALUES (?, ?, ?)",
        (chat_id, titulo, ahora),
    )
    conn.commit()
    _marcar_sucia()
    _cerrar(conn)
    return chat_id


def listar_chats():
    conn = _conectar()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, titulo, fecha_actualizacion FROM chats ORDER BY fecha_actualizacion DESC"
    )
    filas = cur.fetchall()
    _cerrar(conn)
    return filas


def obtener_mensajes_pagina(chat_id, limite=30, antes_de=None):
    conn = _conectar()
    cur = conn.cursor()
    if antes_de is None:
        cur.execute(
            "SELECT id, rol, texto, imagen_path FROM mensajes WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
            (chat_id, limite),
        )
    else:
        cur.execute(
            "SELECT id, rol, texto, imagen_path FROM mensajes WHERE chat_id = ? AND id < ? ORDER BY id DESC LIMIT ?",
            (chat_id, antes_de, limite),
        )
    filas = list(reversed(cur.fetchall()))
    _cerrar(conn)
    return filas


def obtener_historial_reciente(chat_id, limite=MAX_HISTORIAL_API):
    conn = _conectar()
    cur = conn.cursor()
    cur.execute(
        "SELECT rol, texto, imagen_path FROM mensajes WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
        (chat_id, limite),
    )
    filas = cur.fetchall()
    _cerrar(conn)
    return list(reversed(filas))


def guardar_mensaje(chat_id, rol, texto, imagen_path=None):
    conn = _conectar()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO mensajes (chat_id, rol, texto, imagen_path, fecha) VALUES (?, ?, ?, ?, ?)",
        (chat_id, rol, texto, imagen_path, datetime.now().isoformat()),
    )
    cur.execute(
        "UPDATE chats SET fecha_actualizacion = ? WHERE id = ?",
        (datetime.now().isoformat(), chat_id),
    )
    conn.commit()
    _marcar_sucia()
    _cerrar(conn)


def eliminar_chat(chat_id):
    conn = _conectar()
    cur = conn.cursor()
    cur.execute("DELETE FROM mensajes WHERE chat_id = ?", (chat_id,))
    cur.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
    conn.commit()
    _marcar_sucia()
    _cerrar(conn)


def actualizar_titulo_chat(chat_id, nuevo_titulo):
    conn = _conectar()
    cur = conn.cursor()
    cur.execute("UPDATE chats SET titulo = ? WHERE id = ?", (nuevo_titulo, chat_id))
    conn.commit()
    _marcar_sucia()
    _cerrar(conn)


def obtener_titulo_chat(chat_id):
    conn = _conectar()
    cur = conn.cursor()
    cur.execute("SELECT titulo FROM chats WHERE id = ?", (chat_id,))
    fila = cur.fetchone()
    _cerrar(conn)
    return fila[0] if fila else "Nueva conversación"


def _es_primer_mensaje_usuario(chat_id):
    conn = _conectar()
    cur = conn.cursor()
    cur.execute(
        "SELECT COUNT(*) FROM mensajes WHERE chat_id = ? AND rol = 'usuario' AND texto <> ''",
        (chat_id,),
    )
    n = cur.fetchone()[0]
    _cerrar(conn)
    return n <= 1


def _titulo_desde_texto(texto, maximo=45):
    limpio = " ".join((texto or "").split())
    if not limpio:
        return "Nueva conversación"
    if len(limpio) <= maximo:
        return limpio
    corte = limpio[:maximo].rsplit(" ", 1)[0].strip() or limpio[:maximo]
    return corte + "…"


init_db()


class App:
    def __init__(self):
        self.esperando = False
        self.anim_task = None
        self.imagen_seleccionada = None
        self.chat_activo = None
        self.file_picker = None

        self.campo = ft.TextField(
            hint_text="Escribe un mensaje...",
            expand=True,
            bgcolor="#121212",
            filled=True,
            border={
                ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, VERDE_YEREMISB_CLARO),
                    border_radius=10,
                ),
                ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, VERDE_YEREMISB_CLARO),
                    border_radius=10,
                ),
            },
            focused_bgcolor="#1a1a1a",
            color="#ffffff",
            hint_style=ft.TextStyle(color="#888888"),
            cursor_color=VERDE_YEREMISB_CLARO,
            on_submit=self.al_enviar,
        )
        self.mensajes = ft.ListView(
            expand=True,
            spacing=12,
            auto_scroll=True,
            padding=16,
        )
        self.cargando = ft.ProgressRing(
            visible=False,
            width=20,
            height=20,
            stroke_width=2,
            color=VERDE_YEREMISB_CLARO,
        )
        self.btn_enviar = ft.IconButton(
            icon=ft.Icons.SEND,
            icon_color=VERDE_YEREMISB_CLARO,
            tooltip="Enviar",
            on_click=self.al_enviar,
            hover_color="#2d4a2d",
        )
        self.btn_adjuntar = ft.PopupMenuButton(
            icon=ft.Icons.ATTACH_FILE,
            icon_color=VERDE_YEREMISB_CLARO,
            tooltip="Adjuntar",
            items=[
                ft.PopupMenuItem(
                    content="Imagen",
                    icon=ft.Icons.IMAGE,
                    on_click=self._abrir_selector_imagen,
                ),
                ft.PopupMenuItem(
                    content="Archivo",
                    icon=ft.Icons.INSERT_DRIVE_FILE,
                    on_click=self._abrir_selector_archivo,
                ),
            ],
        )
        self.chip_imagen = ft.Container(
            content=ft.Row(
                [
                    ft.Icon(ft.Icons.IMAGE, size=16, color=VERDE_YEREMISB_CLARO),
                    ft.Text("Imagen adjunta", size=12, color=VERDE_YEREMISB_CLARO),
                    ft.IconButton(
                        icon=ft.Icons.CLOSE,
                        icon_size=16,
                        icon_color=VERDE_YEREMISB_CLARO,
                        tooltip="Quitar imagen",
                        on_click=self._quitar_imagen,
                    ),
                ],
                tight=True,
                spacing=4,
            ),
            bgcolor="#1a1a1a",
            border_radius=8,
            padding=ft.Padding.only(left=8, right=4, top=4, bottom=4),
            visible=False,
        )
        self.chip_row = ft.Ref[ft.Row]()
        self.texto_chip = self.chip_imagen.content.controls[1]

        self.sidebar_visible = False

        # Column simple (no ListView): el ListView nacía invisible y su
        # viewport quedaba con altura de una sola fila (clipeaba el resto).
        self.lista_chats = ft.Column(
            spacing=4,
        )
        self.btn_nuevo_chat = ft.IconButton(
            icon=ft.Icons.ADD,
            icon_color=VERDE_YEREMISB_CLARO,
            tooltip="Nuevo chat",
            on_click=self._crear_nuevo_chat,
            hover_color="#2d4a2d",
        )
        self.url_launcher = None

    def _imagen_a_base64(self, imagen):
        clave_cache = None
        try:
            if isinstance(imagen, str) and not imagen.startswith("data:"):
                st = os.stat(imagen)
                clave_cache = (imagen, st.st_mtime_ns, st.st_size)
            elif isinstance(imagen, dict) and imagen.get("path"):
                st = os.stat(imagen["path"])
                clave_cache = (imagen["path"], st.st_mtime_ns, st.st_size)
            elif isinstance(imagen, dict) and imagen.get("bytes"):
                b = imagen["bytes"]
                clave_cache = ("mem", imagen.get("name", ""), len(b), hash(b[:8192]))
            if clave_cache is not None and clave_cache in _CACHE_B64:
                return _CACHE_B64[clave_cache]
        except Exception:
            clave_cache = None
        try:
            if isinstance(imagen, str) and imagen.startswith("data:"):
                return imagen
            if isinstance(imagen, dict):
                if imagen.get("bytes"):
                    datos = base64.b64encode(imagen["bytes"]).decode("utf-8")
                    ext = os.path.splitext(imagen.get("name", "img"))[1].lower()
                else:
                    with open(imagen["path"], "rb") as f:
                        datos = base64.b64encode(f.read()).decode("utf-8")
                    ext = os.path.splitext(imagen["path"])[1].lower()
            elif isinstance(imagen, bytes):
                datos = base64.b64encode(imagen).decode("utf-8")
                ext = ".jpg"
            else:
                with open(imagen, "rb") as f:
                    datos = base64.b64encode(f.read()).decode("utf-8")
                ext = os.path.splitext(imagen)[1].lower()
            mime = {
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
            }.get(ext, "image/jpeg")
            resultado = f"data:{mime};base64,{datos}"
            if clave_cache is not None:
                if len(_CACHE_B64) >= 16:
                    _CACHE_B64.pop(next(iter(_CACHE_B64)))
                _CACHE_B64[clave_cache] = resultado
            return resultado
        except Exception as ex:
            print(f"Error convirtiendo imagen: {ex}")
            return ""

    async def _abrir_selector_imagen(self, e):
        await self._elegir_adjunto(e, True)

    async def _abrir_selector_archivo(self, e):
        await self._elegir_adjunto(e, False)

    async def _elegir_adjunto(self, e, es_imagen):
        if self.file_picker is None:
            self.file_picker = ft.FilePicker()
            self.page.services.append(self.file_picker)
            self.page.update()
        try:
            if es_imagen:
                archivos = await self.file_picker.pick_files(
                    dialog_title="Selecciona una imagen",
                    file_type=ft.FilePickerFileType.CUSTOM,
                    allowed_extensions=["jpg", "jpeg", "png", "webp"],
                    with_data=ES_WEB,
                )
            else:
                archivos = await self.file_picker.pick_files(
                    dialog_title="Selecciona un archivo",
                    file_type=ft.FilePickerFileType.ANY,
                    with_data=ES_WEB,
                )
        except Exception as ex:
            self._agregar_mensaje_sistema(f"No se pudo abrir el selector: {ex}")
            return
        if not archivos:
            return
        archivo = archivos[0]
        self.imagen_seleccionada = {
            "path": archivo.path,
            "bytes": archivo.bytes,
            "name": archivo.name,
        }
        self.texto_chip.value = archivo.name
        self.chip_imagen.visible = True
        if self.chip_row.current is not None:
            self.chip_row.current.visible = True
        self._actualizar_entrada()

    def _ext_adjunto(self, adjunto):
        nombre = ""
        if isinstance(adjunto, dict):
            nombre = adjunto.get("name") or adjunto.get("path") or ""
        elif isinstance(adjunto, str):
            nombre = adjunto
        return os.path.splitext(nombre)[1].lower()

    def _bytes_adjunto(self, adjunto):
        if isinstance(adjunto, dict):
            if adjunto.get("bytes"):
                return adjunto["bytes"]
            if adjunto.get("path"):
                with open(adjunto["path"], "rb") as f:
                    return f.read()
        elif isinstance(adjunto, bytes):
            return adjunto
        elif isinstance(adjunto, str) and adjunto and not adjunto.startswith("data:"):
            with open(adjunto, "rb") as f:
                return f.read()
        return b""

    def _texto_adjunto(self, adjunto):
        ext = self._ext_adjunto(adjunto)
        if ext in EXTS_OFICINA or ext in EXTS_PDF:
            return self._texto_oficina(adjunto)
        try:
            return self._bytes_adjunto(adjunto).decode("utf-8", errors="replace")[:12000]
        except Exception:
            return ""

    def _texto_oficina(self, adjunto):
        """Extrae texto de archivos de Office y PDF usando solo stdlib (funciona en pyodide/WASM)."""
        import zipfile
        import xml.etree.ElementTree as ET
        import io

        ext = self._ext_adjunto(adjunto)
        nombre = adjunto.get("name", "archivo") if isinstance(adjunto, dict) else "archivo"
        try:
            bytes_data = self._bytes_adjunto(adjunto)
            if not bytes_data:
                return f"[No se pudo leer el contenido de {nombre}: el archivo está vacío o no se pudieron extraer los bytes]"

            if ext == ".pdf":
                # Intentar PyPDF2 en escritorio; si falla o devuelve vacío,
                # usar el extractor stdlib (funciona en web y escritorio).
                contenido = ""
                if not ES_WEB:
                    try:
                        import PyPDF2
                        reader = PyPDF2.PdfReader(io.BytesIO(bytes_data))
                        partes = []
                        for pagina in reader.pages:
                            texto = pagina.extract_text()
                            if texto and texto.strip():
                                partes.append(texto)
                        contenido = "\n".join(partes)
                    except Exception:
                        contenido = ""
                if not contenido.strip():
                    try:
                        contenido = _texto_pdf_bytes(bytes_data)
                    except Exception:
                        contenido = ""
                if contenido.strip():
                    return contenido[:12000]
                return f"[El archivo {nombre} no contiene texto extraíble]"

            buf = io.BytesIO(bytes_data)
            try:
                zf = zipfile.ZipFile(buf)
            except zipfile.BadZipFile:
                return f"[El archivo {nombre} no es un archivo Office válido]"

            def xml_texto(parte):
                try:
                    contenido = zf.read(parte)
                    root = ET.fromstring(contenido)
                    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
                          "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
                          "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
                          "x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                    textos = []
                    # Buscar todos los nodos de texto (w:t, a:t, x:v)
                    for elem in root.iter():
                        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
                        if tag in ("t", "v"):
                            if elem.text and elem.text.strip():
                                textos.append(elem.text)
                    return textos
                except Exception:
                    return []

            partes = []
            if ext == ".docx":
                partes = xml_texto("word/document.xml")
                # También headers/footers si existen
                for i in range(1, 10):
                    partes += xml_texto(f"word/header{i}.xml")
                    partes += xml_texto(f"word/footer{i}.xml")
            elif ext == ".pptx":
                # Leer todas las diapositivas
                for i in range(1, 50):
                    parte = f"ppt/slides/slide{i}.xml"
                    try:
                        partes += xml_texto(parte)
                    except KeyError:
                        break
            elif ext in (".xlsx", ".xls"):
                for i in range(1, 50):
                    parte = f"xl/worksheets/sheet{i}.xml"
                    try:
                        partes += xml_texto(parte)
                    except KeyError:
                        break

            contenido = "\n".join(partes)[:12000]
            if not contenido.strip():
                return f"[El archivo {nombre} no contiene texto extraíble]"
            return contenido
        except Exception as ex:
            return f"[Error al leer {nombre}: {str(ex)[:200]}]"
        return f"[No se pudo extraer texto de {nombre}]"

    def _partes_adjunto_api(self, adjunto):
        ext = self._ext_adjunto(adjunto)
        if ext in EXTS_IMAGEN:
            url = self._imagen_a_base64(adjunto)
            return [{"type": "image_url", "image_url": {"url": url}}] if url else []
        if ext in EXTS_TEXTO or ext in EXTS_OFICINA or ext in EXTS_PDF:
            nombre = adjunto.get("name", "archivo") if isinstance(adjunto, dict) else "archivo"
            return [{"type": "text", "text": f"Archivo adjunto: {nombre}\n\n{self._texto_adjunto(adjunto)}"}]
        return []

    def _partes_desde_db(self, valor):
        if not valor or not isinstance(valor, str):
            return []
        if valor.startswith("texto:"):
            resto = valor[6:]
            nombre = "Archivo adjunto"
            if "|" in resto:
                nombre_b64, resto = resto.split("|", 1)
                try:
                    nombre = base64.b64decode(nombre_b64).decode("utf-8", errors="replace") or nombre
                except Exception:
                    pass
            try:
                contenido = base64.b64decode(resto).decode("utf-8", errors="replace")
                titulo = f"Archivo adjunto ({nombre})" if nombre != "Archivo adjunto" else "Archivo adjunto"
                return [{"type": "text", "text": f"{titulo}:\n\n{contenido}"}]
            except Exception:
                return []
        if valor.startswith("data:") or self._ext_adjunto(valor) in EXTS_IMAGEN:
            url = self._imagen_a_base64(valor)
            return [{"type": "image_url", "image_url": {"url": url}}] if url else []
        return []

    def _valor_db_adjunto(self, adjunto):
        if not isinstance(adjunto, dict):
            return adjunto
        ext = self._ext_adjunto(adjunto)
        if ext in EXTS_IMAGEN:
            return adjunto.get("path") or self._imagen_a_base64(adjunto)
        if ext in EXTS_TEXTO or ext in EXTS_OFICINA or ext in EXTS_PDF:
            nombre = adjunto.get("name") or "Archivo adjunto"
            return (
                "texto:"
                + base64.b64encode(nombre.encode("utf-8")).decode("utf-8")
                + "|"
                + base64.b64encode(self._texto_adjunto(adjunto).encode("utf-8")).decode("utf-8")
            )
        return None

    def _quitar_imagen(self, e):
        self.imagen_seleccionada = None
        self.chip_imagen.visible = False
        if self.chip_row.current is not None:
            self.chip_row.current.visible = False
        self.page.update()

    def _agregar_mensaje_sistema(self, texto, color="#888888"):
        self.mensajes.controls.append(
            ft.Row(
                alignment=ft.MainAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        content=ft.Text(
                            texto,
                            color=color,
                            size=12,
                            font_family="Space Grotesk",
                        ),
                        padding=8,
                        bgcolor="#1a1a1a",
                        border_radius=6,
                    )
                ],
            )
        )
        self._actualizar_mensajes()

    def _imagen_src(self, imagen):
        if isinstance(imagen, dict):
            if self._ext_adjunto(imagen) not in EXTS_IMAGEN:
                return ""
            if imagen.get("bytes"):
                return self._imagen_a_base64(imagen)
            return imagen.get("path", "")
        if isinstance(imagen, str) and imagen.startswith("texto:"):
            return ""
        return imagen or ""

    def _etiqueta_adjunto(self, imagen):
        if isinstance(imagen, dict):
            if imagen.get("name"):
                return imagen["name"]
            ruta = imagen.get("path") or ""
            return os.path.basename(ruta) if ruta else "Archivo adjunto"
        if isinstance(imagen, str):
            if imagen.startswith("texto:"):
                resto = imagen[6:]
                if "|" in resto:
                    try:
                        nombre = base64.b64decode(resto.split("|", 1)[0]).decode("utf-8", errors="replace")
                        if nombre:
                            return nombre
                    except Exception:
                        pass
                return "Archivo adjunto"
            if imagen.startswith("data:"):
                return "Imagen adjunta"
            return os.path.basename(imagen) or "Archivo adjunto"
        return "Archivo adjunto"

    def _normalizar_latex(self, texto):
        texto = re.sub(r"\\\[(.*?)\\\]", r"$$\1$$", texto, flags=re.DOTALL)
        texto = re.sub(r"\\\((.*?)\\\)", r"$\1$", texto, flags=re.DOTALL)
        return texto

    def _ancho_burbuja(self):
        ancho_page = 0
        try:
            ancho_page = self.page.width or 0
        except Exception:
            ancho_page = 0
        if ancho_page and ancho_page > 0:
            ancho_contenido = ancho_page - 24
            return min(ANCHO_MAX_BURBUJA, max(180, ancho_contenido * 0.88))
        return ANCHO_MAX_BURBUJA

    def _markdown_ia(self, texto):
        ancho = self._ancho_burbuja()
        estilo = ft.TextStyle(color="#ffffff", font_family="Space Grotesk", size=14)
        return ft.Markdown(
            self._normalizar_latex(texto),
            width=ancho - 28,
            selectable=True,
            extension_set=ft.MarkdownExtensionSet.GITHUB_FLAVORED,
            code_theme="atom-one-dark",
            soft_line_break=True,
            latex_scale_factor=1.0,
            latex_style=estilo,
            md_style_sheet=ft.MarkdownStyleSheet(
                p_text_style=estilo,
                h1_text_style=ft.TextStyle(color=VERDE_YEREMISB_CLARO, font_family="Space Grotesk", size=20, weight=ft.FontWeight.BOLD),
                h2_text_style=ft.TextStyle(color=VERDE_YEREMISB_CLARO, font_family="Space Grotesk", size=17, weight=ft.FontWeight.BOLD),
                h3_text_style=ft.TextStyle(color="#ffffff", font_family="Space Grotesk", size=15, weight=ft.FontWeight.BOLD),
                strong_text_style=ft.TextStyle(color="#ffffff", font_family="Space Grotesk", size=14, weight=ft.FontWeight.BOLD),
                em_text_style=ft.TextStyle(color="#ffffff", font_family="Space Grotesk", size=14, italic=True),
                list_bullet_text_style=estilo,
            ),
        )

    def _burbuja_ia_vacia(self):
        md = self._markdown_ia("")
        puntos = ft.Text(
            "", visible=False, color=VERDE_YEREMISB_CLARO, size=14, font_family="Space Grotesk"
        )
        label = ft.Text(
            "Escribiendo", visible=False, color="#888888", size=12, font_family="Space Grotesk"
        )
        spinner = ft.ProgressRing(
            width=16, height=16, stroke_width=2, visible=False, color=VERDE_YEREMISB_CLARO
        )
        fila = ft.Row(
            alignment=ft.MainAxisAlignment.START,
            controls=[
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.Row(
                                spacing=8,
                                controls=[spinner, label, puntos],
                                alignment=ft.MainAxisAlignment.START,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            ),
                            md,
                        ],
                        spacing=8,
                    ),
                    bgcolor=COLOR_IA_BG,
                    padding=14,
                    border_radius=ft.border_radius.BorderRadius(14, 14, 4, 14),
                    max_width=self._ancho_burbuja(),
                )
            ],
        )
        self.mensajes.controls.append(fila)
        self._actualizar_mensajes()
        return fila, md, puntos, label, spinner

    def _burbuja(self, rol, texto, imagen_path=None):
        es_usuario = rol == "usuario"
        contenido = []
        src = self._imagen_src(imagen_path)
        if src:
            contenido.append(
                ft.Image(
                    src=src,
                    width=200,
                    height=200,
                    fit=ft.BoxFit.COVER,
                    border_radius=ft.border_radius.BorderRadius(10, 10, 10, 10),
                )
            )
        if texto:
            if es_usuario:
                contenido.append(
                    ft.Text(
                        texto,
                        selectable=True,
                        color="#ffffff",
                        font_family="Space Grotesk",
                        size=14,
                    )
                )
            else:
                contenido.append(self._markdown_ia(texto))
        if es_usuario and not texto and imagen_path and not src:
            contenido.append(
                ft.Row(
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.ATTACH_FILE, color=VERDE_YEREMISB_CLARO, size=18),
                        ft.Text(
                            self._etiqueta_adjunto(imagen_path),
                            color="#ffffff",
                            font_family="Space Grotesk",
                            size=13,
                        ),
                    ],
                )
            )
        return ft.Row(
            alignment=ft.MainAxisAlignment.END if es_usuario else ft.MainAxisAlignment.START,
            controls=[
                ft.Container(
                    content=ft.Column(controls=contenido, spacing=8),
                    bgcolor=COLOR_USUARIO_BG if es_usuario else COLOR_IA_BG,
                    padding=14,
                    border_radius=ft.border_radius.BorderRadius(
                        14, 14,
                        14 if es_usuario else 4,
                        4 if es_usuario else 14,
                    ),
                    max_width=self._ancho_burbuja(),
                )
            ],
        )

    def _actualizar_mensajes(self):
        try:
            self.mensajes.update()
        except Exception:
            self.page.update()

    def _actualizar_entrada(self):
        for ctrl in (self.campo, self.btn_enviar, self.btn_adjuntar, self.cargando, self.chip_imagen, self.texto_chip):
            try:
                ctrl.update()
            except Exception:
                pass
        if getattr(self, "chip_row", None) is not None and getattr(self.chip_row, "current", None) is not None:
            try:
                self.chip_row.current.update()
            except Exception:
                pass

    def _agregar_mensaje(self, rol, texto, imagen_path=None, guardar_db=True):
        self.mensajes.controls.append(self._burbuja(rol, texto, imagen_path))
        self._actualizar_mensajes()
        if guardar_db and self.chat_activo:
            path_para_db = self._valor_db_adjunto(imagen_path)
            guardar_mensaje(self.chat_activo, rol, texto, path_para_db)
            # Título automático: al primer mensaje de texto en un chat nuevo,
            # BAST AI renombra la conversación a partir de ese mensaje.
            if (
                rol == "usuario"
                and obtener_titulo_chat(self.chat_activo) == "Nueva conversación"
                and _es_primer_mensaje_usuario(self.chat_activo)
            ):
                actualizar_titulo_chat(self.chat_activo, _titulo_desde_texto(texto))
                self._refrescar_lista_chats()

    async def animar(self):
        try:
            if not self.cargando.visible:
                self.cargando.visible = True
                self.cargando.update()
            while self.esperando:
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            self.cargando.visible = False
            self.cargando.update()

    def _cargar_chat_en_ui(self, chat_id):
        self.chat_activo = chat_id
        self.mensajes.controls.clear()
        self._fila_anteriores = None
        filas = obtener_mensajes_pagina(chat_id, PAGINA_MENSAJES + 1)
        hay_mas = len(filas) > PAGINA_MENSAJES
        if hay_mas:
            filas = filas[-PAGINA_MENSAJES:]
        self._id_mas_antiguo = filas[0][0] if filas else None
        if hay_mas:
            self._agregar_fila_anteriores()
        for _id, rol, texto, imagen_path in filas:
            self.mensajes.controls.append(self._burbuja(rol, texto, imagen_path))
        self.page.update()

    def _agregar_fila_anteriores(self):
        self._fila_anteriores = ft.Row(
            alignment=ft.MainAxisAlignment.CENTER,
            controls=[
                ft.TextButton(
                    "Mostrar mensajes anteriores",
                    icon=ft.Icons.ARROW_UPWARD,
                    on_click=self._mostrar_anteriores,
                    style=ft.ButtonStyle(color=VERDE_YEREMISB_CLARO),
                )
            ],
        )
        self.mensajes.controls.insert(0, self._fila_anteriores)

    def _mostrar_anteriores(self, e):
        if not self.chat_activo or getattr(self, "_id_mas_antiguo", None) is None:
            return
        filas = obtener_mensajes_pagina(self.chat_activo, PAGINA_MENSAJES + 1, antes_de=self._id_mas_antiguo)
        if not filas:
            if self._fila_anteriores is not None and self._fila_anteriores in self.mensajes.controls:
                self.mensajes.controls.remove(self._fila_anteriores)
            self._actualizar_mensajes()
            return
        hay_mas = len(filas) > PAGINA_MENSAJES
        if hay_mas:
            filas = filas[-PAGINA_MENSAJES:]
        self._id_mas_antiguo = filas[0][0]
        if self._fila_anteriores is not None and self._fila_anteriores in self.mensajes.controls:
            self.mensajes.controls.remove(self._fila_anteriores)
        nuevas = [self._burbuja(rol, texto, imagen_path) for _id, rol, texto, imagen_path in filas]
        for i, fila in enumerate(nuevas):
            self.mensajes.controls.insert(i, fila)
        if hay_mas:
            self._agregar_fila_anteriores()
        self._actualizar_mensajes()
        try:
            self.mensajes.scroll_to(index=len(nuevas), duration=0)
        except Exception:
            pass

    def _cerrar_sidebar(self):
        if self.sidebar_visible:
            self.sidebar_visible = False
            if getattr(self, "sidebar_container", None) is not None:
                self.sidebar_container.visible = False
            if getattr(self, "sidebar_scrim", None) is not None:
                self.sidebar_scrim.visible = False

    def _seleccionar_chat(self, e, chat_id, titulo):
        self._cargar_chat_en_ui(chat_id)
        self.chip_imagen.visible = False
        if self.chip_row.current is not None:
            self.chip_row.current.visible = False
        self._refrescar_lista_chats()
        self._cerrar_sidebar()
        self.page.update()

    def _crear_nuevo_chat(self, e):
        chat_id = crear_chat()
        self._cargar_chat_en_ui(chat_id)
        self.chip_imagen.visible = False
        if self.chip_row.current is not None:
            self.chip_row.current.visible = False
        self._cerrar_sidebar()
        self._refrescar_lista_chats()
        self.page.update()

    def _eliminar_chat_dialog(self, chat_id, titulo):
        def confirmar(e):
            eliminar_chat(chat_id)
            if self.chat_activo == chat_id:
                chats = listar_chats()
                if chats:
                    self._cargar_chat_en_ui(chats[0][0])
                else:
                    self._crear_nuevo_chat(None)
            self._refrescar_lista_chats()
            self.page.pop_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=NEGRO_YEREMISB,
            title=ft.Text(
                "Eliminar conversación",
                weight=ft.FontWeight.BOLD,
                color=VERDE_YEREMISB_CLARO,
                font_family="Space Grotesk",
            ),
            content=ft.Text(
                f"¿Eliminar '{titulo}'? Esta acción no se puede deshacer.",
                color="#e0e0e0",
                font_family="Space Grotesk",
            ),
            actions=[
                ft.TextButton(
                    "Cancelar",
                    on_click=lambda e: self.page.pop_dialog(),
                    style=ft.ButtonStyle(color="#888888"),
                ),
                ft.TextButton(
                    "Eliminar",
                    on_click=confirmar,
                    style=ft.ButtonStyle(color=ft.Colors.RED_400),
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    def _renombrar_chat_dialog(self, chat_id, titulo_actual):
        campo_titulo = ft.TextField(
            value=titulo_actual,
            label="Nuevo título",
            autofocus=True,
            bgcolor="#121212",
            border={
                ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, VERDE_YEREMISB_CLARO),
                    border_radius=10,
                ),
                ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, VERDE_YEREMISB_CLARO),
                    border_radius=10,
                ),
            },
            color="#ffffff",
            expand=True,
        )

        def guardar(e):
            nuevo = campo_titulo.value.strip() or "Nueva conversación"
            actualizar_titulo_chat(chat_id, nuevo)
            self._refrescar_lista_chats()
            self.page.pop_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=NEGRO_YEREMISB,
            title=ft.Text(
                "Renombrar conversación",
                weight=ft.FontWeight.BOLD,
                color=VERDE_YEREMISB_CLARO,
                font_family="Space Grotesk",
            ),
            content=campo_titulo,
            actions=[
                ft.TextButton(
                    "Cancelar",
                    on_click=lambda e: self.page.pop_dialog(),
                    style=ft.ButtonStyle(color="#888888"),
                ),
                ft.TextButton(
                    "Guardar",
                    on_click=guardar,
                    style=ft.ButtonStyle(color=VERDE_YEREMISB_CLARO),
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    def _refrescar_lista_chats(self):
        filas = []
        chats = listar_chats()
        for chat_id, titulo, fecha in chats:
            es_activo = chat_id == self.chat_activo
            fila_chat = ft.Container(
                content=ft.Row(
                    [
                        ft.Icon(
                            ft.Icons.CHAT if es_activo else ft.Icons.CHAT_BUBBLE_OUTLINE,
                            size=18,
                            color=VERDE_YEREMISB_CLARO if es_activo else "#888888",
                        ),
                        ft.Text(
                            titulo,
                            size=14,
                            weight=ft.FontWeight.BOLD if es_activo else ft.FontWeight.NORMAL,
                            color="#ffffff" if es_activo else "#e0e0e0",
                            font_family="Space Grotesk",
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                        ),
                        ft.Row(
                            [
                                ft.IconButton(
                                    icon=ft.Icons.EDIT,
                                    icon_size=16,
                                    tooltip="Renombrar",
                                    on_click=lambda e, cid=chat_id, t=titulo: self._renombrar_chat_dialog(cid, t),
                                    hover_color="#2d4a2d",
                                ),
                                ft.IconButton(
                                    icon=ft.Icons.DELETE,
                                    icon_size=16,
                                    tooltip="Eliminar",
                                    on_click=lambda e, cid=chat_id, t=titulo: self._eliminar_chat_dialog(cid, t),
                                    hover_color="#4a1a1a",
                                ),
                            ],
                            spacing=0,
                        ),
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                bgcolor=VERDE_YEREMISB_CLARO if es_activo else "#1a1a1a",
                border_radius=8,
                padding=ft.Padding.only(left=12, right=8, top=8, bottom=8),
                on_click=lambda e, cid=chat_id, t=titulo: self._seleccionar_chat(e, cid, t),
                ink=True,
            )
            filas.append(fila_chat)
        # Asignar lista nueva (no mutar in-place): Flet 1.1.4 no siempre
        # refleja clear()/append() sobre un contenedor ya montado.
        self.lista_chats.controls = filas
        try:
            self.lista_chats.update()
        except Exception:
            self.page.update()

    @staticmethod
    def _delta_desde_linea_sse(linea):
        if not linea.startswith("data:"):
            return ""
        payload = linea[5:].strip()
        if payload == "[DONE]":
            return None
        try:
            trozo = json.loads(payload)
            return trozo["choices"][0].get("delta", {}).get("content") or ""
        except Exception:
            return ""

    def _producir_stream(self, peticion, loop, cola):
        def emitir(valor):
            loop.call_soon_threadsafe(cola.put_nowait, valor)

        try:
            datos = json.dumps({**peticion, "stream": True}).encode("utf-8")
            req = urllib.request.Request(
                URL_NVIDIA,
                data=datos,
                headers={**headers, "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                for linea in resp:
                    delta = self._delta_desde_linea_sse(linea.decode("utf-8", errors="replace").strip())
                    if delta is None:
                        break
                    if delta:
                        emitir(delta)
        except urllib.error.HTTPError as ex:
            detalle = ex.read().decode("utf-8", errors="replace")[:200]
            emitir(Exception(f"HTTP {ex.code}: {detalle}"))
        except Exception as ex:
            emitir(ex)
        finally:
            emitir(None)

    async def _stream_no_web(self, peticion):
        cola = asyncio.Queue()
        loop = asyncio.get_running_loop()
        tarea = asyncio.create_task(asyncio.to_thread(self._producir_stream, peticion, loop, cola))
        try:
            while True:
                delta = await cola.get()
                if delta is None:
                    break
                if isinstance(delta, Exception):
                    raise delta
                yield delta
        finally:
            if not tarea.done():
                tarea.cancel()

    async def _stream_web(self, peticion):
        from pyodide.http import pyfetch

        resp = await pyfetch(
            URL_PROXY_WEB,
            method="POST",
            headers=_headers_web(),
            body=json.dumps({**peticion, "stream": True}),
        )
        if resp.status >= 400:
            cuerpo = await resp.bytes()
            raise Exception(f"HTTP {resp.status}: {cuerpo.decode('utf-8', errors='replace')[:200]}")

        # En pyodide/WASM, resp.body.getReader() no funciona de forma fiable.
        # Leemos el cuerpo completo y parseamos las líneas SSE nosotros mismos.
        cuerpo = await resp.bytes()
        texto = cuerpo.decode("utf-8", errors="replace")

        for linea in texto.split("\n"):
            linea = linea.strip()
            delta = self._delta_desde_linea_sse(linea)
            if delta is None:
                return
            if delta:
                yield delta

    async def _responder_streaming(self, generador):
        fila_vacia, md_ia, puntos, label, spinner = self._burbuja_ia_vacia()
        loop = asyncio.get_running_loop()
        acumulado = ""
        ultimo_update = 0.0
        tarea_puntos = None

        async def animar_puntos():
            try:
                puntos.visible = True
                label.visible = True
                spinner.visible = True
                puntos.update()
                label.update()
                spinner.update()
                while True:
                    for n in (1, 2, 3, 2, 1):
                        puntos.value = "●" * n
                        puntos.update()
                        await asyncio.sleep(0.2)
            except asyncio.CancelledError:
                puntos.visible = False
                label.visible = False
                spinner.visible = False
                try:
                    puntos.update()
                    label.update()
                    spinner.update()
                except Exception:
                    pass
                raise

        async def detener_puntos():
            nonlocal tarea_puntos
            if tarea_puntos is None:
                return
            tarea_puntos.cancel()
            try:
                await tarea_puntos
            except asyncio.CancelledError:
                pass
            tarea_puntos = None

        tarea_puntos = asyncio.create_task(animar_puntos())
        try:
            async for delta in generador:
                if tarea_puntos is not None:
                    await detener_puntos()
                acumulado += delta
                # En web, no actualizar la UI durante la acumulación: el proxy
                # devuelve el cuerpo completo de golpe y el efecto de escritura
                # se aplica después. En desktop sí actualizar gradualmente.
                ahora = loop.time()
                if not ES_WEB and ahora - ultimo_update >= 0.15:
                    md_ia.value = self._normalizar_latex(acumulado)
                    md_ia.update()
                    ultimo_update = ahora
        except asyncio.CancelledError:
            tarea_puntos.cancel()
            if fila_vacia in self.mensajes.controls:
                self.mensajes.controls.remove(fila_vacia)
            self._actualizar_mensajes()
            raise
        except Exception:
            tarea_puntos.cancel()
            if not acumulado:
                if fila_vacia in self.mensajes.controls:
                    self.mensajes.controls.remove(fila_vacia)
                self._actualizar_mensajes()
                raise
            md_ia.value = self._normalizar_latex(acumulado)
            md_ia.update()
            if self.chat_activo:
                guardar_mensaje(self.chat_activo, "ia", acumulado)
            return

        # Efecto de escritura cuando el proxy bufferiza todo el texto de golpe:
        # En web (pyodide) llegamos con todo el cuerpo de una vez, así que revelar
        # gradualmente para que se vea como streaming.
        await detener_puntos()
        if ES_WEB and acumulado:
            texto_final = self._normalizar_latex(acumulado)
            md_ia.value = ""
            md_ia.update()
            paso = max(1, len(texto_final) // 40)  # ~40 frames
            revelado = 0
            while revelado < len(texto_final):
                revelado = min(revelado + paso, len(texto_final))
                md_ia.value = texto_final[:revelado]
                md_ia.update()
                await asyncio.sleep(0.025)
        elif acumulado:
            md_ia.value = self._normalizar_latex(acumulado)
            md_ia.update()
        if self.chat_activo:
            guardar_mensaje(self.chat_activo, "ia", acumulado)

    async def al_enviar(self, e):
        if not _obtener_clave():
            self._agregar_mensaje_sistema(
                "Sin clave NVIDIA: toca el engranaje de arriba (Configuración), pega tu clave y recién ahí manda tu mensaje.",
                color="#ffb84d",
            )
            return
        if not self.chat_activo:
            self._crear_nuevo_chat(e)
        prompt = self.campo.value or ""
        if not prompt and not self.imagen_seleccionada:
            return
        if self.imagen_seleccionada and isinstance(self.imagen_seleccionada, dict):
            ext_adj = self._ext_adjunto(self.imagen_seleccionada)
            if ext_adj not in EXTS_IMAGEN and ext_adj not in EXTS_TEXTO and ext_adj not in EXTS_OFICINA and ext_adj not in EXTS_PDF:
                self._agregar_mensaje_sistema(
                    "Ese formato no lo puedo leer. Manda una imagen, archivo de texto/código, documento de Office (Word, PowerPoint, Excel) o PDF.",
                    color="#ff6b6b",
                )
                return

        ruta_imagen = self.imagen_seleccionada
        path_para_db = self._valor_db_adjunto(ruta_imagen)
        self._agregar_mensaje("usuario", prompt, ruta_imagen)
        self.campo.value = ""
        self.imagen_seleccionada = None
        if self.chip_row.current is not None:
            self.chip_row.current.visible = False
        self._actualizar_entrada()

        self.esperando = True
        self.campo.disabled = True
        self.btn_enviar.disabled = True
        self.btn_adjuntar.disabled = True
        self.cargando.visible = True
        self._actualizar_entrada()
        self.anim_task = asyncio.create_task(self.animar())

        rol_api = {"usuario": "user", "ia": "assistant"}
        historial_db = obtener_historial_reciente(self.chat_activo, MAX_HISTORIAL_API)
        contenido_api = []
        contenido_api.append({
            "role": "system",
            "content": "Eres BAST AI, un asistente de IA creado por YeremiSB. Cuando te pregunten quién eres o cómo te llamas, responde que eres BAST AI. Responde en español con formato Markdown. Para fórmulas matemáticas usa LaTeX: $...$ en línea y $$...$$ en bloque. Si te envían una imagen, descríbela; si te envían un archivo de texto o código, úsalo como contexto para responder.",
        })
        for rol, texto, imagen_path in historial_db:
            rol_map = rol_api.get(rol, rol)
            partes = self._partes_desde_db(imagen_path)
            if partes:
                contenido_api.append({
                    "role": rol_map,
                    "content": [{"type": "text", "text": texto or ""}] + partes,
                })
            else:
                contenido_api.append({
                    "role": rol_map,
                    "content": texto or "",
                })

        contenido_nuevo = []
        if prompt:
            contenido_nuevo.append({"type": "text", "text": prompt})
        if ruta_imagen:
            contenido_nuevo.extend(self._partes_adjunto_api(ruta_imagen))
        contenido_api.append({"role": "user", "content": contenido_nuevo})

        peticion = {
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "messages": contenido_api,
            "max_tokens": 2048,
        }

        try:
            if ES_WEB:
                try:
                    await self._responder_streaming(self._stream_web(peticion))
                except Exception:
                    from pyodide.http import pyfetch
                    resp = await pyfetch(
                        URL_PROXY_WEB,
                        method="POST",
                        headers=_headers_web(),
                        body=json.dumps(peticion),
                    )
                    cuerpo = await resp.bytes()
                    if resp.status >= 400:
                        raise Exception(f"HTTP {resp.status}: {cuerpo.decode('utf-8', errors='replace')[:200]}")
                    data = json.loads(cuerpo.decode("utf-8"))["choices"][0]["message"]["content"]
                    self._agregar_mensaje("ia", data, guardar_db=True)
            else:
                await self._responder_streaming(self._stream_no_web(peticion))

        except (KeyError, IndexError, json.JSONDecodeError) as ex:
            self._agregar_mensaje_sistema(f"Error procesando respuesta: {ex}", color="#ff6b6b")
        except Exception as ex:
            self._agregar_mensaje_sistema(f"Error de conexión: {ex}", color="#ff6b6b")
        finally:
            self.esperando = False
            self.cargando.visible = False
            self.campo.disabled = False
            self.btn_enviar.disabled = False
            self.btn_adjuntar.disabled = False
            if self.anim_task:
                self.anim_task.cancel()
                try:
                    await self.anim_task
                except asyncio.CancelledError:
                    pass
            self._actualizar_entrada()

    def _abrir_config(self, e):
        campo_clave = ft.TextField(
            value=_obtener_clave(),
            hint_text="nvapi-...",
            password=True,
            can_reveal_password=True,
            autofocus=True,
            bgcolor="#121212",
            border={
                ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, VERDE_YEREMISB_CLARO),
                    border_radius=10,
                ),
                ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, VERDE_YEREMISB_CLARO),
                    border_radius=10,
                ),
            },
            color="#ffffff",
            expand=True,
        )

        async def guardar(ev):
            global _clave_en_uso
            clave = (campo_clave.value or "").strip()
            _guardar_clave(clave)
            verificada = None
            if ES_WEB and _prefs is not None:
                try:
                    ok_set = await _prefs.set("nvidia_key", clave)
                    leida = await _prefs.get("nvidia_key")
                    verificada = bool(ok_set) and (leida == clave or (not clave and not leida))
                except Exception:
                    verificada = False
                await _descargar_prefs_pendientes()
            if not clave:
                _clave_en_uso = None
                _obtener_clave()
            self.page.pop_dialog()
            if clave:
                msg = "Clave NVIDIA guardada en este dispositivo."
                if ES_WEB:
                    msg += " Verificada al releerla." if verificada else " OJO: no se pudo verificar la escritura."
                self._agregar_mensaje_sistema(msg)
            else:
                self._agregar_mensaje_sistema(
                    "Clave borrada; se usará NVIDIA_API_KEY si está configurada."
                )

        # Cuenta opcional (Google + Supabase): solo si hay credenciales en el codigo.
        controles_extra = []
        if _supabase_ok():
            controles_extra.append(
                ft.Text(
                    "Cuenta (opcional): sincroniza tus chats entre dispositivos. "
                    "Tu clave de NVIDIA nunca sube a la nube.",
                    size=13,
                    color="#e0e0e0",
                    font_family="Space Grotesk",
                )
            )
            if _sesion_token():
                controles_extra.append(
                    ft.Text(
                        f"Sesión activa: {_email_sesion() or 'cuenta'}",
                        size=13,
                        color=VERDE_YEREMISB_CLARO,
                        font_family="Space Grotesk",
                    )
                )
                controles_extra.append(
                    ft.TextButton(
                        "Sincronizar ahora",
                        icon=ft.Icons.SYNC,
                        on_click=self._sincronizar_ahora,
                        style=ft.ButtonStyle(color=VERDE_YEREMISB_CLARO),
                    )
                )
                controles_extra.append(
                    ft.TextButton(
                        "Cerrar sesión",
                        icon=ft.Icons.LOGOUT,
                        on_click=self._cerrar_sesion_bast,
                        style=ft.ButtonStyle(color="#888888"),
                    )
                )
            else:
                controles_extra.append(
                    ft.TextButton(
                        "Iniciar sesión con Google",
                        icon=ft.Icons.LOGIN,
                        on_click=self._iniciar_sesion_google,
                        style=ft.ButtonStyle(color=VERDE_YEREMISB_CLARO),
                    )
                )

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=NEGRO_YEREMISB,
            title=ft.Text(
                "Configuración",
                weight=ft.FontWeight.BOLD,
                color=VERDE_YEREMISB_CLARO,
                font_family="Space Grotesk",
            ),
            content=ft.Column(
                [
                    ft.Text(
                        "Tu clave de NVIDIA. Se guarda solo en este dispositivo y nunca se comparte.",
                        size=13,
                        color="#e0e0e0",
                        font_family="Space Grotesk",
                    ),
                    campo_clave,
                    ft.TextButton(
                        "¿Cómo saco mi clave?",
                        icon=ft.Icons.HELP_OUTLINE,
                        on_click=self._mostrar_ayuda_clave,
                        style=ft.ButtonStyle(color=VERDE_YEREMISB_CLARO),
                    ),
                    *controles_extra,
                ],
                tight=True,
                spacing=10,
            ),
            actions=[
                ft.TextButton(
                    "Cancelar",
                    on_click=lambda ev: self.page.pop_dialog(),
                    style=ft.ButtonStyle(color="#888888"),
                ),
                ft.TextButton(
                    "Guardar",
                    on_click=guardar,
                    style=ft.ButtonStyle(color=VERDE_YEREMISB_CLARO),
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    async def _iniciar_sesion_google(self, e):
        if self.url_launcher is None:
            self.url_launcher = ft.UrlLauncher()
            self.page.services.append(self.url_launcher)
            self.page.update()
        base = SUPABASE_URL.rstrip("/")
        destino = "https://ai.yeremisb.com/auth-callback.html"
        url = (
            f"{base}/auth/v1/authorize?provider=google"
            f"&redirect_to={urllib.request.quote(destino, safe='')}"
        )
        try:
            await self.url_launcher.launch_url(url)
            self._agregar_mensaje_sistema(
                "Se abrió Google en tu navegador. Al terminar el acceso, "
                "vuelve aquí y recarga la app: entrarás con tu cuenta."
            )
        except Exception as ex:
            self._agregar_mensaje_sistema(f"No se pudo abrir Google: {ex}", color="#ff6b6b")

    def _sincronizar_ahora(self, e):
        ok = _sincronizar_chats()
        self.page.pop_dialog()
        self._agregar_mensaje_sistema(
            "Chats sincronizados con tu cuenta." if ok
            else "No se pudo sincronizar (revisa tu conexión y vuelve a intentarlo)."
        )
        self._refrescar_lista_chats()

    def _cerrar_sesion_bast(self, e):
        _limpiar_sesion()
        self.page.pop_dialog()
        self._agregar_mensaje_sistema(
            "Sesión cerrada. Tus chats locales se quedan en este dispositivo."
        )

    def _mostrar_ayuda_clave(self, e):
        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=NEGRO_YEREMISB,
            title=ft.Text(
                "Obtener tu clave NVIDIA",
                weight=ft.FontWeight.BOLD,
                color=VERDE_YEREMISB_CLARO,
                font_family="Space Grotesk",
            ),
            content=ft.Text(
                "1. Entra a build.nvidia.com e inicia sesión o crea una cuenta gratis.\n\n"
                "2. Abre tu perfil (arriba a la derecha) y entra a \"API Keys\".\n\n"
                "3. Pulsa \"Generate API Key\", ponle un nombre y confírmalo.\n\n"
                "4. Copia la clave generada (empieza con nvapi-) y pégala en Configuración.\n\n"
                "No la compartas con nadie: es tu clave personal y consume tu cuota.",
                size=13,
                color="#e0e0e0",
                font_family="Space Grotesk",
                selectable=True,
            ),
            actions=[
                ft.TextButton(
                    "Ir a build.nvidia.com",
                    icon=ft.Icons.OPEN_IN_NEW,
                    on_click=self._abrir_build_nvidia,
                    style=ft.ButtonStyle(color=VERDE_YEREMISB_CLARO),
                ),
                ft.TextButton(
                    "Cerrar",
                    on_click=lambda ev: self.page.pop_dialog(),
                    style=ft.ButtonStyle(color="#888888"),
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    async def _abrir_build_nvidia(self, e):
        if self.url_launcher is None:
            self.url_launcher = ft.UrlLauncher()
            self.page.services.append(self.url_launcher)
            self.page.update()
        try:
            await self.url_launcher.launch_url("https://build.nvidia.com/")
        except Exception as ex:
            self._agregar_mensaje_sistema(f"No se pudo abrir el navegador: {ex}", color="#ff6b6b")

    def _toggle_sidebar(self, e):
        self.sidebar_visible = not self.sidebar_visible
        self.sidebar_container.visible = self.sidebar_visible
        if getattr(self, "sidebar_scrim", None) is not None:
            self.sidebar_scrim.visible = self.sidebar_visible
        # OJO orden de parches: primero se envía la visibilidad SOLA.
        # Si el refresco (lista_chats.update()) sale en el mismo paquete que
        # el visible=True, el cliente lo procesa aún invisible y descarta
        # los hijos nuevos para siempre (el servidor cree que sincronizó).
        self.page.update()
        if self.sidebar_visible:
            try:
                self._refrescar_lista_chats()
            except Exception:
                pass
        self.page.update()

    def _sidebar(self):
        self.lbl_chats = ft.Text("Chats", size=16, weight=ft.FontWeight.BOLD, color="#ffffff", font_family="Space Grotesk")
        self.sidebar_container = ft.Container(
            content=ft.Column(
                [
                    ft.Container(
                        content=ft.Row(
                            [
                                ft.Icon(ft.Icons.AUTO_AWESOME, color=VERDE_YEREMISB_CLARO, size=20),
                                ft.Text(
                                    "BAST AI",
                                    size=18,
                                    weight=ft.FontWeight.BOLD,
                                    color=VERDE_YEREMISB_CLARO,
                                    font_family="Space Grotesk",
                                ),
                            ],
                            spacing=8,
                        ),
                        padding=ft.Padding.only(left=16, right=8, top=16, bottom=16),
                    ),
                    ft.Container(
                        content=ft.Row(
                            [
                                self.btn_nuevo_chat,
                                self.lbl_chats,
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                        padding=ft.Padding.only(left=16, right=16, bottom=8),
                    ),
                    ft.Container(
                        content=self.lista_chats,
                        padding=ft.Padding.only(left=8, right=8, bottom=8),
                    ),
                ],
                spacing=0,
                scroll=ft.ScrollMode.AUTO,
            ),
            width=280,
            bgcolor="#121212",
            visible=self.sidebar_visible,
            left=0,
            top=0,
            bottom=0,
        )
        return self.sidebar_container

    def _tras_cargar_prefs(self):
        """Tras cargar SharedPreferences: refresca en la UI los chats restaurados."""
        try:
            chats = listar_chats()
            if chats:
                self._cargar_chat_en_ui(chats[0][0])
            self._refrescar_lista_chats()
        except Exception:
            pass

    async def main(self, page: ft.Page):
        global _prefs, _prefs_diag
        self.page = page
        page.title = "BAST AI - Asistente de IA"
        page.bgcolor = NEGRO_YEREMISB
        page.padding = 0
        if ES_WEB:
            fuente_sg = "fonts/SpaceGrotesk.ttf"
        else:
            ruta_local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts", "SpaceGrotesk.ttf")
            fuente_sg = ruta_local if os.path.exists(ruta_local) else "https://fonts.gstatic.com/s/spacegrotesk/v22/V8mQoQDjQSkFtoMM3T6r8E7mF71Q-gOoraIAEj7oUUsj.ttf"
        page.fonts = {"Space Grotesk": fuente_sg}
        page.theme = ft.Theme(font_family="Space Grotesk")

        if ES_WEB:
            try:
                _prefs = ft.SharedPreferences()
                page.services.append(_prefs)
            except Exception as ex:
                _prefs = None
                _prefs_diag = f"servicio ERROR: {ex!r}"
            if _prefs is not None:
                try:
                    page.update()
                except Exception:
                    pass
                await _cargar_prefs_iniciales()
                await _descargar_prefs_pendientes()
                # Con cuenta activa: sincronizar chats en segundo plano lógico
                # (si falla, la app sigue en modo local sin efecto visible).
                if _sesion_token():
                    try:
                        _sincronizar_chats()
                    except Exception:
                        pass

        _obtener_clave()

        page.appbar = ft.AppBar(
            leading=ft.IconButton(
                icon=ft.Icons.MENU,
                icon_color=VERDE_YEREMISB_CLARO,
                tooltip="Menú",
                on_click=self._toggle_sidebar,
            ),
            leading_width=44,
            title=ft.Image(
                src="logo.png",
                width=34,
                height=34,
                fit=ft.BoxFit.COVER,
                border_radius=8,
            ),
            center_title=False,
            bgcolor=NEGRO_YEREMISB,
            elevation=0,
            actions=[
                ft.IconButton(
                    icon=ft.Icons.SETTINGS,
                    icon_color=VERDE_YEREMISB_CLARO,
                    tooltip="Configuración",
                    on_click=self._abrir_config,
                ),
            ],
        )

        barra_entrada = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [self.chip_imagen],
                        alignment=ft.MainAxisAlignment.START,
                        visible=False,
                        ref=self.chip_row,
                    ),
                    ft.Row(
                        [
                            ft.Container(content=self.campo, expand=True),
                            self.cargando,
                            self.btn_adjuntar,
                            self.btn_enviar,
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=6,
                    ),
                ],
                spacing=6,
            ),
            padding=ft.Padding.only(left=12, right=12, bottom=12, top=8),
            bgcolor=NEGRO_YEREMISB,
        )

        contenido_principal = ft.Container(
            content=ft.Column(
                expand=True,
                spacing=0,
                controls=[
                    ft.Container(
                        content=self.mensajes,
                        expand=True,
                        bgcolor=NEGRO_YEREMISB,
                    ),
                    barra_entrada,
                ],
            ),
            expand=True,
        )

        sidebar = self._sidebar()
        self.sidebar_scrim = ft.Container(
            expand=True,
            bgcolor="#88000000",
            visible=self.sidebar_visible,
            on_click=self._toggle_sidebar,
        )

        page.add(
            ft.Stack(
                [
                    contenido_principal,
                    self.sidebar_scrim,
                    sidebar,
                ],
                expand=True,
            )
        )

        chats = listar_chats()
        if chats:
            self._cargar_chat_en_ui(chats[0][0])
        else:
            self._crear_nuevo_chat(None)
        self._refrescar_lista_chats()


window = App()
ft.run(window.main)