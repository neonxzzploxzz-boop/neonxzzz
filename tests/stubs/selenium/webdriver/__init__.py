"""Stub del modulo webdriver de selenium."""


class Chrome(object):
    """Chrome de mentira: se puede CONSTRUIR, pero no navega.

    En los tests el driver real es un FakeDriver que inyecta el propio test.
    Si algo llega hasta aca, es que se abrio un navegador de verdad: falla
    con un mensaje claro en vez de colgarse.
    """

    def __init__(self, service=None, options=None, *args, **kwargs):
        self.service = service
        self.options = options

    def _no(self, *args, **kwargs):
        raise RuntimeError("stub de selenium: no hay navegador real en los tests")

    get = _no
    execute_script = _no
    execute_cdp_cmd = _no
    find_element = _no
    find_elements = _no
    get_cookies = _no
    set_page_load_timeout = _no
    set_script_timeout = _no
    quit = _no
    close = _no
