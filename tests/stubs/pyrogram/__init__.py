"""Stub de Pyrogram: permite importar el bot sin token ni red.

Solo implementa lo que el bot usa: Client (con on_message/on_callback_query),
filters (command/regex/create/text/private con | & ~) y enums.ParseMode.
"""


class _Filter:
    def __init__(self, kind=None, value=None):
        self.kind, self.value = kind, value

    def __call__(self, *a, **k):
        return True

    def __or__(self, other):
        return _Filter("or")

    def __ror__(self, other):
        return _Filter("or")

    def __and__(self, other):
        return _Filter("and")

    def __rand__(self, other):
        return _Filter("and")

    def __invert__(self):
        return _Filter("not")

    def __bool__(self):
        return True


class _Filters:
    text = _Filter("text")
    private = _Filter("private")
    group = _Filter("group")

    def command(self, value=None):
        return _Filter("command", value)

    def regex(self, pattern):
        return _Filter("regex", pattern)

    def create(self, fn, **kw):
        return _Filter("create", fn)


class _ParseMode:
    MARKDOWN = "markdown"
    HTML = "html"
    NONE = None


class enums:
    ParseMode = _ParseMode


filters = _Filters()


class Client:
    instances = []
    handler_count = 0

    def __init__(self, name, **kw):
        self.name = name
        self.kw = kw
        Client.instances.append(self)
        Client.handler_count += 1

    def _register(self, fn):
        Client.handler_count += 1
        return fn

    def on_message(self, f=None, **kw):
        return lambda fn: self._register(fn)

    def on_callback_query(self, f=None, **kw):
        return lambda fn: self._register(fn)

    def run(self, *a, **kw):
        print("[stub] app.run() -> no hace nada (sin token)")
