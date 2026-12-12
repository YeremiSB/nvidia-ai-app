import flet as ft
import os
import requests as rq

api_key = os.environ.get("NVIDIA_API_KEY")
if not api_key:
    raise RuntimeError("Falta la variable de entorno NVIDIA_API_KEY")

peticion = {
  "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
  "messages": [{"role":"user",
                "content": "Hello!, give me a poem about flowers"}],
  "max_tokens": 2048,
}
headers = {"Authorization": f"Bearer {api_key}",
    "Accept": "application/json",}
try:
    resp = rq.post("https://integrate.api.nvidia.com/v1/chat/completions",json = peticion, headers = headers)
    resp.raise_for_status() 
    data = resp.json()["choices"][0]["message"]["content"]
except rq.RequestException as e:
    print(f"Error en la petición: {e}")

class App:
    def __init__(self):
        pass
    def main(self, page: ft.Page):
        contenido = [ft.Text("Hello from Flet!"), ft.Text(data)]
        page.add(*contenido)
        
window = App()
ft.run(window.main)