// ia.yeremisb.com redirige siempre a ai.yeremisb.com (conserva ruta y query).
export default {
  async fetch(request) {
    const url = new URL(request.url);
    return Response.redirect("https://ai.yeremisb.com" + url.pathname + url.search, 301);
  },
};
