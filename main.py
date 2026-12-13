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


class App:
    def __init__(self):
        self.esperando = False
        self.anim_task = None
        self.campo = ft.TextField(
            label="Prompt",
            hint_text="Escribe tu mensaje...",
            expand=True,
        )
        self.respuesta = ft.Text(value="", selectable=True, font_family="Space Grotesk")
        self.respuesta_container = ft.Column(
            [self.respuesta],
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

    async def animar(self):
        puntos = ["·", "..", "...", ".."]
        i = 0
        try:
            while self.esperando:
                self.respuesta.value = puntos[i % len(puntos)]
                self.page.update()
                i += 1
                await asyncio.sleep(0.35)
        except asyncio.CancelledError:
            pass

    async def al_enviar(self, e):
        if not api_key:
            self.respuesta.value = "Falta la variable de entorno NVIDIA_API_KEY"
            self.page.update()
            return
        prompt = self.campo.value
        if not prompt or self.esperando:
            return

        # Detener animación previa si aún está corriendo
        if self.anim_task and not self.anim_task.done():
            self.anim_task.cancel()
            try:
                await self.anim_task
            except asyncio.CancelledError:
                pass

        self.esperando = True
        self.respuesta.value = "·"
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
            self.respuesta.value = data

        except rq.RequestException as ex:
            self.respuesta.value = f"Error en la petición: {ex}"
        except (KeyError, IndexError, json.JSONDecodeError) as ex:
            self.respuesta.value = f"Error procesando respuesta: {ex}"
        finally:
            self.esperando = False
            if self.anim_task:
                try:
                    await self.anim_task
                except asyncio.CancelledError:
                    pass
            self.page.update()

    def main(self, page: ft.Page):
        self.page = page
        page.title = "Consulta IA"
        # Registrar e importar la fuente Space Grotesk desde Google Fonts
        page.fonts = {
            "Space Grotesk": "https://fonts.gstatic.com/s/spacegrotesk/v22/V8mQoQDjQSkFtoMM3T6r8E7mF71Q-gOoraIAEj7oUUsj.ttf"
        }
        page.theme = ft.Theme(font_family="Space Grotesk")
        page.add(
            ft.Text("BAST AI", size=40, color="#5bd487", font_family="Space Grotesk"),
            self.respuesta_container,
            ft.Row([self.campo, ft.Button("Enviar", on_click=self.al_enviar)]),
        )


window = App()
ft.run(window.main)
