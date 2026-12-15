"""Stub de pyrogram.errors: lo que el bot usa de la jerarquia real.

A22: el bot maneja FloodWait (Telegram pide esperar N segundos antes de
dejar seguir) y MessageNotModified (el texto del mensaje ya era el mismo).
El stub replica la API real: FloodWait.value son los segundos a esperar.
"""


class RPCError(Exception):
    pass


class FloodWait(RPCError):
    def __init__(self, value=0, *args):
        self.value = value
        super().__init__(value, *args)


class MessageNotModified(RPCError):
    pass
