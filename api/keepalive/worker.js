/**
 * Cloudflare Worker para mantener despierto el API en Render.
 *
 * Deploy:
 *   1. Workers & Pages > Create > Worker > Deploy
 *   2. Editar el codigo con este contenido
 *   3. Settings > Triggers > Cron Triggers > Add:  */14 * * * *
 *   4. Settings > Variables > agregar PING_URL = https://TU-SERVICIO.onrender.com/health
 */
export default {
  async scheduled(event, env, ctx) {
    const url = env.PING_URL;
    if (!url) {
      console.error("Falta la variable PING_URL");
      return;
    }
    try {
      const res = await fetch(url, { headers: { "User-Agent": "autoshopify-keepalive/1.0" } });
      console.log(`ping ${url} -> HTTP ${res.status}`);
    } catch (err) {
      console.error(`ping ${url} -> ERROR ${err}`);
    }
  },
};
