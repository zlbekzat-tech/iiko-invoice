"""Текущее заведение и пользователь запроса. «main» — заведение из настроек сервера (ваше), остальные — из базы.

Всё, что читает данные, берёт настройки только отсюда, чтобы заведения не видели друг друга."""
import contextvars
import os
import threading

MAIN = {"id": "main"}
NOBODY = {"id": "none", "env": {}}  # заведение не выбрано: ни базы, ни iiko
_place = contextvars.ContextVar("costera_place", default=MAIN)
_user = contextvars.ContextVar("costera_user", default="")


def use(place, user=""):
    _place.set(place)
    _user.set(user)


def place():
    return _place.get()


def key():
    return _place.get()["id"]


def is_main():
    return key() == "main"


def user():
    return _user.get() or os.getenv("APP_USER", "admin")


def cfg(name, default=""):
    """Настройка подключения: у своего заведения из переменных сервера, у чужого только из его записи."""
    if is_main():
        return os.getenv(name, default)
    return _place.get().get("env", {}).get(name, default)


def can_write():
    """Запись смен и движений в iiko. Для подключённых заведений пока выключена."""
    return cfg("COSTERA_ALLOW_ACCEPT", "1" if is_main() else "0") != "0"


def spawn(fn, *args):
    """Фоновая задача с тем же заведением, что и запрос, который её запустил."""
    ctx = contextvars.copy_context()
    threading.Thread(target=ctx.run, args=(fn, *args), daemon=True).start()
