"""Финансы из iiko Cloud: план счетов, финансовые счета, статьи движения денег (просмотр)."""
import json
import time

from flask import request

import ui

TABS = [("chart", "План счетов"), ("accounts", "Финансовые счета"), ("categories", "Статьи движения денег")]
_cache = {}

PAGE = """<div class="ph"><h1>Финансы</h1><p>Данные из iiko Cloud: план счетов, финансовые счета и статьи движения денег.</p></div>
<a class="btn sec full" href="/pnl" style="margin-bottom:12px">Отчёт о прибылях и убытках →</a>
<div class="chips">{% for k,l in ftabs %}<a class="chip {{ 'on' if k==cur }}" href="/finance?tab={{ k }}">{{ l }}</a>{% endfor %}</div>
{% if err %}<div class="note err">{{ err }}</div>{% else %}
<form method="get" class="card"><input type="hidden" name="tab" value="{{ cur }}"><label>Поиск<input name="q" value="{{ q }}" placeholder="Название или код" type="search"></label></form>
{% if groups %}<div class="chips">{% for g,n in groups %}<span class="pill">{{ g }}: {{ n }}</span>{% endfor %}</div>{% endif %}
<div class="card list">{% for r in rows %}<div class="li"><div style="min-width:0"><b>{{ r.name }}</b><br><small class="muted">{{ r.code }}{% if r.code and r.parent %} · {% endif %}{{ r.parent }}</small></div>
{% if r.group %}<span class="pill">{{ r.group }}</span> {% endif %}{% if r.type %}<span class="pill">{{ r.type }}</span>{% endif %}</div>
{% else %}<div class="empty"><b>Ничего не найдено</b>Измените запрос.</div>{% endfor %}</div>
<details class="card"><summary>Данные iiko для проверки</summary><pre style="overflow:auto;font-size:12px;white-space:pre-wrap">{{ raw }}</pre></details>{% endif %}"""


def pick(item, keys):
    for k in keys:
        v = item.get(k)
        if v not in (None, "") and not isinstance(v, (dict, list)):
            return str(v)
    return ""


def load(kind):
    hit = _cache.get(kind)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    import iiko_cloud
    orgs = iiko_cloud.organizations()
    org = orgs[0].get("id") if orgs and isinstance(orgs[0], dict) else None
    items = [i for i in iiko_cloud.finance_list(kind, org) if isinstance(i, dict)]
    _cache[kind] = (time.time(), items)
    return items


def register(app):
    @app.get("/finance")
    def finance_page():
        tab = request.args.get("tab", "chart")
        tab = tab if tab in dict(TABS) else "chart"
        q = request.args.get("q", "").strip().lower()
        err, rows, groups, raw = None, [], [], ""
        try:
            items = load(tab)
            names = {pick(i, ("id",)): pick(i, ("name", "title")) for i in items}
            rows = [{"name": pick(i, ("name", "title")) or "(без названия)", "code": pick(i, ("code", "number", "num")),
                     "type": pick(i, ("accountType", "type", "kind", "category")),
                     "group": pick(i, ("accountGroup",)),
                     "parent": names.get(pick(i, ("parentId", "parentAccountId", "parent", "groupId")), "")} for i in items]
            counts = {}
            for r in rows:
                if r["type"]:
                    counts[r["type"]] = counts.get(r["type"], 0) + 1
            groups = sorted(counts.items(), key=lambda x: -x[1])
            if q:
                rows = [r for r in rows if q in (r["name"] + " " + r["code"]).lower()]
            raw = json.dumps(items[:2], ensure_ascii=False, indent=1)[:2500]
        except Exception as e:
            err = "Не удалось получить данные из iiko Cloud: " + ui.scrub(e)[:300]
        return ui.render(PAGE, "finance", "Финансы", ftabs=TABS, cur=tab, q=request.args.get("q", ""), err=err, rows=rows, groups=groups, raw=raw)
