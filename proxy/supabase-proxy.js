// Proxy reverso para Supabase detras de auth.yeremisb.com
// Objetivo: que la URL del proyecto se vea como auth.yeremisb.com en vez de
// frsrxnoaxggzzsiqkjcg.supabase.co (al menos en las llamadas API y en la URL
// de authorize que abre la app). Reenvia todo tal cual a Supabase y devuelve
// la respuesta sin tocarla (redirects de OAuth incluidos).
// Ojo: si Supabase construye el redirect_uri de Google con su propio host,
// ese salto seguira mostrando supabase.co; se verifica probando
// /auth/v1/authorize via el dominio bonito y mirando el parametro redirect_uri.
const ORIGEN = "https://frsrxnoaxggzzsiqkjcg.supabase.co";

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const destino = ORIGEN + url.pathname + url.search;

    const cabeceras = new Headers(request.headers);
    // Le damos a Supabase una pista del host publico por si lo usa al
    // construir URLs de callback/redirect.
    cabeceras.set("X-Forwarded-Host", url.hostname);
    cabeceras.set("X-Forwarded-Proto", url.protocol.replace(":", ""));

    const init = {
      method: request.method,
      headers: cabeceras,
      redirect: "manual",
    };
    if (!["GET", "HEAD"].includes(request.method)) {
      init.body = request.body;
    }

    const resp = await fetch(destino, init);
    // Respuesta tal cual (status, headers y cuerpo), sin CORS extra:
    // el navegador llama desde ai.yeremisb.com y Supabase ya manda
    // Access-Control-Allow-Origin para cualquier origen en estos endpoints.
    return new Response(resp.body, {
      status: resp.status,
      statusText: resp.statusText,
      headers: resp.headers,
    });
  },
};
