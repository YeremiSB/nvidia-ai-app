import flet as ft
import json
import os
import requests as rq
import asyncio

api_key = os.environ.get("NVIDIA_API_KEY")

headers = {
    "Authorization": f"Bearer {api_key}" if api_key else "",
    "Accept": "application/json",
}

# Colores de yeremisb.com
NEGRO_YEREMISB = "#0a0e0a"        # fondo de página y AppBar
VERDE_YEREMISB_CLARO = "#43d17a"  # texto, ícono, ProgressRing y botón enviar

COLOR_USUARIO_BG = "#162316"  # burbuja del usuario (verde muy oscuro)
COLOR_IA_BG = "#111511"       # burbuja de la IA (gris verdoso oscuro)


class App:
    def __init__(self):
        self.esperando = False
        self.anim_task = None
        self.historial = []  # lista de (rol, texto)

        self.campo = ft.TextField(
            label="Prompt",
            hint_text="Escribe tu mensaje...",
            expand=True,
        )
        self.mensajes = ft.ListView(
            expand=True,
            spacing=10,
            auto_scroll=True,
            padding=10,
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
        )

    def _burbuja(self, rol, texto):
        es_usuario = rol == "usuario"
        return ft.Row(
            alignment=ft.MainAxisAlignment.END if es_usuario else ft.MainAxisAlignment.START,
            controls=[
                ft.Container(
                    content=ft.Text(
                        texto,
                        selectable=True,
                        color="#ffffff" if es_usuario else "#e0e0e0",
                        font_family="Space Grotesk",
                    ),
                    bgcolor=COLOR_USUARIO_BG if es_usuario else COLOR_IA_BG,
                    padding=15,
                    border_radius=15,
                )
            ],
        )

    def _agregar_mensaje(self, rol, texto):
        self.historial.append((rol, texto))
        self.mensajes.controls.append(self._burbuja(rol, texto))
        self.page.update()

    async def animar(self):
        try:
            while self.esperando:
                self.cargando.visible = True
                self.cargando.value = None  # modo indeterminado (gira continuamente)
                self.page.update()
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            self.cargando.visible = False
            self.page.update()

    async def al_enviar(self, e):
        if not api_key:
            self._agregar_mensaje("sistema", "Falta la variable de entorno NVIDIA_API_KEY")
            return
        prompt = self.campo.value
        if not prompt or self.esperando:
            return

        # Mostrar mensaje del usuario inmediatamente
        self._agregar_mensaje("usuario", prompt)
        self.campo.value = ""
        self.page.update()

        # Bloquear controles para evitar doble envío
        self.esperando = True
        self.campo.disabled = True
        self.btn_enviar.disabled = True
        self.cargando.visible = True
        self.page.update()
        self.anim_task = asyncio.create_task(self.animar())

        peticion = {
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "messages": [{"role": "user", "content": prompt}],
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
            if self.anim_task:
                try:
                    await self.anim_task
                except asyncio.CancelledError:
                    pass
            self.page.update()

    def main(self, page: ft.Page):
        self.page = page
        page.title = "Consulta IA"
        page.bgcolor = NEGRO_YEREMISB  # fondo de la página
        # Registrar e importar la fuente Space Grotesk desde Google Fonts
        page.fonts = {
            "Space Grotesk": "https://fonts.gstatic.com/s/spacegrotesk/v22/V8mQoQDjQSkFtoMM3T6r8E7mF71Q-gOoraIAEj7oUUsj.ttf"
        }
        page.theme = ft.Theme(font_family="Space Grotesk")

        # Barra superior de app con negro de yeremisb.com
        page.appbar = ft.AppBar(
            leading=ft.Icon(ft.Icons.AUTO_AWESOME, color=VERDE_YEREMISB_CLARO),
            leading_width=40,
            title=ft.Text(
                "BAST AI",
                size=24,
                weight=ft.FontWeight.BOLD,
                color=VERDE_YEREMISB_CLARO,
                font_family="Space Grotesk",
            ),
            center_title=False,
            bgcolor=NEGRO_YEREMISB,
        )

        page.add(
            self.mensajes,
            ft.Row([self.campo, self.cargando, self.btn_enviar]),
        )


window = App()
ft.run(window.main)
