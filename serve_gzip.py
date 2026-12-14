import email.utils
import gzip
import http.server
import os
import sys

PUERTO = int(sys.argv[1]) if len(sys.argv) > 1 else 8001
DIRECTORIO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build", "web")
COMPRIMIBLES = (".js", ".html", ".json", ".css", ".txt", ".map", ".wasm", ".mjs")
_CACHE_GZIP = {}


class Manejador(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=DIRECTORIO, **kwargs)

    def _datos_gzip(self, ruta, st):
        clave = (ruta, st.st_mtime_ns, st.st_size)
        datos = _CACHE_GZIP.get(clave)
        if datos is None:
            with open(ruta, "rb") as f:
                datos = gzip.compress(f.read(), compresslevel=6)
            if len(_CACHE_GZIP) >= 8:
                _CACHE_GZIP.pop(next(iter(_CACHE_GZIP)))
            _CACHE_GZIP[clave] = datos
        return datos

    def _responder_gzip(self, escribir_cuerpo):
        ruta = self.translate_path(self.path.split("?")[0])
        if not os.path.isfile(ruta) or not ruta.lower().endswith(COMPRIMIBLES):
            return False
        if "gzip" not in (self.headers.get("Accept-Encoding") or ""):
            return False
        st = os.stat(ruta)
        cache_control = "no-cache" if ruta.endswith(".html") else "public, max-age=3600"
        ims = self.headers.get("If-Modified-Since")
        if ims:
            try:
                fecha_ims = email.utils.parsedate_to_datetime(ims)
                if fecha_ims is not None and int(st.st_mtime) <= int(fecha_ims.timestamp()):
                    self.send_response(304)
                    self.send_header("Cache-Control", cache_control)
                    self.send_header("Vary", "Accept-Encoding")
                    self.end_headers()
                    return True
            except Exception:
                pass
        datos = self._datos_gzip(ruta, st)
        self.send_response(200)
        self.send_header("Content-Type", self.guess_type(ruta))
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", cache_control)
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Last-Modified", email.utils.formatdate(st.st_mtime, usegmt=True))
        self.end_headers()
        if escribir_cuerpo:
            self.wfile.write(datos)
        return True

    def do_GET(self):
        if not self._responder_gzip(True):
            super().do_GET()

    def do_HEAD(self):
        if not self._responder_gzip(False):
            super().do_HEAD()

    def log_message(self, formato, *args):
        pass


if __name__ == "__main__":
    servidor = http.server.ThreadingHTTPServer(("0.0.0.0", PUERTO), Manejador)
    print(f"Sirviendo {DIRECTORIO} en http://0.0.0.0:{PUERTO} (con gzip)")
    servidor.serve_forever()
