"""Stub de selenium para la suite: el solver NUNCA abre un Chrome real.

Por que existe (trampa 1 de la ronda 7, atacada de raiz): el sandbox borra
/usr y se lleva selenium, y sin selenium la suite daba 11/13 (los checks
CA9/CA10 del solver de navegador quedaban como FAIL). Pero lo que esos
checks prueban es la LOGICA del solver (de donde saca el token y si aplica
el page load timeout) usando un FakeDriver: no necesitan selenium real, solo
que el IMPORT funcione.

Con este stub la suite da 13/13 en cualquier sandbox, recien salido, sin
instalar nada y sin que el resultado dependa de lo que haya instalado.

OJO: esto es SOLO para los tests. En produccion se usa selenium de verdad
(api/requirements-captcha.txt) con Chromium real.
"""

from . import webdriver  # noqa: F401
