"""Stub de selenium.webdriver.chrome.service."""


class Service(object):
    """Service sin driver: guarda el path y no descarga nada."""

    def __init__(self, executable_path=None, *args, **kwargs):
        self.executable_path = executable_path
        self.args = args
        self.kwargs = kwargs
