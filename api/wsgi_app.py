"""
Wrapper WSGI para Render.

Importa la app Flask de la API y le agrega un endpoint /health barato.

El archivo de la API se llama 'cxc-checker-captcha-integrated.py' (con guiones),
asi que no se puede importar con un 'import' normal: va con importlib.

El /health sirve para dos cosas:
  1. Health check de Render (necesita un 200, no un 404).
  2. El ping de keepalive cada 14 minutos: es mucho mas barato que pegarle
     a /process, que hace el check real de una tarjeta.
"""
import importlib

_mod = importlib.import_module("cxc-checker-captcha-integrated")
app = _mod.app


@app.route("/health")
def health():
    return {"status": "ok"}, 200
