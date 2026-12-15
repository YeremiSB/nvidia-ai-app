// Proxy CORS para la API de NVIDIA desde el navegador.
// La API solo manda Access-Control-Allow-Origin para build.nvidia.com,
// asi que ai.yeremisb.com (Flet WASM) no puede llamarla directo.
// Este worker reenvia el POST tal cual (streaming SSE incluido) y agrega
// los headers CORS para nuestros origenes. La clave viaja en Authorization
// como header normal; el worker no la guarda ni la registra.
const ORIGENES = [
  "https://ai.yeremisb.com",
  "https://ia.yeremisb.com",
  "http://127.0.0.1:8001",
  "http://localhost:8001",
  "http://127.0.0.1:8000",
  "http://localhost:8000",
];
const URL_NVIDIA = "https://integrate.api.nvidia.com/v1/chat/completions";

export default {
  async fetch(request) {
    const origen = request.headers.get("Origin") || "";
    const cors = {
      "Access-Control-Allow-Origin": ORIGENES.includes(origen) ? origen : "null",
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Authorization, Content-Type, X-Bast-Proxy",
      "Vary": "Origin",
    };

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: cors });
    }
    if (request.method !== "POST") {
      return new Response("Method not allowed", { status: 405, headers: cors });
    }
    if (request.headers.get("X-Bast-Proxy") !== "1") {
      return new Response("Forbidden", { status: 403, headers: cors });
    }

    const respuesta = await fetch(URL_NVIDIA, {
      method: "POST",
      headers: {
        "Authorization": request.headers.get("Authorization") || "",
        "Content-Type": "application/json",
        "Accept": request.headers.get("Accept") || "application/json",
      },
      body: request.body,
    });

    const salida = new Response(respuesta.body, {
      status: respuesta.status,
      statusText: respuesta.statusText,
      headers: respuesta.headers,
    });
    // Headers para que el navegador no bufferice el streaming SSE
    salida.headers.set("Cache-Control", "no-cache, no-transform");
    salida.headers.set("X-Accel-Buffering", "no");
    salida.headers.set("Connection", "keep-alive");
    for (const [k, v] of Object.entries(cors)) {
      salida.headers.set(k, v);
    }
    return salida;
  },
};
