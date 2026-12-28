"""Память для данных из iiko: повторное открытие мгновенное, «Обновить» читает заново."""
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import g, has_request_context, request
from markupsafe import Markup

TTL = 600  # секунд


def used(at):
    """Запоминает время самых старых данных на странице."""
    if has_request_context():
        g.data_at = min(at, g.get("data_at", at))


def button(url):
    at = g.get("data_at") or time.time()
    stamp = datetime.fromtimestamp(at, ZoneInfo(os.getenv("APP_TZ", "Asia/Almaty"))).strftime("%H:%M")
    url += ("&" if "?" in url else "?") + "fresh=1"
    return Markup('<p style="text-align:center;margin:12px 0"><a href="{}" style="display:inline-block;padding:9px 16px;'
                  'border:1px solid #ddd;border-radius:999px;color:#151515;text-decoration:none;font-size:13px;font-weight:600">'
                  '&#8635; Обновить · данные на {}</a></p>').format(url, stamp)


def register(app, data, references):
    """data сбрасывается после любого действия на сайте, справочники только кнопкой «Обновить»."""
    @app.before_request
    def reread():
        if request.args.get("fresh"):
            for store in (*data, *references):
                store.clear()

    @app.after_request
    def forget_data(response):
        if request.method == "POST":
            for store in data:
                store.clear()
        return response
