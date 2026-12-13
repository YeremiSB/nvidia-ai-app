import flet as ft
import json
import os
import base64
import requests as rq
import asyncio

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


class App:
    def __init__(self):
        self.esperando = False
        self.anim_task = None
        self.historial = []
        self.imagen_seleccionada = None

        self.file_picker = None
        self.campo = ft.TextField(
            label="Prompt",
            hint_text="Escribe tu mensaje...",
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
            label_style=ft.TextStyle(color=VERDE_YEREMISB_CLARO),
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
            width=24,
            height=24,
            stroke_width=3,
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

    async def _abrir_selector_imagen(self, e):
        if self.file_picker is None:
            self.file_picker = ft.FilePicker()
        try:
            archivos = await self.file_picker.pick_files(
                dialog_title="Selecciona una imagen",
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=["jpg", "jpeg", "png", "webp"],
            )
        except Exception as ex:
            self._agregar_mensaje("sistema", f"No se pudo abrir el selector: {ex}")
            return
        if not archivos:
            return
        archivo = archivos[0]
        if not archivo.path or not os.path.exists(archivo.path):
            self._agregar_mensaje("sistema", "No se pudo obtener la ruta de la imagen seleccionada")
            return
        self.imagen_seleccionada = archivo.path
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

    def _burbuja(self, rol, texto, imagen_path=None):
        es_usuario = rol == "usuario"
        contenido = []
        if imagen_path:
            contenido.append(
                ft.Image(
                    src=imagen_path,
                    width=300,
                    height=300,
                    fit=ft.BoxFit.COVER,
                    border_radius=ft.border_radius.BorderRadius(12, 12, 12, 12),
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
                contenido.append(
                    ft.Markdown(
                        texto,
                        selectable=True,
                        extension_set=ft.MarkdownExtensionSet.GITHUB_WEB,
                        code_theme="atom-one-dark",
                    )
                )
        return ft.Row(
            alignment=ft.MainAxisAlignment.END if es_usuario else ft.MainAxisAlignment.START,
            controls=[
                ft.Container(
                    content=ft.Column(controls=contenido, spacing=8),
                    bgcolor=COLOR_USUARIO_BG if es_usuario else COLOR_IA_BG,
                    padding=16,
                    border_radius=ft.border_radius.BorderRadius(
                        16, 16,
                        16 if es_usuario else 4,
                        4 if es_usuario else 16,
                    ),
                    max_width=ANCHO_MAX_BURBUJA,
                )
            ],
        )

    def _agregar_mensaje(self, rol, texto, imagen_path=None):
        self.historial.append((rol, texto, imagen_path))
        self.mensajes.controls.append(self._burbuja(rol, texto, imagen_path))
        self.page.update()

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

    def _imagen_a_base64(self, ruta):
        with open(ruta, "rb") as f:
            datos = f.read()
        ext = os.path.splitext(ruta)[1].lower()
        mime = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
        }.get(ext, "image/jpeg")
        return f"data:{mime};base64,{base64.b64encode(datos).decode()}"

    async def al_enviar(self, e):
        if not api_key:
            self._agregar_mensaje("sistema", "Falta la variable de entorno NVIDIA_API_KEY")
            return
        prompt = self.campo.value or ""
        if not prompt and not self.imagen_seleccionada:
            return

        ruta_imagen = self.imagen_seleccionada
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

        contenido = []
        if prompt:
            contenido.append({"type": "text", "text": prompt})
        if ruta_imagen:
            contenido.append({
                "type": "image_url",
                "image_url": {"url": self._imagen_a_base64(ruta_imagen)},
            })

        peticion = {
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "messages": [
                {"role": "system", "content": "Responde en español de forma clara y concisa. Si te envían una imagen, describe lo que ves."},
                {"role": "user", "content": contenido},
            ],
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
            self._agregar_mensaje("ia", data)

        except rq.RequestException as ex:
            self._agregar_mensaje("sistema", f"Error en la petición: {ex}")
        except (KeyError, IndexError, json.JSONDecodeError) as ex:
            self._agregar_mensaje("sistema", f"Error procesando respuesta: {ex}")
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

    def main(self, page: ft.Page):
        self.page = page
        page.title = "Consulta IA"
        page.bgcolor = NEGRO_YEREMISB
        page.padding = 0
        page.fonts = {
            "Space Grotesk": "https://fonts.gstatic.com/s/spacegrotesk/v22/V8mQoQDjQSkFtoMM3T6r8E7mF71Q-gOoraIAEj7oUUsj.ttf"
        }
        page.theme = ft.Theme(font_family="Space Grotesk")

        page.appbar = ft.AppBar(
            leading=ft.Icon(ft.Icons.AUTO_AWESOME, color=VERDE_YEREMISB_CLARO),
            leading_width=44,
            title=ft.Text(
                "BAST AI",
                size=26,
                weight=ft.FontWeight.BOLD,
                color=VERDE_YEREMISB_CLARO,
                font_family="Space Grotesk",
            ),
            center_title=False,
            bgcolor=NEGRO_YEREMISB,
            elevation=4,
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

        page.add(
            ft.Column(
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
            )
        )
        page.spacing = 0


window = App()
ft.run(window.main)
