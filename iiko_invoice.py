#!/usr/bin/env python3
"""
Фото накладной -> распознавание (Claude vision) -> приходная накладная в iiko Office.

Установка:   pip install anthropic requests
Переменные:  ANTHROPIC_API_KEY, IIKO_URL (например https://my-server:443/resto),
             IIKO_LOGIN, IIKO_PASSWORD, IIKO_STORE_ID (GUID склада),
             CLAUDE_MODEL (по умолчанию claude-sonnet-5-5),
             IIKO_VERIFY_SSL=0 (если у сервера самоподписанный сертификат)

Использование:
  python iiko_invoice.py --list-stores              # узнать GUID склада
  python iiko_invoice.py foto1.jpg [foto2.jpg ...]  # проверка без отправки (dry-run)
  python iiko_invoice.py foto1.jpg --send           # загрузить в iiko

Несколько фото одной накладной (страницы) передавайте вместе одним запуском.
"""
import argparse
import base64
import difflib
import hashlib
import json
import mimetypes
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import anthropic
import requests

import tenant

BASE = Path(__file__).parent
MAPPING_FILE = BASE / "mapping.json"      # соответствия "название у поставщика" -> id товара iiko
PROCESSED_FILE = BASE / "processed.json"  # уже загруженные накладные (защита от дублей)
AUTO_MATCH_RATIO = 0.92                   # порог автосопоставления по названию

PROMPT = """Это фото приходной накладной (товарной накладной / УПД / ТОРГ-12) от поставщика.
Верни ТОЛЬКО JSON без пояснений и без markdown:
{
  "supplier_name": "...", "supplier_inn": "ИНН продавца или null",
  "number": "номер документа", "date": "YYYY-MM-DD",
  "total": число или null,
  "items": [{"name": "...", "unit": "...", "qty": число, "price": число, "sum": число}]
}
Правила: числа без пробелов и с точкой как разделителем; price и sum бери как в документе
(с НДС или без, как указано в колонках); qty и unit бери из колонок документа и не пересчитывай
в литры или килограммы; в name сохраняй объём и вес упаковки; ничего не выдумывай, нечитаемое ставь null."""


# ---------- распознавание ----------
def recognize(photos):
    content = []
    for p in photos:
        if isinstance(p, dict):  # уже готовый блок (сайт: фото, PDF, таблица, Word)
            content.append(p)
            continue
        mime = mimetypes.guess_type(p)[0] or "image/jpeg"
        if mime not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
            sys.exit(f"Формат {p} не поддерживается, сохраните как JPG/PNG")
        data = base64.standard_b64encode(Path(p).read_bytes()).decode()
        content.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}})
    content.append({"type": "text", "text": PROMPT})
    client = anthropic.Anthropic()
    resp = client.messages.create(
        model=os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5"),
        max_tokens=16000,  # с запасом: сюда входят и размышления модели, и длинные накладные
        messages=[{"role": "user", "content": content}],
    )
    text = "".join(b.text for b in resp.content if b.type == "text")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("накладная слишком длинная: сфотографируйте её по частям")
    i, j = text.find("{"), text.rfind("}")  # на случай пояснений или ``` вокруг JSON
    if i < 0 or j <= i:
        raise RuntimeError("не удалось прочитать накладную на фото")
    return json.loads(text[i:j + 1])


# ---------- iiko ----------
class Iiko:
    def __init__(self):
        self.url = tenant.cfg("IIKO_URL").rstrip("/")
        self.verify = tenant.cfg("IIKO_VERIFY_SSL", "1") != "0"
        self.key = None

    def __enter__(self):
        pwd = hashlib.sha1(tenant.cfg("IIKO_PASSWORD").encode()).hexdigest()
        r = requests.get(f"{self.url}/api/auth",
                         params={"login": tenant.cfg("IIKO_LOGIN"), "pass": pwd},
                         verify=self.verify, timeout=30, allow_redirects=tenant.is_main())
        r.raise_for_status()
        if r.status_code != 200:
            raise RuntimeError("iikoServer не принял вход")
        self.key = r.text.strip()
        return self

    def __exit__(self, *a):  # обязательно освобождаем лицензию
        if self.key:
            requests.get(f"{self.url}/api/logout", params={"key": self.key},
                         verify=self.verify, timeout=30)

    def get(self, path, **params):
        r = requests.get(f"{self.url}{path}", params={"key": self.key, **params},
                         verify=self.verify, timeout=60)
        if not r.ok:
            # Never echo the full request URL: it contains the temporary iikoServer session key.
            detail = (r.text or "").strip().replace(self.key or "", "[SESSION_KEY]")
            raise RuntimeError(f"iikoServer HTTP {r.status_code} for {path}: {detail[:700] or 'no response body'}")
        return r

    def stores(self):
        root = ET.fromstring(self.get("/api/corporation/stores").content)
        return [(i.findtext("id"), i.findtext("name")) for i in root.iter("corporateItemDto")]

    def suppliers(self):
        root = ET.fromstring(self.get("/api/suppliers").content)
        return [{"id": e.findtext("id"), "name": e.findtext("name") or "",
                 "inn": e.findtext("taxpayerIdNumber") or ""} for e in root.iter("employee")]

    def products(self, types=("GOODS",)):
        items = self.get("/api/v2/entities/products/list", includeDeleted="false").json()
        return [{"id": p["id"], "name": p["name"], "code": p.get("code") or p.get("num"), "unit_id": p.get("mainUnit"), "type": p.get("type")}
                for p in items if p.get("type") in types]

    def units(self):
        """{id единицы измерения: название}."""
        data = self.get("/api/v2/entities/list", rootType="MeasureUnit").json()
        return {u["id"]: u.get("name") or "" for u in data}

    def import_invoice(self, xml_bytes):
        r = requests.post(f"{self.url}/api/documents/import/incomingInvoice",
                          params={"key": self.key}, data=xml_bytes,
                          headers={"Content-Type": "application/xml"},
                          verify=self.verify, timeout=60)
        return r


# ---------- сопоставление ----------
def norm(s):
    s = (s or "").lower().replace("ё", "е")
    return re.sub(r"\s+", " ", re.sub(r"[^0-9a-zа-я ]+", " ", s)).strip()


def load_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def find_supplier(inv, suppliers):
    inn = (inv.get("supplier_inn") or "").strip()
    if inn:
        for s in suppliers:
            if s["inn"] == inn:
                return s
    full = norm(inv.get("supplier_name"))
    exact = [s for s in suppliers if norm(s["name"]) == full]
    if exact:
        return exact[0]
    names = {}
    for s in suppliers:
        names.setdefault(bare_name(s["name"]), []).append(s)
    hit = difflib.get_close_matches(bare_name(inv.get("supplier_name")), names, n=1, cutoff=0.85)
    return names[hit[0]][0] if hit and len(names[hit[0]]) == 1 else None  # двух однофамильцев не угадываем


LEGAL = ("товарищество с ограниченной ответственностью", "жауапкершілігі шектеулі серіктестігі",
         "общество с ограниченной ответственностью", "индивидуальный предприниматель", "акционерное общество",
         "крестьянское хозяйство", "жшс", "тоо", "ооо", "ип", "ао")


def bare_name(s):
    """«Товарищество с ограниченной ответственностью "АРПА"» и «ТОО Арпа» дают одно «арпа»."""
    s = re.sub(r"[^\w]+", " ", (s or "").lower().replace("ё", "е"))
    s = f" {' '.join(s.split())} "
    for form in LEGAL:
        s = s.replace(f" {form} ", " ")
    return s.strip()


def match_items(inv, products, supplier_key, mapping):
    by_id = {p["id"]: p for p in products}
    by_name = {norm(p["name"]): p for p in products}
    result, unmatched = [], False
    for it in inv["items"]:
        key = f"{supplier_key}|{norm(it['name'])}"
        pid = mapping.get(key)
        if pid and pid not in by_id:
            pid = None
        if not pid:
            hit = difflib.get_close_matches(norm(it["name"]), by_name, n=1, cutoff=AUTO_MATCH_RATIO)
            if hit:
                pid = by_name[hit[0]]["id"]
                mapping[key] = pid
        if not pid:
            unmatched = True
            mapping.setdefault(key, "")  # заготовка: впишите сюда id товара iiko
            cands = difflib.get_close_matches(norm(it["name"]), by_name, n=3, cutoff=0.4)
            print(f"  ? не найден: {it['name']}")
            for c in cands:
                print(f"      кандидат: {by_name[c]['name']}  [{by_name[c]['id']}]")
        result.append((it, pid))
    return result, unmatched


# ---------- XML ----------
def build_xml(inv, matched, supplier_id, store_id):
    d = ET.Element("document")
    ET.SubElement(d, "documentNumber").text = str(inv["number"])
    ET.SubElement(d, "incomingDocumentNumber").text = str(inv["number"])
    # Форматы у iikoServer разные: dateIncoming - 24.12.2026, incomingDate - 2026-12-24.
    date = datetime.strptime(str(inv["date"]).strip(), "%Y-%m-%d").date()
    ET.SubElement(d, "dateIncoming").text = date.strftime("%d.%m.%Y")
    # dateIncoming: «Дата и время получения товара» (из накладной), incomingDate: «от» (день, когда приходуем).
    today = datetime.now(ZoneInfo(os.getenv("APP_TZ", "Asia/Almaty"))).date()
    ET.SubElement(d, "incomingDate").text = today.isoformat()
    ET.SubElement(d, "useDefaultDocumentTime").text = "true"
    ET.SubElement(d, "status").text = "NEW"  # непроведённой: проводит человек в iikoOffice
    # Общий склад в шапке только когда он один: при разных складах iiko берёт склад из каждой строки
    if len({it.get("store") or store_id for it, _ in matched}) == 1:
        ET.SubElement(d, "defaultStore").text = matched[0][0].get("store") or store_id
    ET.SubElement(d, "supplier").text = supplier_id
    items = ET.SubElement(d, "items")
    for n, (it, pid) in enumerate(matched, 1):
        i = ET.SubElement(items, "item")
        ET.SubElement(i, "num").text = str(n)
        ET.SubElement(i, "product").text = pid
        ET.SubElement(i, "store").text = it.get("store") or store_id
        ET.SubElement(i, "amount").text = str(it["qty"])
        ET.SubElement(i, "price").text = str(it["price"])
        ET.SubElement(i, "sum").text = str(it["sum"])
    return ET.tostring(d, encoding="utf-8", xml_declaration=True)


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("photos", nargs="*")
    ap.add_argument("--send", action="store_true", help="реально загрузить в iiko")
    ap.add_argument("--list-stores", action="store_true")
    args = ap.parse_args()

    if args.list_stores:
        with Iiko() as iiko:
            for sid, name in iiko.stores():
                print(f"{sid}  {name}")
        return
    if not args.photos:
        ap.error("укажите фото накладной")

    inv = recognize(args.photos)
    draft = Path(args.photos[0]).with_suffix(".draft.json")
    save_json(draft, inv)
    print(f"Распознано: №{inv['number']} от {inv['date']}, {inv['supplier_name']}, "
          f"позиций: {len(inv['items'])}. Черновик: {draft}")

    calc = round(sum(i["sum"] or 0 for i in inv["items"]), 2)
    if inv.get("total") and abs(calc - inv["total"]) > 0.05:
        print(f"  ! Сумма позиций {calc} не равна итогу {inv['total']} - проверьте распознавание")
    bad = [i["name"] for i in inv["items"] if None in (i["qty"], i["price"], i["sum"])]
    if bad:
        sys.exit(f"Не прочитаны количество/цена/сумма у позиций: {bad}. Поправьте {draft} или переснимите.")

    with Iiko() as iiko:
        supplier = find_supplier(inv, iiko.suppliers())
        if not supplier:
            sys.exit("Поставщик не найден в iiko (по ИНН и названию). Создайте его в iiko Office.")
        print(f"Поставщик в iiko: {supplier['name']}")

        processed = load_json(PROCESSED_FILE, {})
        dup_key = f"{supplier['id']}|{inv['number']}|{inv['date']}"
        if dup_key in processed:
            sys.exit("Эта накладная уже была загружена, пропускаю.")

        mapping = load_json(MAPPING_FILE, {})
        matched, unmatched = match_items(inv, iiko.products(), supplier["id"], mapping)
        save_json(MAPPING_FILE, mapping)

        if unmatched:
            sys.exit(f"Есть несопоставленные позиции. Впишите id товара в {MAPPING_FILE} и запустите снова.")
        store_id = tenant.cfg("IIKO_STORE_ID")
        xml = build_xml(inv, matched, supplier["id"], store_id)

        if not args.send:
            print("Dry-run: все позиции сопоставлены. Добавьте --send для загрузки.")
            return
        r = iiko.import_invoice(xml)
        print(f"HTTP {r.status_code}")
        try:
            res = ET.fromstring(r.content)
            valid = (res.findtext("valid") or "").lower() == "true"
            print("Результат:", "OK" if valid else "ОШИБКА", res.findtext("errorMessage") or "",
                  res.findtext("additionalInfo") or "")
        except ET.ParseError:
            valid = False
            print(r.text)
        if r.ok and valid:
            processed[dup_key] = datetime.now().isoformat()
            save_json(PROCESSED_FILE, processed)


if __name__ == "__main__":
    main()
