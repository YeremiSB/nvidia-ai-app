import flet as ft
import json
import os
import base64
import sqlite3
import uuid
import requests as rq
import asyncio
import re
from datetime import datetime

api_key = os.environ.get("NVIDIA_API_KEY")

headers = {
    "Authorization": f"Bearer {api_key}" if api_key else "",
    "Accept": "application/json",
}

NEGRO_YEREMISB = "#0a0e0a"
VERDE_YEREMISB_CLARO = "#43d17a"
COLOR_USUARIO_BG = "#162316"
COLOR_IA_BG = "#111511"
ANCHO_MAX_BURBUJA = 640
MAX_HISTORIAL_API = 10
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bast_ai.db")


def init_db():
    conn = sqlite3.connect(DB_PATH)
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
    conn.commit()
    conn.close()


def crear_chat(titulo="Nueva conversación"):
    chat_id = str(uuid.uuid4())
    ahora = datetime.now().isoformat()
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO chats (id, titulo, fecha_actualizacion) VALUES (?, ?, ?)",
        (chat_id, titulo, ahora),
    )
    conn.commit()
    conn.close()
    return chat_id


def listar_chats():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT id, titulo, fecha_actualizacion FROM chats ORDER BY fecha_actualizacion DESC"
    )
    filas = cur.fetchall()
    conn.close()
    return filas


def obtener_mensajes_chat(chat_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT rol, texto, imagen_path FROM mensajes WHERE chat_id = ? ORDER BY id ASC",
        (chat_id,),
    )
    filas = cur.fetchall()
    conn.close()
    return filas


def obtener_historial_reciente(chat_id, limite=MAX_HISTORIAL_API):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT rol, texto, imagen_path FROM mensajes WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
        (chat_id, limite),
    )
    filas = cur.fetchall()
    conn.close()
    return list(reversed(filas))


def guardar_mensaje(chat_id, rol, texto, imagen_path=None):
    conn = sqlite3.connect(DB_PATH)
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
    conn.close()


def eliminar_chat(chat_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("DELETE FROM mensajes WHERE chat_id = ?", (chat_id,))
    cur.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
    conn.commit()
    conn.close()


def actualizar_titulo_chat(chat_id, nuevo_titulo):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("UPDATE chats SET titulo = ? WHERE id = ?", (nuevo_titulo, chat_id))
    conn.commit()
    conn.close()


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
        self.btn_adjuntar = ft.IconButton(
            icon=ft.Icons.IMAGE,
            icon_color=VERDE_YEREMISB_CLARO,
            tooltip="Adjuntar imagen",
            on_click=self._abrir_selector_imagen,
            hover_color="#2d4a2d",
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

        self.lista_chats = ft.ListView(
            expand=True,
            spacing=4,
            padding=8,
        )
        self.btn_nuevo_chat = ft.IconButton(
            icon=ft.Icons.ADD,
            icon_color=VERDE_YEREMISB_CLARO,
            tooltip="Nuevo chat",
            on_click=self._crear_nuevo_chat,
            hover_color="#2d4a2d",
        )

    def _imagen_a_base64(self, imagen):
        try:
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
            return f"data:{mime};base64,{datos}"
        except Exception as ex:
            print(f"Error convirtiendo imagen: {ex}")
            return ""

    async def _abrir_selector_imagen(self, e):
        if self.file_picker is None:
            self.file_picker = ft.FilePicker()
            self.page.services.append(self.file_picker)
            self.page.update()
        try:
            archivos = await self.file_picker.pick_files(
                dialog_title="Selecciona una imagen",
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=["jpg", "jpeg", "png", "webp"],
                with_data=True,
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
        self.page.update()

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
        self.page.update()

    def _imagen_src(self, imagen):
        if isinstance(imagen, dict):
            if imagen.get("bytes"):
                datos = base64.b64encode(imagen["bytes"]).decode("utf-8")
                ext = os.path.splitext(imagen.get("name", "img"))[1].lower()
                mime = {
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".png": "image/png",
                    ".webp": "image/webp",
                }.get(ext, "image/jpeg")
                return f"data:{mime};base64,{datos}"
            return imagen.get("path", "")
        return imagen or ""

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
                ancho = self._ancho_burbuja()
                estilo = ft.TextStyle(color="#ffffff", font_family="Space Grotesk", size=14)
                contenido.append(
                    ft.Markdown(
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

    def _agregar_mensaje(self, rol, texto, imagen_path=None, guardar_db=True):
        self.mensajes.controls.append(self._burbuja(rol, texto, imagen_path))
        self.page.update()
        if guardar_db and self.chat_activo:
            path_para_db = imagen_path.get("path") if isinstance(imagen_path, dict) else imagen_path
            guardar_mensaje(self.chat_activo, rol, texto, path_para_db)

    async def animar(self):
        try:
            while self.esperando:
                self.cargando.visible = True
                self.cargando.value = None
                self.page.update()
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            self.cargando.visible = False
            self.page.update()

    def _cargar_chat_en_ui(self, chat_id):
        self.chat_activo = chat_id
        self.mensajes.controls.clear()
        filas = obtener_mensajes_chat(chat_id)
        for rol, texto, imagen_path in filas:
            self.mensajes.controls.append(self._burbuja(rol, texto, imagen_path))
        self.page.update()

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
        self._refrescar_lista_chats()
        self.chip_imagen.visible = False
        if self.chip_row.current is not None:
            self.chip_row.current.visible = False
        self._cerrar_sidebar()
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
            border_color=VERDE_YEREMISB_CLARO,
            focused_border_color=VERDE_YEREMISB_CLARO,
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
        self.lista_chats.controls.clear()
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
            self.lista_chats.controls.append(fila_chat)
        self.page.update()

    async def al_enviar(self, e):
        if not api_key:
            self._agregar_mensaje_sistema(
                "Falta NVIDIA_API_KEY. Configura la variable de entorno y reinicia.",
                color="#ff6b6b",
            )
            return
        if not self.chat_activo:
            self._crear_nuevo_chat(e)
        prompt = self.campo.value or ""
        if not prompt and not self.imagen_seleccionada:
            return

        ruta_imagen = self.imagen_seleccionada
        path_para_db = ruta_imagen.get("path") if isinstance(ruta_imagen, dict) else ruta_imagen
        self._agregar_mensaje("usuario", prompt, ruta_imagen)
        self.campo.value = ""
        self.imagen_seleccionada = None
        if self.chip_row.current is not None:
            self.chip_row.current.visible = False
        self.page.update()

        self.esperando = True
        self.campo.disabled = True
        self.btn_enviar.disabled = True
        self.btn_adjuntar.disabled = True
        self.cargando.visible = True
        self.page.update()
        self.anim_task = asyncio.create_task(self.animar())

        rol_api = {"usuario": "user", "ia": "assistant"}
        historial_db = obtener_historial_reciente(self.chat_activo, MAX_HISTORIAL_API)
        contenido_api = []
        contenido_api.append({
            "role": "system",
            "content": "Responde en español con formato Markdown. Para fórmulas matemáticas usa LaTeX: $...$ en línea y $$...$$ en bloque. Si te envían una imagen, describe lo que ves.",
        })
        for rol, texto, imagen_path in historial_db:
            rol_map = rol_api.get(rol, rol)
            if imagen_path:
                contenido_api.append({
                    "role": rol_map,
                    "content": [
                        {"type": "text", "text": texto or ""},
                        {"type": "image_url", "image_url": {"url": self._imagen_a_base64(imagen_path)}},
                    ],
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
            contenido_nuevo.append({
                "type": "image_url",
                "image_url": {"url": self._imagen_a_base64(ruta_imagen)},
            })
        contenido_api.append({"role": "user", "content": contenido_nuevo})

        peticion = {
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "messages": contenido_api,
            "max_tokens": 2048,
        }

        try:
            resp = await asyncio.to_thread(rq.post,
                "https://integrate.api.nvidia.com/v1/chat/completions",
                json=peticion,
                headers=headers,
                timeout=120
            )
            resp.raise_for_status()
            data = resp.json()["choices"][0]["message"]["content"]
            self._agregar_mensaje("ia", data, guardar_db=True)

        except rq.RequestException as ex:
            detalle = ""
            if hasattr(ex, 'response') and ex.response is not None:
                try:
                    detalle = f" - {ex.response.text[:200]}"
                except Exception:
                    pass
            self._agregar_mensaje_sistema(f"Error de conexión: {ex}{detalle}", color="#ff6b6b")
        except (KeyError, IndexError, json.JSONDecodeError) as ex:
            self._agregar_mensaje_sistema(f"Error procesando respuesta: {ex}", color="#ff6b6b")
        finally:
            self.esperando = False
            self.cargando.visible = False
            self.campo.disabled = False
            self.btn_enviar.disabled = False
            self.btn_adjuntar.disabled = False
            if self.anim_task:
                try:
                    await self.anim_task
                except asyncio.CancelledError:
                    pass
            self.page.update()

    def _toggle_sidebar(self, e):
        self.sidebar_visible = not self.sidebar_visible
        self.sidebar_container.visible = self.sidebar_visible
        if getattr(self, "sidebar_scrim", None) is not None:
            self.sidebar_scrim.visible = self.sidebar_visible
        self.page.update()

    def _sidebar(self):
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
                                ft.Text("Chats", size=16, weight=ft.FontWeight.BOLD, color="#ffffff", font_family="Space Grotesk"),
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                        padding=ft.Padding.only(left=16, right=16, bottom=8),
                    ),
                    self.lista_chats,
                ],
                spacing=0,
            ),
            width=280,
            bgcolor="#121212",
            visible=self.sidebar_visible,
            left=0,
            top=0,
            bottom=0,
        )
        return self.sidebar_container

    def main(self, page: ft.Page):
        self.page = page
        page.title = "BAST AI - Asistente de IA"
        page.bgcolor = NEGRO_YEREMISB
        page.padding = 0
        page.fonts = {
            "Space Grotesk": "https://fonts.gstatic.com/s/spacegrotesk/v22/V8mQoQDjQSkFtoMM3T6r8E7mF71Q-gOoraIAEj7oUUsj.ttf"
        }
        page.theme = ft.Theme(font_family="Space Grotesk")

        page.appbar = ft.AppBar(
            leading=ft.IconButton(
                icon=ft.Icons.MENU,
                icon_color=VERDE_YEREMISB_CLARO,
                tooltip="Menú",
                on_click=self._toggle_sidebar,
            ),
            leading_width=44,
            title=ft.Text(
                "BAST AI",
                size=20,
                weight=ft.FontWeight.BOLD,
                color=VERDE_YEREMISB_CLARO,
                font_family="Space Grotesk",
            ),
            center_title=False,
            bgcolor=NEGRO_YEREMISB,
            elevation=0,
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