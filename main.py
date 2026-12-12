import flet as ft
import json
import os
import requests as rq

api_key = os.environ.get("NVIDIA_API_KEY")
if not api_key:
    raise RuntimeError("Falta la variable de entorno NVIDIA_API_KEY")

headers = {
    "Authorization": f"Bearer {api_key}",
    "Accept": "application/json",
}


class App:
    def __init__(self):
        self.campo = ft.TextField(label="Prompt", hint_text="Escribe tu mensaje...", expand=True)
        self.respuesta = ft.Text(value="", selectable=True)

    def al_enviar(self, e):
        prompt = self.campo.value
        if not prompt:
            return

        peticion = {
            "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 2048,
        }

        try:
            resp = rq.post(
                "https://integrate.api.nvidia.com/v1/chat/completions",
                json=peticion,
                headers=headers,
            )
            resp.raise_for_status()
            data = resp.json()["choices"][0]["message"]["content"]
            self.respuesta.value = data
        except rq.RequestException as ex:
            self.respuesta.value = f"Error en la petición: {ex}"
        except (KeyError, IndexError, json.JSONDecodeError) as ex:
            self.respuesta.value = f"Error procesando respuesta: {ex}"

        self.page.update()

    def main(self, page: ft.Page):
        self.page = page
        page.title = "Consulta IA"
        page.add(
            ft.Text("BAST AI",size=40 ),
            self.respuesta,
            ft.Row([self.campo, ft.Button("Enviar", on_click=self.al_enviar)]),
        )


window = App()
ft.run(window.main)