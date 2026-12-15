# API checker — la API ya está en este kit

**La API SÍ viene en este kit**, en `api/`: `cxc-checker-captcha-integrated.py`
(3831 líneas, con el hardening aplicado), `browser_captcha_solver.py`,
`templates/`, `requirements.txt`, `start_api.bat` y `setup_windows.bat`. No hay
que buscar el repo `shopify-checker-main` en otro lado.

Si el bot no encuentra la API, los checks fallan: el bot llama a `API_URL`
(`http://127.0.0.1:5000/process` por default) y no hay nada escuchando.

> **La API ya no se despliega en esta máquina.** El plan es **Render** (plan
> free) con un pinger externo para que no se duerma. Empezá por
> [`RENDER.md`](RENDER.md); esta página es para el caso de que la corras
> localmente para testear.

## Qué hay acá

- `cxc-checker-captcha-integrated.py` — el servidor Flask (obligatorio)
- `browser_captcha_solver.py`
- `templates/` — carpeta completa, la usa el panel `/admin`
- `sites_list.txt`
- `requirements.txt` — con `gunicorn` (en Windows usá `requirements-windows.txt`)
- `requirements-windows.txt` — el mismo sin `gunicorn` (no instala en Windows)
- `requirements-captcha.txt` — selenium + webdriver_manager (opt-in, ver A2)
- `render.yaml` — el blueprint de Render
- `start_api.bat` / `setup_windows.bat` — arranque y venv en Windows
- `.env.example`
- `.gitignore`

No copiar a otra máquina: `__pycache__/`, `*.session*`, `products_cache.json`,
`*.log`, el `.env` real.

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

**La API NO lee un `.env`**: lee solo variables de entorno (`os.environ`).
Para correrla en local, setealas en la shell (o en el servicio de Task
Scheduler):

```bat
set API_KEY=...
set ADMIN_PASSWORD=...
set SECRET_KEY=...
```

En local, si no las seteás, la API **autogenera** una `API_KEY` nueva en cada
arranque — y esa nunca va a matchear con la del bot (`bot/.env`). En Render la
API **no arranca** si falta alguna (fail-hard). La `API_KEY` tiene que ser
**idéntica** a la del bot: es el error más común y no se ve claro.

## Arrancar

- Windows: `start_api.bat` (Task Scheduler) o `start_all_manual.bat` (prueba)
- Linux: `deploy/autoshopify-api.service` vía `deploy/install-systemd.sh`
