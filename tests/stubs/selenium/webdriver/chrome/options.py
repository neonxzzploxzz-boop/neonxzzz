"""Stub de selenium.webdriver.chrome.options."""


class Options(object):
    """Opciones de Chrome de mentira: solo guarda los argumentos."""

    def __init__(self, *args, **kwargs):
        self.arguments = []

    def add_argument(self, argument):
        self.arguments.append(argument)

    def to_capabilities(self):
        return {"args": list(self.arguments)}
