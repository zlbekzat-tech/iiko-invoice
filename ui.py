"""Единое оформление COSTERA и общие помощники интерфейса (телефон — основной сценарий)."""
import tenant
import uploads
import re
import hmac
import os
import uuid
import secrets

from flask import has_request_context, abort, request, session
from jinja2 import DictLoader, Environment
from markupsafe import Markup

LOGO = ('<svg viewBox="27 27 106 106" aria-hidden="true" fill="currentColor"><path d="M34 29 80 55.5 126 29V50L80 76.5 34 50Z"/>'
        '<path d="M36 66 76 89V131L36 108Z"/><path d="M124 66 84 89V131L124 108Z"/></svg>')

WORDMARK = ('<svg class="word" viewBox="1.3 0 208.7 28" role="img" aria-label="COSTERA" fill="currentColor"><path d="M16.4 28.4Q13.2 28.4 10.4 27.3Q7.7 26.2 5.6 24.2Q3.6 22.3 2.5 19.7Q1.3 17 1.3 14Q1.3 10.9 2.5 8.3Q3.6 5.7 5.7 3.7Q7.7 1.8 10.5 0.7Q13.2 -0.4 16.4 -0.4Q18.7 -0.4 20.9 0.2Q23.2 0.9 25.1 2.1Q27 3.4 28.2 5L23.6 9.6Q22.1 7.7 20.3 6.8Q18.5 5.9 16.4 5.9Q14.7 5.9 13.2 6.5Q11.8 7.1 10.7 8.2Q9.6 9.3 9 10.8Q8.4 12.2 8.4 14Q8.4 15.7 9 17.2Q9.6 18.6 10.7 19.7Q11.8 20.8 13.3 21.4Q14.8 22 16.6 22Q18.6 22 20.4 21.2Q22.1 20.3 23.5 18.6L28 23Q26.8 24.6 24.9 25.9Q23 27.1 20.8 27.7Q18.6 28.4 16.4 28.4ZM46.9 28.4Q43.8 28.4 41 27.3Q38.3 26.2 36.3 24.3Q34.2 22.3 33.1 19.7Q32 17 32 14Q32 11 33.1 8.3Q34.2 5.7 36.3 3.7Q38.3 1.8 41 0.7Q43.8 -0.4 46.9 -0.4Q50.1 -0.4 52.8 0.7Q55.5 1.8 57.6 3.7Q59.6 5.7 60.7 8.3Q61.9 11 61.9 14Q61.9 17 60.7 19.7Q59.6 22.3 57.6 24.3Q55.5 26.2 52.8 27.3Q50.1 28.4 46.9 28.4ZM46.9 22.1Q48.6 22.1 50 21.5Q51.5 20.9 52.5 19.8Q53.6 18.7 54.2 17.2Q54.8 15.7 54.8 14Q54.8 12.2 54.2 10.8Q53.6 9.3 52.5 8.2Q51.5 7.1 50 6.5Q48.6 5.9 46.9 5.9Q45.2 5.9 43.8 6.5Q42.4 7.1 41.3 8.2Q40.2 9.3 39.6 10.8Q39 12.2 39 14Q39 15.7 39.6 17.2Q40.2 18.7 41.3 19.8Q42.4 20.9 43.8 21.5Q45.2 22.1 46.9 22.1ZM77.8 28.4Q74.4 28.4 71.1 27.2Q67.8 25.9 65.2 23.7L69 18.7Q71.6 20.8 73.8 21.7Q75.9 22.6 78.4 22.6Q80 22.6 81.1 22.3Q82.2 22 82.8 21.3Q83.4 20.7 83.4 19.9Q83.4 18.7 82.5 18.1Q81.6 17.4 79.5 17.1L73.4 16Q70 15.4 68.1 13.4Q66.3 11.4 66.3 8.3Q66.3 5.6 67.7 3.6Q69 1.7 71.6 0.6Q74.2 -0.4 77.8 -0.4Q80.9 -0.4 84 0.7Q87.2 1.7 89.5 3.6L85.9 8.7Q81.6 5.4 77.3 5.4Q75.9 5.4 74.9 5.7Q73.8 6 73.3 6.5Q72.8 7 72.8 7.8Q72.8 8.8 73.5 9.4Q74.3 10 76.1 10.3L81.9 11.2Q85.9 11.9 88 13.9Q90.1 16 90.1 19.2Q90.1 22 88.6 24.1Q87.2 26.2 84.4 27.3Q81.6 28.4 77.8 28.4ZM102.8 28V6.1H93.7V0H118.9V6.1H109.7V28ZM123.9 28V0H146V6H130.8V11H140.8V16.8H130.8V22H146.2V28ZM152.2 28V0H166.5Q169.4 0 171.6 1.1Q173.9 2.3 175.1 4.3Q176.4 6.3 176.4 8.9Q176.4 11.6 175 13.6Q173.5 15.7 171.2 16.8L177.3 28H169.6L164.3 17.8H159.1V28ZM159.1 12.2H165.9Q167.5 12.2 168.5 11.3Q169.4 10.4 169.4 9Q169.4 7.6 168.5 6.8Q167.5 5.9 165.9 5.9H159.1ZM179.3 28 190.8 0H198.7L210 28H202.6L200 21.2H189.1L186.5 28ZM191.2 15.8H198L194.6 6.8Z"/></svg>')

ICONS = {
    "desk": '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
    "shifts": '<path d="M4 7a2 2 0 0 1 2-2h11v4M4 7v10a2 2 0 0 0 2 2h14V9H6a2 2 0 0 1-2-2zM16 14h.01"/>',
    "invoices": '<path d="M6 3h12v18l-2-1.5-2 1.5-2-1.5-2 1.5-2-1.5L6 21z"/><path d="M9 8h6M9 12h6M9 16h4"/>',
    "inventory": '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9M8 5.2l8 4.6"/>',
    "finance": '<path d="M4 19V5m0 14h16M7 15l4-4 3 2 5-7"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
}
# значки нижней панели: набор Iconoir (MIT)
TAB_ICONS = {
    "desk": '<path fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M17 21H7a4 4 0 0 1-4-4v-6.292a4 4 0 0 1 1.927-3.421l5-3.03a4 4 0 0 1 4.146 0l5 3.03A4 4 0 0 1 21 10.707V17a4 4 0 0 1-4 4m-8-4h6"/>',
    "shifts": '<g fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5"><path d="M12 6v6h6"/><path d="M12 22c5.523 0 10-4.477 10-10S17.523 2 12 2S2 6.477 2 12s4.477 10 10 10"/></g>',
    "invoices": '<g fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5"><path d="M4 21.4V2.6a.6.6 0 0 1 .6-.6h11.652a.6.6 0 0 1 .424.176l3.148 3.148A.6.6 0 0 1 20 5.75V21.4a.6.6 0 0 1-.6.6H4.6a.6.6 0 0 1-.6-.6M8 10h8m-8 8h8m-8-4h4"/><path d="M16 2v3.4a.6.6 0 0 0 .6.6H20"/></g>',
    "inventory": '<g fill="none" stroke-width="1.5"><path fill="currentColor" stroke="none" d="m2.695 7.185l9 4l.61-1.37l-9-4zM12.75 21.5v-11h-1.5v11zm-.445-10.315l9-4l-.61-1.37l-9 4z"/><path stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" d="M3 17.11V6.89a.6.6 0 0 1 .356-.548l8.4-3.734a.6.6 0 0 1 .488 0l8.4 3.734A.6.6 0 0 1 21 6.89v10.22a.6.6 0 0 1-.356.548l-8.4 3.734a.6.6 0 0 1-.488 0l-8.4-3.734A.6.6 0 0 1 3 17.11"/><path stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" d="m7.5 4.5l8.644 3.842a.6.6 0 0 1 .356.548v3.61"/></g>',
    "menu": '<path fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M3 5h18M3 12h18M3 19h18"/>',
}
TABS = [("shifts", "/shifts", "Смены"), ("invoices", "/invoices", "Накладные"), ("desk", "/desk", "Стол"),
        ("inventory", "/inventory", "Склад"), ("menu", "/menu", "Меню")]
DNAV = [("desk", "/desk", "Рабочий стол"), ("shifts", "/shifts", "Смены"), ("invoices", "/invoices", "Накладные"),
        ("inventory", "/inventory", "Склад"), ("add", "/add", "Добавить"), ("finance", "/finance", "Финансы"), ("pnl", "/pnl", "Прибыли и убытки"),
        ("phone", "/phone", "Как на телефоне")]

BASE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="theme-color" content="#ffffff"><meta name="color-scheme" content="light">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<link rel="manifest" href="/manifest.webmanifest"><link rel="icon" type="image/png" href="/icon-192.png?v=3"><link rel="apple-touch-icon" href="/apple-touch-icon.png?v=3">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="COSTERA"><meta name="apple-mobile-web-app-status-bar-style" content="default">
<title>COSTERA</title>
<style>
:root{--bg:#eef2f6;--card:#fff;--text:#13293d;--muted:#66788c;--line:#e1e8ef;--brand:#0e9e95;--brand2:#0b7f78;--navy:#102536;--field:#f7f9fb;
--ok:#14783f;--okbg:#e0f4e8;--warn:#8a5a00;--warnbg:#fff1cf;--bad:#b3261e;--badbg:#fde7e5;--shadow:0 1px 2px #10253610,0 4px 14px #10253608}
@media(prefers-color-scheme:dark){:root{--bg:#0b1118;--card:#151e28;--text:#e8eef4;--muted:#93a1b2;--line:#243140;--brand:#27c2b8;--brand2:#1fa89f;--field:#0f1720;
--ok:#5cd08a;--okbg:#12301f;--warn:#f0c15a;--warnbg:#392f12;--bad:#ff8a80;--badbg:#3a1a18;--shadow:none}}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--text);font:16px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,system-ui,sans-serif}
a,button,summary,label{touch-action:manipulation}a{color:var(--brand)}
.top{background:var(--navy);padding-top:env(safe-area-inset-top);position:sticky;top:0;z-index:30}
.top-in{max-width:1100px;margin:0 auto;display:flex;align-items:center;gap:18px;padding:10px 16px}
.logo{display:flex;align-items:center;gap:10px;font-weight:850;letter-spacing:.08em;color:#fff;text-decoration:none;font-size:16px}
.logo span{width:30px;height:30px;display:block}.dnav{display:flex;gap:2px;flex:1;overflow-x:auto;scrollbar-width:none}
.dnav a{color:#c4d2df;text-decoration:none;padding:8px 12px;border-radius:10px;font-weight:600;font-size:14px;white-space:nowrap}
.dnav a.on{background:#ffffff22;color:#fff}.out{color:#9fb3c6;font-size:14px;text-decoration:none}
.wrap{max-width:1100px;margin:0 auto;padding:16px 16px 40px}
.ph{margin:4px 0 16px}.ph h1{font-size:28px;margin:0;letter-spacing:-.025em;line-height:1.15}.ph p{margin:4px 0 0;color:var(--muted)}
h1{font-size:26px;margin:4px 0 14px;letter-spacing:-.025em;line-height:1.15}h2{font-size:17px;margin:0 0 10px}.muted{color:var(--muted)}small{font-size:12.5px}
.card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:16px;margin-bottom:14px;box-shadow:var(--shadow)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:14px}.grid .card{margin:0}
.metric small{display:block;color:var(--muted);font-weight:600}.metric b{font-size:22px;letter-spacing:-.02em;display:block;margin-top:2px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:14px}.two>.card{margin:0}
label{display:block;font-size:12.5px;color:var(--muted);font-weight:650}
input,select,textarea{display:block;width:100%;margin-top:5px;font:inherit;font-size:16px;color:var(--text);background:var(--field);border:1px solid var(--line);
border-radius:12px;padding:11px 13px;min-height:48px;-webkit-appearance:none;appearance:none}
select{padding-right:36px;background-image:linear-gradient(45deg,transparent 50%,var(--muted) 50%),linear-gradient(135deg,var(--muted) 50%,transparent 50%);
background-position:calc(100% - 20px) 21px,calc(100% - 14px) 21px;background-size:6px 6px;background-repeat:no-repeat}
input:focus,select:focus,textarea:focus{outline:2px solid var(--brand);border-color:transparent}
.btn,button{display:inline-flex;align-items:center;justify-content:center;gap:8px;border:0;background:var(--brand);color:#fff;font:inherit;font-weight:700;
border-radius:13px;padding:0 20px;min-height:48px;cursor:pointer;text-decoration:none}.btn:active,button:active{background:var(--brand2)}
.btn.sec{background:transparent;color:var(--brand);border:1px solid var(--line)}.btn.bad{background:var(--badbg);color:var(--bad)}.btn.sm{min-height:36px;padding:0 13px;font-size:14px}
.btn.full{width:100%}button[disabled]{opacity:.45}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:end}.row>*{flex:1;min-width:140px}.row>button{flex:none}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 14px}
.chip{display:inline-flex;align-items:center;min-height:38px;padding:0 15px;border-radius:999px;background:var(--card);border:1px solid var(--line);color:var(--text);
text-decoration:none;font-weight:650;font-size:14px}.chip.on{background:var(--brand);border-color:var(--brand);color:#fff}
.pill{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:700;background:var(--line);color:var(--muted);white-space:nowrap}
.pill.ok{background:var(--okbg);color:var(--ok)}.pill.warn{background:var(--warnbg);color:var(--warn)}.pill.bad{background:var(--badbg);color:var(--bad)}
.note{border-radius:14px;padding:12px 14px;margin-bottom:14px}.note.ok{background:var(--okbg);color:var(--ok)}.note.warn{background:var(--warnbg);color:var(--warn)}.note.err{background:var(--badbg);color:var(--bad)}
.table{overflow-x:auto}table{border-collapse:collapse;width:100%;min-width:560px}th,td{text-align:left;padding:10px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}.cards .card{margin:0}
.scard{display:block;color:inherit;text-decoration:none}.scard:active{transform:scale(.99)}
.sh{display:flex;justify-content:space-between;align-items:center;gap:8px}.sh b{font-size:18px}
.sn{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:12px 0 4px}.sn small{display:block;color:var(--muted)}.sn b{font-size:16px;font-variant-numeric:tabular-nums}
.flags{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
.list a,.list div.li{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:15px 4px;border-bottom:1px solid var(--line);color:var(--text);text-decoration:none;font-weight:600;min-height:54px}
.list a:last-child{border-bottom:0}.list a span.arr{color:var(--muted)}
.check{display:flex;gap:10px;align-items:flex-start;padding:7px 0}.check i{font-style:normal;width:22px;text-align:center}
.empty{text-align:center;padding:30px 12px;color:var(--muted)}.empty b{display:block;color:var(--text);font-size:17px;margin-bottom:4px}
.kv{display:grid;grid-template-columns:1fr auto;gap:2px 12px;font-size:15px}.kv dt{color:var(--muted)}.kv dd{margin:0;text-align:right;font-weight:650}
.bar{height:10px;background:var(--line);border-radius:9px;overflow:hidden}.bar i{display:block;height:100%;background:var(--brand)}
details.card summary{cursor:pointer;font-weight:700}
.actionbar{position:sticky;bottom:12px;z-index:20;display:flex;align-items:center;gap:14px;background:var(--card);border:1px solid var(--line);
border-radius:18px;padding:12px 14px;box-shadow:0 6px 24px #10253630;margin-top:10px}
.actionbar .tot{flex:1;min-width:0}.actionbar .tot b{font-size:20px;display:block;line-height:1.1}.actionbar .tot span{font-size:12.5px;color:var(--muted)}.actionbar .tot span.bad{color:var(--bad);font-weight:700}
.busy{position:fixed;inset:0;z-index:2000;background:#ffffffb3;-webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px);display:none;align-items:center;justify-content:center;flex-direction:column;color:#151515;text-align:center;padding:24px;font-size:15px;font-weight:600}
.busy.on{display:flex}.spin{width:34px;height:34px;box-sizing:border-box;border-radius:50%;border:3px solid #15151522;border-top-color:#151515;animation:sp .8s linear infinite}@keyframes sp{to{transform:rotate(360deg)}}
#busyText:not(:empty){margin-top:18px}
.tabs{display:none}
@media(max-width:820px){
 .dnav,.out{display:none}.top-in{justify-content:center;padding:9px 16px}
 .wrap{padding:14px 14px calc(120px + env(safe-area-inset-bottom))}.ph h1{font-size:26px}
 .two{grid-template-columns:1fr}.cards{grid-template-columns:1fr}
 .tabs{display:flex;position:fixed;left:0;right:0;bottom:0;z-index:1000;background:var(--navy);border-top:1px solid #ffffff1f;
  padding:6px 6px calc(6px + env(safe-area-inset-bottom))}
 .tabs a{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;min-height:52px;padding:6px 2px;border-radius:13px;
  color:#9fb3c6;text-decoration:none;font-size:11px;font-weight:650}
 .tabs svg{width:25px;height:25px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
 .tabs a.on{color:#fff;background:#ffffff1c}.tabs a.on svg{stroke:#27c2b8}
 .actionbar{bottom:calc(72px + env(safe-area-inset-bottom))}
}

/* Dashboard: compact period control and cash-shift ledger */
.desk-head{display:flex;align-items:flex-end;justify-content:space-between;gap:14px}
.desk-head .ph,.desk-head h1{margin-bottom:0}
.period-switch{display:flex;align-items:center;gap:3px;padding:3px;border:1px solid #e8e8e8;border-radius:8px;white-space:nowrap}
.period-switch a{padding:5px 8px;border-radius:5px;text-decoration:none;color:#777;font-size:12px;font-weight:600}
.period-switch a.on{background:#171717;color:#fff}
.desk-summary{margin:28px 0 34px;border-top:1px solid #e7e7e7;border-bottom:1px solid #e7e7e7}
.desk-total{padding:20px 0 22px}
.desk-total small,.desk-breakdown small{display:block;color:#858585;font-size:10px;letter-spacing:.08em}
.desk-total strong{display:block;font-size:34px;line-height:1.2;letter-spacing:-.02em;margin:5px 0}
.desk-total>span{font-size:12px;color:#858585}
.desk-breakdown{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));border-top:1px solid #e7e7e7}
.desk-breakdown>div{padding:13px 10px 15px 0;min-width:0}
.desk-breakdown>div+div{border-left:1px solid #e7e7e7;padding-left:12px}
.desk-breakdown b{display:block;font-size:16px;letter-spacing:-.05em;margin-top:5px;overflow-wrap:anywhere}
.desk-section-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:8px}
.desk-section-head h2{margin:0;font-size:18px}
.desk-section-head a{font-size:12px;color:#777;text-decoration:none;white-space:nowrap}
.desk-shift{display:block;color:#171717;text-decoration:none;padding:16px 0 15px;border-bottom:1px solid #e9e9e9}
.desk-shift-top{display:flex;align-items:baseline;justify-content:space-between;gap:10px}
.desk-shift-top>div{display:flex;align-items:baseline;gap:9px;min-width:0}
.desk-shift-top>div b{font-size:14px;white-space:nowrap}
.desk-shift-top>div span{font-size:11px;color:#858585;white-space:nowrap}
.desk-shift-top>strong{font-size:15px;white-space:nowrap;letter-spacing:-.04em}
.desk-shift-bar{height:6px;background:#ededed;border-radius:10px;overflow:hidden;margin:11px 0 9px}
.desk-shift-bar i{display:block;height:100%;background:#171717;border-radius:10px}
.desk-shift-pay{display:flex;gap:12px;flex-wrap:wrap;color:#858585;font-size:10px}
.desk-shift-pay b{color:#333;font-weight:500}
.desk-shift-bottom{display:flex;align-items:center;gap:9px;margin-top:9px;min-height:18px}
.desk-shift-bottom .pill{font-size:9px;padding:2px 6px}
.desk-diff{font-size:10px;color:#b3261e}
.desk-arrow{margin-left:auto;color:#999;font-size:18px;line-height:12px}
@media(max-width:820px){
 .desk-head{align-items:center}
 .desk-head .ph h1{font-size:25px}
 .desk-head .ph p{font-size:11px}
 .period-switch{flex-shrink:0}
 .desk-summary{margin:22px 0 29px}
 .desk-total strong{font-size:32px}
 .desk-breakdown b{font-size:14px}
 .desk-shift-top>strong{font-size:14px}
 .desk-shift-pay{gap:9px}
}

body.bare .wrap{max-width:420px;padding-top:12vh}

/* COSTERA · iPhone-first visual system */
:root{color-scheme:light;--bg:#fff;--card:#fff;--text:#171717;--muted:#777;--line:#e7e7e7;--brand:#171717;--brand2:#333;--navy:#fff;--field:#fafafa;
--ok:#16833d;--okbg:#eaf6ed;--warn:#936200;--warnbg:#fff5db;--bad:#c43a32;--badbg:#fff0ef;--shadow:none}
@media(prefers-color-scheme:dark){:root{color-scheme:light;--bg:#fff;--card:#fff;--text:#171717;--muted:#777;--line:#e7e7e7;--brand:#171717;--brand2:#333;--navy:#fff;--field:#fafafa;--ok:#16833d;--okbg:#eaf6ed;--warn:#936200;--warnbg:#fff5db;--bad:#c43a32;--badbg:#fff0ef;--shadow:none}}
body{background:#fff;color:#171717;font-family:Inter,-apple-system,"Segoe UI",sans-serif;font-size:14px;line-height:1.5;letter-spacing:-.025em}
.top{background:#fff;border-bottom:1px solid #ededed}
.top-in{max-width:760px;padding:15px 20px}
.logo{color:#111;font-size:17px;letter-spacing:.14em;font-weight:700}
.logo span{width:30px;height:30px}
.logo svg{display:block}
.wrap{max-width:760px;padding:22px 20px 120px}
.ph{margin:10px 0 24px}.ph h1,h1{font-family:Inter,sans-serif;font-weight:700;letter-spacing:-.02em;color:#111}
.ph h1{font-size:30px}.ph p{font-size:13px;color:#777}
.ph{text-align:center}.desk-head .ph{text-align:left}
h2{font-size:16px;letter-spacing:-.04em}
.card{border:0;border-bottom:1px solid var(--line);border-radius:0;padding:17px 0;margin:0 0 10px}
.grid{gap:0;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.grid .card{padding:16px 10px;border:0;border-right:1px solid var(--line)}
.grid .card:last-child{border-right:0}
.metric small,label,th{font-family:Inter,sans-serif;text-transform:uppercase;letter-spacing:.04em;font-size:10px;color:#777}
.metric b{font-size:25px;font-weight:700;letter-spacing:-.06em}
input,select,textarea{background:#fff;border:1px solid #dedede;border-radius:8px;font-family:inherit;font-size:14px;min-height:48px}
input:focus,select:focus,textarea:focus{outline:1px solid #111;border-color:#111}
.btn,button{background:#171717;color:#fff;border-radius:9px;font-family:inherit;font-size:13px;font-weight:600;letter-spacing:-.02em}
.btn:active,button:active{background:#444}
.btn.sec{color:#171717;border:1px solid #ddd;background:#fff}
.chip{border-radius:7px;background:#fff;border:1px solid #ddd;font-family:inherit}
.chip.on{background:#171717;border-color:#171717}
.pill{border-radius:4px}
.table{overflow-x:auto}table{min-width:520px}th,td{padding:12px 7px;border-bottom:1px solid #ececec}
th{font-size:10px}.list a,.list div.li{min-height:56px;font-weight:500}
.actionbar{border-radius:14px;border:1px solid #e7e7e7;background:#fff;box-shadow:0 8px 28px #00000012}
.tabs{display:none}
@media(max-width:820px){
 .dnav,.out{display:none}.top-in{justify-content:flex-start;padding:12px 20px}
 .wrap{padding:18px 20px calc(116px + env(safe-area-inset-bottom))}
 .ph h1{font-size:29px}
 .tabs{display:flex;position:fixed;left:18px;right:18px;bottom:calc(12px + env(safe-area-inset-bottom));z-index:1000;
  align-items:center;justify-content:space-around;gap:5px;background:rgba(255,255,255,.94);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);
  border:1px solid #ededed;border-radius:999px;padding:7px;box-shadow:0 8px 30px #00000016}
 .tabs a{flex:1;display:flex;align-items:center;justify-content:center;min-height:54px;padding:8px 3px;border-radius:999px;
  color:#171717;text-decoration:none;font-size:0;font-weight:600}
 .tabs a span{display:none}
 .tabs svg{width:27px;height:27px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
 .tabs a.on{background:#252525;color:#fff}
 .tabs a.on svg{stroke:#fff}
 .actionbar{bottom:calc(84px + env(safe-area-inset-bottom))}
 .top{position:sticky;top:0;z-index:30;background:#fff!important;backdrop-filter:none!important;-webkit-backdrop-filter:none!important;isolation:isolate}
 .top{padding-top:env(safe-area-inset-top)!important;background:#fff!important}
 .top-in{padding-top:10px!important;padding-bottom:10px!important}
 .logo{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif!important;font-weight:800!important;letter-spacing:.18em!important;text-rendering:geometricPrecision!important;-webkit-font-smoothing:antialiased!important;transform:translateZ(0)}
 .logo,.logo *{filter:none!important;opacity:1!important;backdrop-filter:none!important;-webkit-backdrop-filter:none!important;text-shadow:none!important;image-rendering:auto}
 .logo span svg{display:block;width:30px;height:30px}
 .tabs{position:fixed!important;left:10px!important;right:10px!important;width:auto!important;bottom:max(10px,calc(env(safe-area-inset-bottom) - 8px))!important;z-index:1000!important;box-sizing:border-box!important;height:92px!important;min-height:92px!important;padding:6px!important;display:flex!important;align-items:center!important;gap:3px!important;border:1px solid #e7e7e7!important;border-radius:46px!important;background:rgba(255,255,255,.90)!important;backdrop-filter:blur(18px) saturate(1.15)!important;-webkit-backdrop-filter:blur(18px) saturate(1.15)!important;box-shadow:0 5px 24px #00000012!important;transform:translateZ(0)!important}
 .tabs a{box-sizing:border-box!important;min-height:78px!important;height:78px!important;flex:1 1 0!important;display:flex!important;align-items:center!important;justify-content:center!important;padding:5px 2px!important;border-radius:40px!important;color:#171717!important;background:transparent!important}
 .tabs a.on{background:#222!important;color:#fff!important}
 .tabs a.on svg{stroke:#fff!important}
 .tabs svg{width:25px!important;height:25px!important;stroke:currentColor!important}
 .desk-accordion>summary:after{content:none!important}
 .desk-accordion-icon{display:flex;align-items:center;justify-content:center;width:28px;height:28px;color:#777;transition:transform .2s ease}
 .desk-accordion-icon svg{width:21px;height:21px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
 .desk-accordion[open] .desk-accordion-icon{transform:rotate(180deg)}
 .grid{grid-template-columns:repeat(3,minmax(0,1fr))}
}
body.bare .wrap{max-width:420px;padding-top:12vh}

/* Верхнее меню на компьютере: все разделы видны, переносятся на вторую строку */
@media(min-width:821px){
 .top-in{max-width:1100px;flex-wrap:wrap}
 .dnav{flex-wrap:wrap;overflow:visible}
 .dnav a,.out{color:#555}
 .dnav a:hover{background:#f2f2f2}
 .dnav a.on{background:#171717;color:#fff}
}

/* Нижняя панель как в iOS: на одном месте на всех страницах */
@media(max-width:820px){
 .tabs{left:21px!important;right:21px!important;bottom:max(12px,calc(env(safe-area-inset-bottom) - 13px))!important;
  height:62px!important;min-height:62px!important;padding:4px!important;border-radius:31px!important}
 .tabs a{height:52px!important;min-height:52px!important;border-radius:26px!important}
 .wrap{padding-bottom:calc(100px + env(safe-area-inset-bottom))}
 .actionbar{bottom:calc(82px + env(safe-area-inset-bottom))}
}
/* iPhone с экрана «Домой»: на короткой странице окно считается ниже экрана, и панель поднимается */
@media(display-mode:standalone) and (max-width:820px){html{min-height:calc(100% + env(safe-area-inset-top))}}

/* Нижняя панель непрозрачная и без анимации перехода: иначе на iPhone она моргает */
@media(max-width:820px){.tabs{background:#fff!important;backdrop-filter:none!important;-webkit-backdrop-filter:none!important;transform:none!important}}

/* светлая нижняя панель: белый ползунок переезжает к выбранному разделу */
@media(max-width:820px){
 .tabs{background:#f2f2f2!important}
 .tabs:before{content:"";position:absolute;top:4px;left:4px;height:52px;width:calc((100% - 8px - (var(--n) - 1) * 3px) / var(--n));border-radius:26px;background:#fff;box-shadow:0 1px 6px #0000001f;opacity:0;transition:transform .32s cubic-bezier(.34,1.25,.5,1)}
 .tabs:has(a.on):before{opacity:1}
 .tabs:has(a:nth-child(2).on):before{transform:translateX(calc(100% + 3px))}
 .tabs:has(a:nth-child(3).on):before{transform:translateX(calc(200% + 6px))}
 .tabs:has(a:nth-child(4).on):before{transform:translateX(calc(300% + 9px))}
 .tabs:has(a:nth-child(5).on):before{transform:translateX(calc(400% + 12px))}
 .tabs:has(a:nth-child(6).on):before{transform:translateX(calc(500% + 15px))}
 .tabs a{position:relative;-webkit-tap-highlight-color:transparent}
 .tabs a.on{background:transparent!important;color:#151515!important}
 .tabs a.on svg{stroke:#151515!important}
}

/* iOS размывает самый верх экрана: шапку держим ниже этой зоны и не прилепляем при прокрутке */
@media(max-width:820px){
 .top{position:relative!important}
 .logo{transform:none!important}
}
@media(display-mode:standalone) and (max-width:820px){.top{padding-top:calc(env(safe-area-inset-top) + 16px)!important}}
.top .place{margin-left:auto;font-size:13px;font-weight:700;color:inherit;text-decoration:none;white-space:nowrap;max-width:45vw;overflow:hidden;text-overflow:ellipsis;padding:6px 10px;border:1px solid #8884;border-radius:999px}
input,select,textarea{font-size:16px!important}
html,body{touch-action:pan-x pan-y;-webkit-text-size-adjust:100%;text-size-adjust:100%}

/* Шапка: только название; заведение на телефоне выбирают в «Профиле» */
.logo .word{display:block;height:19px;width:auto;overflow:visible}
.top .place{border:0;padding:0;font-size:14px;color:#555}
@media(max-width:820px){.top .top-in{justify-content:center}.top .place{display:none}
.logo .word{height:21px}.top .top-in{padding-top:22px!important;padding-bottom:12px!important}}
input[type=number]{-moz-appearance:textfield}input[type=number]::-webkit-inner-spin-button,input[type=number]::-webkit-outer-spin-button{-webkit-appearance:none;margin:0}
[hidden]{display:none!important}
.upl{display:grid;gap:10px;margin-bottom:22px}
.upl label.shot,.upl label.gal{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;margin:0;cursor:pointer;text-transform:none;letter-spacing:0;font-weight:600}
.upl label.shot{min-height:168px;border-radius:24px;background:#151515;color:#fff;font-size:18px}
.upl label.shot svg{width:40px;height:40px;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linejoin:round}
.upl label.gal{min-height:56px;border:1px solid #dcdcdc;border-radius:16px;font-size:16px;color:#151515}
.upl .lnk{display:flex;align-items:center;justify-content:center;min-height:44px;color:#151515;font-size:15px;font-weight:500}
.upl .thumbs{display:grid;grid-template-columns:repeat(auto-fill,minmax(88px,1fr));gap:8px}.upl .thumbs:empty{display:none}
.upl .thumbs img{width:100%;aspect-ratio:3/4;object-fit:cover;border-radius:10px}
.upl button[disabled]{display:none}

/* Свой список выбора вместо системного */
.sel-native{position:absolute!important;width:1px!important;height:1px!important;min-height:0!important;opacity:0;pointer-events:none;margin:0!important;padding:0!important}
.sel-btn{display:flex;width:100%;margin-top:5px;justify-content:space-between;gap:10px;min-height:48px;padding:0 14px;background:#fff!important;color:#151515;border:1px solid #dcdcdc;border-radius:12px;font-size:16px;font-weight:500;text-align:left;text-transform:none;letter-spacing:0}
.sel-btn span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.sel-btn:after{content:"";flex:none;width:7px;height:7px;border-right:2px solid #777;border-bottom:2px solid #777;transform:rotate(45deg);margin-top:-4px}
.pick-back{position:fixed;inset:0;z-index:1500;background:#0006;display:flex;align-items:flex-end;justify-content:center}
.pick-box{width:100%;max-width:520px;height:75%;display:flex;flex-direction:column;background:#fff;border-radius:22px 22px 0 0;padding:14px 16px 0;text-transform:none;letter-spacing:0}
@media(min-width:821px){.pick-back{align-items:center}.pick-box{border-radius:22px;padding-bottom:10px}}
.pick-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;font-size:18px;font-weight:700;color:#151515}
.pick-head button{min-height:36px;padding:0 4px;background:none!important;color:#777;font-size:14px}
.pick-box input{margin:0 0 6px;flex:none;background:#f2f2f2;border-color:transparent}
.pick-list{overflow-y:auto;overscroll-behavior:contain;flex:1;padding-bottom:env(safe-area-inset-bottom)}
.pick-list button{display:flex;width:100%;justify-content:space-between;text-align:left;min-height:50px;padding:10px 12px;background:none!important;color:#151515;border-bottom:1px solid #eee;border-radius:0;font-size:15px;font-weight:500}
.pick-group{padding:14px 4px 4px;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#888}
.pick-list button.on{background:#ececec!important;font-weight:700;border-radius:12px;border-color:transparent}
.pick-search{display:flex;gap:8px;margin-bottom:6px;flex:none}.pick-search input{flex:1;min-width:0;margin:0!important}.pick-box .pick-add{flex:none;width:48px;min-height:48px;padding:0;margin-left:auto;display:flex;align-items:center;justify-content:center;background:#151515!important;color:#fff;border-radius:12px;font-size:26px;font-weight:400;line-height:1}.pick-group{padding-left:12px!important}
dialog.sheet{width:min(440px,calc(100vw - 32px));border:0;border-radius:22px;padding:20px;color:#151515}dialog.sheet::backdrop{background:#0006}
/* Кнопка «Назад»: серый круг с уголком */
.bk{height:40px;margin:0 0 14px}
.bk a{display:flex;align-items:center;justify-content:center;width:40px;height:40px;border-radius:50%;background:#f2f2f2;border:1px solid #e8e8e8;font-size:0;text-decoration:none}
.bk a:before{content:"";width:10px;height:10px;margin-left:4px;border-left:2px solid #141414;border-bottom:2px solid #141414;transform:rotate(45deg)}
/* Телефон: шапки COSTERA нет */
@media(max-width:820px){
 .top{display:none}
 .wrap{padding-top:calc(env(safe-area-inset-top) + 16px)}
 .bk a{position:fixed;left:14px;top:calc(env(safe-area-inset-top) + 14px);z-index:40}
 .wrap:has(.bk)>.note:first-child{margin-top:54px}
}
.tabseg{display:flex;gap:2px;padding:4px;margin:0 0 16px;background:#f2f2f2;border-radius:14px}
.tabseg a{flex:1;display:flex;align-items:center;justify-content:center;text-align:center;min-height:40px;padding:4px;border-radius:11px;color:#666;text-decoration:none;font-size:12.5px;font-weight:600;line-height:1.2}
.tabseg a.on{background:#fff;color:#151515;box-shadow:0 1px 4px #0000001a}
.tabseg.big{position:relative;display:grid;grid-template-columns:1fr 1fr;gap:0;border-radius:999px}
.tabseg.big:before{content:"";position:absolute;top:4px;bottom:4px;left:4px;width:calc(50% - 4px);border-radius:999px;background:#fff;box-shadow:0 1px 6px #0000001f;transition:transform .32s cubic-bezier(.34,1.25,.5,1)}
.tabseg.big:has(a+a.on):before{transform:translateX(100%)}
.tabseg.big a{position:relative;min-height:48px;border-radius:999px;font-size:min(16px,4.2vw);padding:0 2px;white-space:nowrap;font-weight:700;transition:color .25s;-webkit-tap-highlight-color:transparent}
.tabseg.big a.on{background:none;box-shadow:none}
.desk-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;margin:0 0 20px}.desk-head h1{margin:0;font-size:28px;white-space:nowrap}
.period{position:relative;flex:none}
.period>summary{list-style:none;display:flex;align-items:center;gap:7px;min-height:40px;padding:0 12px;border-radius:999px;background:#151515;color:#fff;font-size:13px;font-weight:600;cursor:pointer;white-space:nowrap}
.period>summary::-webkit-details-marker{display:none}
.period svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}.period summary svg.chev{width:13px;height:13px;transition:transform .2s}.period[open] summary svg.chev{transform:rotate(180deg)}
.period-panel{position:absolute;right:0;top:calc(100% + 8px);z-index:50;width:min(280px,calc(100vw - 40px));padding:8px;background:#fff;border:1px solid #ececec;border-radius:20px;box-shadow:0 16px 44px #00000024}
.period-panel a{display:flex;gap:12px;align-items:center;min-height:44px;padding:0 12px;border-radius:12px;color:#151515;text-decoration:none;font-size:15px;font-weight:500}
.period-panel a.on{background:#ececec;font-weight:700}
.cal{height:auto;max-height:92%;overflow-y:auto;padding-bottom:calc(14px + env(safe-area-inset-bottom))}
.cal-nav{display:flex;align-items:center;justify-content:space-between;margin:2px 0 8px;color:#151515;font-size:16px}
.cal-nav button{width:42px;min-height:42px;padding:0;border-radius:999px;background:#f2f2f2!important;color:#151515;font-size:22px}
.cal-grid{display:grid;grid-template-columns:repeat(7,1fr);row-gap:2px;text-align:center}
.cal-wd{font-size:11px;color:#999;padding:4px 0}
.cal button.cal-day{width:100%;min-height:42px;padding:0;border-radius:12px;background:none!important;color:#151515;font-size:15px;font-weight:500;border:1px solid transparent}
.cal button.cal-day.now{border-color:#151515}.cal button.cal-day.on{background:#151515!important;color:#fff;font-weight:700}
.cal-foot{margin-top:10px}
.cal-time{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}.cal .cal-time input{width:110px;margin:0;text-align:center;font-size:17px}
.cal-ok{width:100%;min-height:50px}
.dates{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:center;gap:8px;margin-top:8px;padding:10px 4px 4px;border-top:1px solid #eee}
.dates .date-btn{min-height:42px;padding:0 8px;font-size:14px;font-weight:600;gap:4px}.dates .date-btn:after{display:none}.dates .date-btn{justify-content:center}.dates>button{grid-column:1/-1;min-height:44px}.dates .date-btn{margin:0}.dates .dash{color:#999;font-size:16px}
.period.wide{margin:0 0 14px}.period.wide>summary{justify-content:center;min-height:48px;font-size:15px}.period.wide .period-panel{left:0;right:0;width:auto}
/* Галочки в стиле сайта: общий appearance:none делал отметку невидимой */
input[type=checkbox]{-webkit-appearance:none;appearance:none;flex:none;width:22px!important;height:22px!important;min-height:0!important;margin:0!important;padding:0!important;border:1.5px solid #bbb!important;border-radius:7px!important;background:#fff center/14px 14px no-repeat!important;cursor:pointer}
input[type=checkbox]:checked{border-color:#151515!important;background:#151515 url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='white' stroke-width='3.5' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M5 12.5l4.5 4.5L19 7'/%3E%3C/svg%3E") center/14px 14px no-repeat!important}
.agree{display:flex;align-items:center;gap:10px;margin-top:4px;font-size:15px!important;font-weight:500;text-transform:none!important;letter-spacing:0!important;color:#151515!important}
/* строка поиска везде одна: полупрозрачная капсула с лупой */
input[type=search],.pick-box .pick-search input{-webkit-appearance:none;appearance:none;height:48px;border:1px solid rgba(128,128,128,.14)!important;border-radius:999px!important;background:rgba(128,128,128,.06) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23b0b0b0' stroke-width='2' stroke-linecap='round'%3E%3Ccircle cx='11' cy='11' r='7'/%3E%3Cpath d='m20 20-3.8-3.8'/%3E%3C/svg%3E") no-repeat 17px 50%/18px!important;padding-left:45px!important}
input[type=search]::placeholder,.pick-box .pick-search input::placeholder{color:#b0b0b0;opacity:1}
/* плавность: меню периода, окна выбора и фильтры */
.period-panel a{position:relative}.period-panel a.on{background:transparent}
.period-pill{position:absolute;left:8px;right:8px;top:0;border-radius:12px;background:#ececec;pointer-events:none;transition:transform .32s cubic-bezier(.34,1.25,.5,1),opacity .2s}
.period[open] .period-panel{animation:drop .22s ease-out;transform-origin:top center}
@keyframes drop{from{opacity:0;transform:translateY(-8px) scale(.96)}}
.pick-back{animation:fade .2s ease-out}.pick-box{animation:rise .3s cubic-bezier(.3,1.15,.5,1)}
@keyframes fade{from{opacity:0}}@keyframes rise{from{transform:translateY(60px);opacity:0}}
a.chip{transition:background .25s,color .25s,border-color .25s}
@media(prefers-reduced-motion:reduce){.period-pill{transition:none}.period[open] .period-panel,.pick-back,.pick-box{animation:none}}
/* кнопки: круглые, крупные и не слипаются */
.btn{border-radius:999px!important}
.btn.full,.btn.full.sec{display:flex;align-items:center;justify-content:center;width:100%;min-height:54px;font-size:16px;font-weight:700}
form+.btn,.btn+.btn{margin-top:10px!important}
.upl .shot{border-radius:24px;min-height:190px}
.upl-row{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.upl-row label,.upl-row a{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;min-height:108px;margin:0;border:1px solid #ececec;border-radius:20px;color:#151515;font-size:15px!important;font-weight:700;text-transform:none!important;letter-spacing:0!important;text-align:center;text-decoration:none;cursor:pointer}
.upl-row svg{width:30px;height:30px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.upl-file{display:flex;align-items:center;max-width:100%;padding:10px 14px;border-radius:999px;background:#f2f2f2;font-size:13px;font-weight:600;overflow-wrap:anywhere}
@media(max-width:820px){.tabs a svg{width:27px!important;height:27px!important}}
.tabs,.tabs a{-webkit-touch-callout:none;-webkit-user-select:none;user-select:none;touch-action:none}
.tabs a{transition:transform .25s ease}.tabs.edit:before{opacity:0!important}
.tabs a.drag{transition:none;z-index:2;background:#ffffff!important;box-shadow:0 6px 18px #00000038!important}
</style></head><body class="{{ 'bare' if bare }}">
{% if not bare %}<header class="top"><div class="top-in"><a class="logo" href="/desk">{{ wordmark|safe }}</a>
<nav class="dnav">{% for k,u,l in dnav %}<a href="{{ u }}" class="{{ 'on' if k==active }}">{{ l }}</a>{% endfor %}</nav><a class="place" href="/places">{{ place_name() }} ▾</a><a class="out" href="/logout">Выйти</a></div></header>{% endif %}
<main class="wrap">{% for kind,text in flashes() %}<div class="note {{ kind }}">{{ text }}</div>{% endfor %}
{% block content %}{% endblock %}</main>
{% if not bare %}<nav class="tabs" style="--n:{{ tabs|length }}">{% for k,u,l in tabs %}<a href="{{ u }}" class="{{ 'on' if k==tab }}"><svg viewBox="0 0 24 24">{{ tab_icons[k]|safe }}</svg><span>{{ l }}</span></a>{% endfor %}</nav>{% endif %}
<script>
/* запуск приложения с экрана «Домой» всегда начинается со стола */
(function(){try{var app=navigator.standalone||matchMedia('(display-mode: standalone)').matches;
if(app&&!sessionStorage.getItem('opened')){sessionStorage.setItem('opened','1');
if(!document.referrer&&['/shifts','/invoices','/inventory','/menu'].indexOf(location.pathname)>-1)location.replace('/desk');}}catch(e){}})();
/* свой порядок значков: удержать и перетащить; запоминается на этом телефоне */
(function(){var nav=document.querySelector('nav.tabs');if(!nav)return;
function links(){return Array.prototype.slice.call(nav.querySelectorAll('a'));}
function key(a){return a.getAttribute('href');}
try{JSON.parse(localStorage.getItem('tabOrder')||'[]').forEach(function(h){links().forEach(function(a){if(key(a)===h)nav.appendChild(a);});});}catch(e){}
var timer,item,x0,y0,dragging=false,skip=false;
links().forEach(function(a){a.draggable=false;});
function move(el,fn){var was=el.offsetLeft;fn();el.style.transition='none';el.style.transform='translateX('+(was-el.offsetLeft)+'px)';el.offsetWidth;el.style.transition='';el.style.transform='';}
nav.addEventListener('pointerdown',function(e){var a=e.target.closest('a');if(!a||e.button)return;skip=false;item=a;x0=e.clientX;y0=e.clientY;
timer=setTimeout(function(){dragging=true;nav.classList.add('edit');item.classList.add('drag');if(navigator.vibrate)navigator.vibrate(15);},450);});
window.addEventListener('pointermove',function(e){if(!item)return;
if(!dragging){if(Math.abs(e.clientX-x0)>10||Math.abs(e.clientY-y0)>10){clearTimeout(timer);item=null;}return;}
e.preventDefault();var dx=e.clientX-x0,prev=item.previousElementSibling,next=item.nextElementSibling,step=item.offsetWidth+3;
if(prev&&dx<-step/2){move(prev,function(){nav.insertBefore(prev,item.nextSibling);});x0-=step;dx+=step;}
else if(next&&dx>step/2){move(next,function(){nav.insertBefore(next,item);});x0+=step;dx-=step;}
item.style.transform='translateX('+dx+'px) scale(1.12)';},{passive:false});
function drop(){clearTimeout(timer);if(dragging){skip=true;item.classList.remove('drag');item.style.transform='';nav.classList.remove('edit');
try{localStorage.setItem('tabOrder',JSON.stringify(links().map(key)));}catch(e){}}dragging=false;item=null;}
window.addEventListener('pointerup',drop);window.addEventListener('pointercancel',drop);
nav.addEventListener('click',function(e){if(skip){skip=false;e.preventDefault();e.stopPropagation();}},true);
nav.addEventListener('contextmenu',function(e){e.preventDefault();});})();
</script>
<div class="busy" id="busy"><div class="spin"></div><div id="busyText"></div></div>
<script>
(function(){var b=document.getElementById('busy');
document.addEventListener('submit',function(e){var f=e.target;if(f.dataset.busy===undefined)return;document.getElementById('busyText').innerHTML=f.dataset.busy;b.classList.add('on');},true);
/* один раз на отправку: окно закрываем, чтобы загрузка не оказалась за ним, повторное нажатие не проходит */
window.addEventListener('submit',function(e){var f=e.target;if(e.defaultPrevented||(f.getAttribute('method')||'').toLowerCase()!=='post')return;
if(f.dataset.sent){e.preventDefault();return;}f.dataset.sent='1';
var d=f.closest('dialog');if(d){d.close();if(!f.hasAttribute('data-busy')){document.getElementById('busyText').textContent='';b.classList.add('on');}}});
window.addEventListener('pageshow',function(){b.classList.remove('on');document.querySelectorAll('form[data-sent]').forEach(function(f){delete f.dataset.sent;});});})();
/* фильтры-таблетки: сначала подсвечивается выбранная, потом открывается страница */
document.addEventListener('click',function(e){var a=e.target.closest('.chips a.chip');if(!a||e.defaultPrevented||e.metaKey||e.ctrlKey||e.shiftKey||a.classList.contains('on'))return;
e.preventDefault();a.parentNode.querySelectorAll('.chip').forEach(function(x){x.classList.remove('on');});a.classList.add('on');setTimeout(function(){location.href=a.href;},220);});
/* ползунок разделов: сначала переезжает, потом открывается страница */
document.addEventListener('click',function(e){var a=e.target.closest('.tabseg.big a');if(!a||e.metaKey||e.ctrlKey||e.shiftKey||a.classList.contains('on'))return;
e.preventDefault();var was=a.parentNode.querySelector('a.on');if(was)was.classList.remove('on');a.classList.add('on');
setTimeout(function(){location.href=a.href;},260);
window.addEventListener('pageshow',function(ev){if(ev.persisted){a.classList.remove('on');if(was)was.classList.add('on');}},{once:true});},true);
document.querySelectorAll('.tabs a,.dnav a').forEach(function(a){a.addEventListener('click',function(e){
if(e.metaKey||e.ctrlKey||e.shiftKey)return;
var was=a.parentNode.querySelector('a.on'),slide=a!==was&&a.parentNode.classList.contains('tabs');
a.parentNode.querySelectorAll('a').forEach(function(x){x.classList.remove('on');});a.classList.add('on');
if(!slide)return;e.preventDefault();setTimeout(function(){location.href=a.href;},260);
window.addEventListener('pageshow',function(ev){if(ev.persisted){a.classList.remove('on');if(was)was.classList.add('on');}},{once:true});});});
(function(){
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function open(title,items,current,search,done,extra){
var back=el('div','pick-back'),box=el('div','pick-box'),head=el('div','pick-head'),x=el('button','', 'Закрыть'),list=el('div','pick-list'),q=el('input');
x.type='button';head.appendChild(el('span','',title));head.appendChild(x);box.appendChild(head);
q.placeholder='Поиск';q.autocomplete='off';
var top=el('div','pick-search');if(search||extra){top.appendChild(q);box.appendChild(top);}
if(extra){var add=el('button','pick-add','+');add.type='button';add.setAttribute('aria-label',extra.text);add.title=extra.text;add.addEventListener('click',function(){close();extra.run();});top.appendChild(add);}
box.appendChild(list);back.appendChild(box);(document.querySelector('dialog[open]')||document.body).appendChild(back);
document.body.style.overflow='hidden';
function close(){back.remove();document.body.style.overflow='';}
function draw(){var f=q.value.trim().toLowerCase(),n=0,g='';list.textContent='';
items.forEach(function(it){if(n>=200||(f&&it.text.toLowerCase().indexOf(f)<0))return;n++;if(it.group&&it.group!==g){g=it.group;list.appendChild(el('div','pick-group',g));}var b=el('button',it.value===current?'on':'',it.text);b.type='button';
b.addEventListener('click',function(){close();done(it.value);});list.appendChild(b);});
if(!n)list.appendChild(el('p','muted','Ничего не найдено'));}
x.addEventListener('click',close);back.addEventListener('click',function(e){if(e.target===back)close();});q.addEventListener('input',draw);draw();}
function title(node,fallback){var l=node.closest('label');return (l&&l.firstChild&&l.firstChild.nodeType===3&&l.firstChild.textContent.trim())||fallback;}
window.enhanceSelects=function(root){root.querySelectorAll('select:not(.sel-native)').forEach(function(s){
var b=el('button','sel-btn'),t=el('span');b.type='button';b.appendChild(t);
function show(){var o=s.options[s.selectedIndex];t.textContent=o?o.text:'Выберите';}
s.classList.add('sel-native');s.tabIndex=-1;s.setAttribute('inert','');s.addEventListener('invalid',function(e){e.preventDefault();b.click();});s.parentNode.insertBefore(b,s.nextSibling);s.addEventListener('change',show);show();
b.addEventListener('click',function(e){e.preventDefault();
var items=Array.prototype.filter.call(s.options,function(o){return o.value;}).map(function(o){return {value:o.value,text:o.text,group:o.parentNode.tagName==='OPTGROUP'?o.parentNode.label:''};});
var extra=s.dataset.add&&{text:s.dataset.addText,run:function(){var d=document.getElementById(s.dataset.add);d.showModal();}};
open(title(s,'Выберите'),items,s.value,items.length>8,function(v){s.value=v;s.dispatchEvent(new Event('change',{bubbles:true}));},extra);});});};
window.enhanceSelects(document);
document.addEventListener('click',function(e){var l=e.target.closest('label');if(l&&l.querySelector('.sel-native')&&!e.target.closest('button'))e.preventDefault();});
/* Свой календарь вместо системного */
var MON=['Январь','Февраль','Март','Апрель','Май','Июнь','Июль','Август','Сентябрь','Октябрь','Ноябрь','Декабрь'],
MONG=['января','февраля','марта','апреля','мая','июня','июля','августа','сентября','октября','ноября','декабря'];
function iso(y,m,d){return y+'-'+('0'+(m+1)).slice(-2)+'-'+('0'+d).slice(-2);}
function nice(v){var p=v.split('-');return (+p[2])+' '+MONG[p[1]-1]+' '+p[0];}
function calendar(o){
var back=el('div','pick-back'),box=el('div','pick-box cal'),head=el('div','pick-head'),x=el('button','','Закрыть'),nav=el('div','cal-nav'),prev=el('button','','‹'),next=el('button','','›'),cap=el('b'),grid=el('div','cal-grid'),foot=el('div','cal-foot'),ok=el('button','cal-ok',o.ok||'Готово');
var from=o.from||'',now=new Date(),today=iso(now.getFullYear(),now.getMonth(),now.getDate()),base=(from||today).split('-'),y=+base[0],m=base[1]-1,time;
[x,prev,next,ok].forEach(function(b){b.type='button';});
head.appendChild(el('span','',o.title));head.appendChild(x);nav.appendChild(prev);nav.appendChild(cap);nav.appendChild(next);
box.appendChild(head);box.appendChild(nav);box.appendChild(grid);
if(o.time!==undefined){var l=el('label','cal-time','Время');time=el('input');time.value=o.time;time.inputMode='numeric';time.maxLength=5;time.placeholder='ЧЧ:ММ';
time.addEventListener('input',function(){var v=time.value.replace(/\\D/g,'').slice(0,4);time.value=v.length>2?v.slice(0,2)+':'+v.slice(2):v;draw();});l.appendChild(time);foot.appendChild(l);}
foot.appendChild(ok);box.appendChild(foot);back.appendChild(box);(document.querySelector('dialog[open]')||document.body).appendChild(back);document.body.style.overflow='hidden';
back.addEventListener('click',function(e){e.stopPropagation();});
function close(){back.remove();document.body.style.overflow='';}
function draw(){cap.textContent=MON[m]+' '+y;grid.textContent='';
['пн','вт','ср','чт','пт','сб','вс'].forEach(function(d){grid.appendChild(el('span','cal-wd',d));});
var skip=(new Date(y,m,1).getDay()+6)%7,days=new Date(y,m+1,0).getDate();
for(var i=0;i<skip;i++)grid.appendChild(el('span'));
for(var d=1;d<=days;d++){(function(v,d){var b=el('button','cal-day',String(d));b.type='button';
if(v===from)b.classList.add('on');if(v===today)b.classList.add('now');
b.addEventListener('click',function(){from=v;draw();});grid.appendChild(b);})(iso(y,m,d),d);}
ok.disabled=!from||(time&&!/^([01]\\d|2[0-3]):[0-5]\\d$/.test(time.value));}
function step(n){m+=n;if(m<0){m=11;y--;}if(m>11){m=0;y++;}draw();}
prev.addEventListener('click',function(){step(-1);});next.addEventListener('click',function(){step(1);});
x.addEventListener('click',close);back.addEventListener('click',function(e){if(e.target===back)close();});
ok.addEventListener('click',function(){close();o.done(from,time&&time.value);});draw();}
window.enhanceDates=function(root){root.querySelectorAll('input[type=date]:not(.sel-native),input[type=datetime-local]:not(.sel-native)').forEach(function(i){
var withTime=i.type==='datetime-local',b=el('button','sel-btn date-btn'),t=el('span');b.type='button';b.appendChild(t);
function show(){var short=i.closest('.dates')&&i.value;t.textContent=short?i.value.slice(0,10).split('-').reverse().join('.'):i.value?nice(i.value.slice(0,10))+(withTime?', '+i.value.slice(11,16):''):'Выберите дату';}
function pick(){calendar({title:i.closest('.dates')?'':title(i,'Дата'),from:i.value.slice(0,10),time:withTime?i.value.slice(11,16)||'12:00':undefined,
done:function(d,tm){i.value=withTime?d+'T'+tm:d;i.dispatchEvent(new Event('change',{bubbles:true}));}});}
i.classList.add('sel-native');i.tabIndex=-1;i.setAttribute('inert','');i.parentNode.insertBefore(b,i.nextSibling);i.addEventListener('change',show);show();
b.addEventListener('click',function(e){e.preventDefault();pick();});i.addEventListener('invalid',function(e){e.preventDefault();pick();});});};
window.enhanceDates(document);
function own(i){if(i&&i.tagName==='INPUT'&&i.getAttribute('list')){i.dataset.list=i.getAttribute('list');i.removeAttribute('list');i.inputMode='none';}return i&&i.dataset&&i.dataset.list;}
document.addEventListener('focusin',function(e){own(e.target);});
document.addEventListener('pointerdown',function(e){own(e.target);});
function pickInput(i){var d=document.getElementById(i.dataset.list);if(!d)return;i.blur();
var items=Array.prototype.map.call(d.options,function(o){return {value:o.value,text:o.value};});
if(i.value)items.unshift({value:'',text:'Очистить'});
open('Товар',items,i.value,true,function(v){i.value=v;i.dispatchEvent(new Event('input',{bubbles:true}));i.dispatchEvent(new Event('change',{bubbles:true}));});}
document.addEventListener('click',function(e){if(own(e.target)){e.preventDefault();pickInput(e.target);}});
document.addEventListener('keydown',function(e){if(e.key==='Enter'&&own(e.target)){e.preventDefault();pickInput(e.target);}});
})();
['gesturestart','gesturechange'].forEach(function(n){document.addEventListener(n,function(e){e.preventDefault();},{passive:false});});
</script></body></html>"""


def scrub(msg):
    """Убирает токены и хеши паролей из текста ошибок, чтобы они не попали на страницу."""
    return re.sub(r"(key|pass|token)=[^&\s'\"]+", r"\1=***", str(msg))


def money(v):
    try:
        return f"{float(v):,.2f}".replace(",", " ")
    except Exception:
        return "—"


def money0(v):
    try:
        return f"{float(v):,.0f}".replace(",", " ")
    except Exception:
        return "—"


def when(s):
    s = str(s or "")
    return f"{s[8:10]}.{s[5:7]} {s[11:16]}" if len(s) >= 16 else (s or "—")


def csrf():
    session.setdefault("csrf", secrets.token_hex(16))
    return Markup('<input type="hidden" name="_csrf" value="%s">' % _token())


def _token():
    return hmac.new(session.get("csrf", "").encode(), tenant.key().encode(), "sha256").hexdigest()


def check_csrf():
    sent, real = request.form.get("_csrf", ""), _token() if session.get("csrf") else ""
    if not real or not secrets.compare_digest(sent.encode(), real.encode()):
        abort(400, "Сессия устарела, обновите страницу и повторите.")


def flash(kind, text):
    session.setdefault("flash", []).append((kind, text))


def flashes():
    items = session.pop("flash", [])
    session.modified = True
    return items


env = Environment(loader=DictLoader({"base.html": BASE}), autoescape=True)
env.filters.update(money=money, money0=money0, when=when)
def mark(ok, size=20):
    """Круглый значок «готово» или «внимание» вместо эмодзи."""
    d = '<path d="M7 12.5l3.2 3.2L17 9"/>' if ok else '<path d="M12 7v6M12 16.6v.1"/>'
    return Markup(f'<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" '
                  f'stroke-linejoin="round" style="flex:none;vertical-align:middle" aria-label="{"готово" if ok else "внимание"}"><circle cx="12" cy="12" r="12" fill="{"#151515" if ok else "#d98a00"}" stroke="none"/>{d}</svg>')


_PERIOD = """<details class="period{{ ' wide' if wide }}" id="period"><summary><svg viewBox="0 0 24 24"><rect x="4" y="5" width="16" height="15" rx="3"/><path d="M4 10h16M8 3v4M16 3v4"/></svg>{{ label }}<svg class="chev" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg></summary>
<div class="period-panel">{% for name, href, on in options %}<a class="{{ 'on' if on }}" href="{{ href }}">{{ name }}</a>{% endfor %}
<form class="dates" method="get" action="{{ action }}">{% for k, v in hidden %}<input type="hidden" name="{{ k }}" value="{{ v }}">{% endfor %}<div><input type="date" name="from" value="{{ d1 }}" required aria-label="Начало периода"></div><span class="dash">–</span><div><input type="date" name="to" value="{{ d2 }}" required aria-label="Конец периода"></div><button type="submit">Показать</button></form></div></details>
<script>(function(){var p=document.getElementById('period'),links=[].slice.call(p.querySelectorAll('.period-panel>a')),f=p.querySelector('form'),from=f.elements.from,to=f.elements.to,
was={on:links.filter(function(a){return a.classList.contains('on');})[0],a:from.value,b:to.value},pick=null,quiet=false;
/* подсветка выбранного варианта переезжает, как на переключателях */
var pill=document.createElement('span');pill.className='period-pill';p.querySelector('.period-panel').prepend(pill);
function place(x){pill.style.opacity=x?1:0;if(x){pill.style.height=x.offsetHeight+'px';pill.style.transform='translateY('+x.offsetTop+'px)';}}
function mark(x){links.forEach(function(a){a.classList.toggle('on',a===x);});place(x);}
function iso(d){return d.getFullYear()+'-'+('0'+(d.getMonth()+1)).slice(-2)+'-'+('0'+d.getDate()).slice(-2);}
function set(a,b){quiet=true;from.value=a;to.value=b;from.dispatchEvent(new Event('change'));to.dispatchEvent(new Event('change'));quiet=false;}
/* даты в полях сразу показывают выбранный вариант */
function range(u){var q=new URL(u,location.href).searchParams,k=q.get('p'),n=+q.get('days'),t=new Date(),y=t.getFullYear(),m=t.getMonth(),d=t.getDate(),day=function(yy,mm,dd){return iso(new Date(yy,mm,dd));},now=iso(t);
if(n)return [day(y,m,d-n),now];
return {today:[now,now],yesterday:[day(y,m,d-1),day(y,m,d-1)],week:[day(y,m,d-6),now],month:[day(y,m,1),now],m0:[day(y,m,1),now],m1:[day(y,m-1,1),day(y,m,0)],q:[day(y,m-3,1),day(y,m,0)],y:[day(y,0,1),now]}[k];}
/* выбор только ставит галочку, переход по кнопке «Показать» */
links.forEach(function(a){a.addEventListener('click',function(e){e.preventDefault();pick=a;mark(a);var r=range(a.href);if(r)set(r[0],r[1]);});});
[from,to].forEach(function(i){i.addEventListener('change',function(){if(!quiet){pick=null;mark(null);}});});
f.addEventListener('submit',function(e){if(pick){e.preventDefault();location.href=pick.href;}});
p.addEventListener('toggle',function(){if(p.open){pill.style.transition='none';place(links.filter(function(a){return a.classList.contains('on');})[0]);pill.offsetWidth;pill.style.transition='';}else{pick=null;mark(was.on);set(was.a,was.b);}});
document.addEventListener('click',function(e){if(p.open&&!p.contains(e.target)&&!e.target.closest('.pick-back')&&e.target.isConnected)p.open=false;});})();</script>"""


MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")


def span(a, b):
    """«1 – 28 декабря 2026»."""
    end = f"{b.day} {MONTHS[b.month - 1]} {b.year}"
    if a == b:
        return end
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day} – {end}"
    start = f"{a.day} {MONTHS[a.month - 1]}" + ("" if a.year == b.year else f" {a.year}")
    return f"{start} – {end}"


def period_button(label, options, action, d1, d2, hidden=(), wide=True):
    """Кнопка выбора периода: готовые варианты и свои даты в календаре."""
    return Markup(env.from_string(_PERIOD).render(label=label, options=options, action=action, d1=d1, d2=d2, hidden=hidden, wide=wide))


env.globals.update(tab_icons=TAB_ICONS, once=lambda: Markup('<input type="hidden" name="once" value="%s">' % uuid.uuid4().hex), mark=mark, place_name=lambda: os.getenv("MAIN_PLACE_NAME", "ARNA") if tenant.is_main() else tenant.place().get("name", ""), csrf=csrf, flashes=flashes, tabs=TABS, dnav=DNAV, logo=LOGO, wordmark=WORDMARK, icons=ICONS)


CAMERA = '<svg viewBox="0 0 24 24"><path d="M3 8h4l2-3h6l2 3h4v11H3z"/><circle cx="12" cy="13" r="3.5"/></svg>'


def uploader(action, busy, link):
    """Камера, загрузка файла (фото, PDF, таблица, Word) и ручной ввод. Выбранное копится в одно поле photos."""
    return ("""<form class="upl" method="post" action="%s" enctype="multipart/form-data" data-busy="%s">{{ csrf() }}
<label class="shot">""" + CAMERA + """Камера<input class="pick" type="file" accept="image/*" capture="environment" hidden></label>
<div class="upl-row"><label><svg viewBox="0 0 24 24"><path d="M12 16V5M7.5 9.5 12 5l4.5 4.5M5 16v3h14v-3"/></svg>Загрузить<input class="pick" type="file" accept="""" + uploads.ACCEPT + """" multiple hidden></label>
<a href="%s"><svg viewBox="0 0 24 24"><path d="M5 19l1-4L16 5l3 3L9 18zM14 7l3 3"/></svg>Вручную</a></div><input class="all" type="file" name="photos" multiple hidden><div class="thumbs"></div>
<button class="btn full" type="submit" disabled>Распознать</button></form>
<script>(function(){var f=document.querySelector('.upl'),all=f.querySelector('.all'),box=f.querySelector('.thumbs'),go=f.querySelector('button'),dt=new DataTransfer();
f.querySelectorAll('.pick').forEach(function(p){p.addEventListener('change',function(){Array.prototype.forEach.call(p.files,function(file){dt.items.add(file);
var i;if(/^image/.test(file.type)){i=new Image();i.src=URL.createObjectURL(file);}else{i=document.createElement('span');i.className='upl-file';i.textContent=file.name;}
box.appendChild(i);});all.files=dt.files;go.disabled=!dt.files.length;p.value='';});});})();</script>""") % (action, busy, link)


def render(body, active="", title="", bare=False, **ctx):
    tab = active if active in {t[0] for t in TABS} else "menu"
    if has_request_context() and request.headers.get("X-Part"):  # догрузка в уже открытую страницу (quick.py)
        return env.from_string(body).render(active=active, title=title, **ctx)
    tpl = env.from_string("{% extends 'base.html' %}{% block content %}" + body + "{% endblock %}")
    return tpl.render(active=active, tab=tab, title=title, bare=bare, **ctx)
