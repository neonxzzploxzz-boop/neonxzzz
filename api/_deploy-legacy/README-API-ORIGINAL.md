# API checker — falta el repo

**El repo de la API (`shopify-checker-main`) NO viene en este kit.** El zip
original traía solo el bot, pero los dos scripts de arranque y toda la
documentación asumen que la API vive acá, en `api/`.

Sin este repo el bot arranca igual, pero todos los checks fallan: el bot
llama a `API_URL` (`http://127.0.0.1:5000/process` por default) y no hay
nada escuchando.

## Qué copiar acá

Desde `shopify-checker-main (3)/shopify-checker-main/`:

- `cxc-checker-captcha-integrated.py` — el servidor Flask (obligatorio)
- `browser_captcha_solver.py`
- `templates/` — carpeta completa, la usa el panel `/admin`
- `sites_list.txt`
- `requirements.txt` — el original, con `gunicorn`
- `.env.example`
- `.gitignore`

No copiar: `__pycache__/`, `*.session*`, `products_cache.json`, `*.log`,
el `.env` real.

## Preparar el entorno (Windows)

```bat
cd api
setup_windows.bat
```

Ese script crea el `venv/`, genera `requirements-windows.txt` a partir del
`requirements.txt` original **sacando `gunicorn`** (no instala en Windows:
depende de `fcntl`, que es de Unix) e instala todo.

Alternativa manual:

```bat
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements-windows.txt
```

## Preparar el entorno (Linux)

En Linux el `requirements.txt` original va tal cual (`gunicorn` anda):

```bash
cd api
python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt
```

## Variables

Copiá `.env.example` a `.env` y completá `API_KEY`, `ADMIN_USERNAME`,
`ADMIN_PASSWORD` y `SECRET_KEY`. La `API_KEY` tiene que ser **idéntica**
a la del bot (`bot/.env`) — es el error más común y no se ve claro.

## Arrancar

- Windows: `start_api.bat` (Task Scheduler) o `start_all_manual.bat` (prueba)
- Linux: `deploy/autoshopify-api.service` vía `deploy/install-systemd.sh`
