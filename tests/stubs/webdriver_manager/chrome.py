"""Stub de webdriver_manager.chrome."""


class ChromeDriverManager(object):
    """No descarga nada: en los tests no hay red y no hace falta."""

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs

    def install(self):
        return "/tmp/stub-chromedriver"
