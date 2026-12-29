"""Страницы, которые ждут iiko: сначала сразу заголовок и кружок, затем та же страница догружается под шапку.

Второй запрос идёт с заголовком X-Part, и ui.render отдаёт только содержимое, без общей оболочки."""
import re

from flask import request

import ui
import widgets

PAGES = (  # адрес, раздел меню, заголовок
    (r"/desk/revenue", "desk", "Выручка"), (r"/desk/compare", "desk", "Сравнение"), (r"/desk/orders", "desk", "Счета"),
    (r"/desk/waiters", "desk", "Официанты"), (r"/desk/food", "desk", "Себестоимость"), (r"/desk/sales", "desk", "Блюда"),
    (r"/desk/dish", "desk", "Блюдо"), (r"/desk/open", "desk", "Открытые счета"), (r"/desk/order", "desk", "Счёт"),
    (r"/finance", "finance", "Финансы"), (r"/pnl", "pnl", "Прибыли и убытки"), (r"/ledger", "pnl", "Проводки"),
    (r"/shifts", "shifts", "Смены"), (r"/shifts/[^/]+", "shifts", "Смена"),
)

SHELL = widgets.CSS + """<style>.dwait{width:26px;height:26px;margin:48px auto;border-radius:50%;border:2.5px solid #e4e4e4;border-top-color:#141414;animation:dwait .8s linear infinite}
@keyframes dwait{to{transform:rotate(360deg)}}</style>
<div id="page">{% if name not in ("Финансы", "Смены") %}<div class="ph"><h1>{{ name }}</h1></div>{% endif %}<div class="dwait" role="img" aria-label="Загрузка"></div></div>
<script>(function(){var d=document.getElementById('page');
function fail(){d.querySelector('.dwait').outerHTML='<p class="muted" style="text-align:center">Не загрузилось. Обновите страницу.</p>';}
fetch(location.href,{credentials:'same-origin',headers:{'X-Part':'1'}}).then(function(r){if(r.redirected){location.replace(r.url);return null;}if(r.status>=500)throw 0;return r.text();}).then(function(h){if(h===null)return;d.innerHTML=h;
d.querySelectorAll('script').forEach(function(o){var n=document.createElement('script');n.textContent=o.textContent;o.replaceWith(n);});
if(window.enhanceSelects)window.enhanceSelects(d);if(window.enhanceDates)window.enhanceDates(d);
}).catch(fail);})();</script>"""


def register(app):
    @app.before_request
    def shell_first():
        if request.method != "GET" or request.headers.get("X-Part"):
            return None
        for path, active, name in PAGES:
            if re.fullmatch(path, request.path):
                return ui.render(SHELL, active, name, name=name)
        return None

    @app.after_request
    def never_mix(response):
        if any(re.fullmatch(path, request.path) for path, _, _ in PAGES):
            response.headers["Vary"] = "X-Part"
            response.headers["Cache-Control"] = "no-store"
        return response
