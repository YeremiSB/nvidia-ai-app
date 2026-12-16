// Proxy reverso para Supabase detras de auth.yeremisb.com
// Formato clasico (addEventListener): compatible con la API de Workers
// sin depender de que detecte sintaxis de modulos (export).
// Reenvia todo tal cual a Supabase y devuelve la respuesta sin tocarla
// (redirects de OAuth incluidos).
var ORIGEN = "https://frsrxnoaxggzzsiqkjcg.supabase.co";

async function manejar(request) {
  var url = new URL(request.url);
  var destino = ORIGEN + url.pathname + url.search;

  var cabeceras = new Headers(request.headers);
  cabeceras.set("X-Forwarded-Host", url.hostname);
  cabeceras.set("X-Forwarded-Proto", url.protocol.replace(":", ""));

  var init = {
    method: request.method,
    headers: cabeceras,
    redirect: "manual",
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = request.body;
  }

  var resp = await fetch(destino, init);
  return new Response(resp.body, {
    status: resp.status,
    statusText: resp.statusText,
    headers: resp.headers,
  });
}

addEventListener("fetch", function (event) {
  event.respondWith(manejar(event.request));
});
