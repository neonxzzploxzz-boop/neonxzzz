# Keepalive — que el API no se duerma en Render

El free plan de Render **apaga el web service a los 15 minutos sin tráfico**.
Cada request que entra reinicia ese reloj. Con un ping cada 10-14 minutos el
servicio nunca llega a dormirse.

## La URL que hay que pingear

```
https://autoshopify-api.onrender.com/health
```

(`/health` la agrega `api/wsgi_app.py`. Si deployaste con el start command
que dice `render.yaml`, existe y devuelve 200. Si no, un 404 igual cuenta
como tráfico: lo que importa es que la request llegue al container.)

**Nunca pinger `/robots.txt`**: Render lo sirve en el edge mientras el
servicio duerme, así que el ping no lo despierta nunca.

## Opción 1 — cron-job.org (la más simple)

Gratis, sin límite de jobs (fair use), schedules custom de 1 minuto en
adelante. Lo único que hacés es pegar una URL.

1. Entrá en [cron-job.org](https://cron-job.org/EN/) y creá una cuenta.
2. **Create new cronjob** → pegá la URL de arriba.
3. Schedule: **Custom** → cada **14 minutos**.
4. **Create cronjob**.

## Opción 2 — UptimeRobot (si además querés alertas)

Gratis: 50 monitores, chequeo cada **5 minutos** (fijo, no se puede cambiar).
El 5 minutos te sirve igual (más margen que 14) y te **avisa por mail cuando
el servicio se cae**, que con un pinger ciego no te enterás.

1. [uptimerobot.com](https://uptimerobot.com) → cuenta gratis.
2. **Add New Monitor** → tipo **HTTP(s)**.
3. Friendly name: `AutoShopify API`.
4. URL: `https://autoshopify-api.onrender.com/health`.
5. Monitoring interval: **5 minutes**.
6. Crear el monitor.

## Opción 3 — Cloudflare Worker (gratis, sin cuenta de terceros)

1. [dash.cloudflare.com](https://dash.cloudflare.com) → **Workers & Pages** →
   **Create** → **Worker** → deploy.
2. Editá el código con el contenido de `worker.js` de esta carpeta.
3. **Settings → Triggers → Cron Triggers → Add**: `*/14 * * * *`.
4. **Settings → Variables → Add**: `PING_URL` =
   `https://autoshopify-api.onrender.com/health`.

## Opción 4 — GitHub Actions (si ya tenés el repo en GitHub)

Copiá `keepalive.yml` a `.github/workflows/keepalive.yml` en el repo de la
API y editá la variable `PING_URL`. El schedule `*/14 * * * *` ya está.

Ojo: los cron de GitHub Actions corren en el branch por defecto y pueden
tardar unos minutos con la hora, así que no es la opción más precisa.

## Opción 5 — el script, si lo corrés en tu propia PC

`ping.py` sirve para cualquiera de las anteriores o para el Task Scheduler
de Windows:

```bat
python ping.py --once
```

- `PING_URL`: la URL a pingear.
- `PING_INTERVAL`: segundos entre pings (default 840 = 14 minutos).

Probado: responde `HTTP 200` con el servicio vivo y sale con código 1 si no
llega.
