"""Единое оформление COSTERA и общие помощники интерфейса (телефон — основной сценарий)."""
import tenant
import re
import hmac
import os
import secrets

from flask import abort, request, session
from jinja2 import DictLoader, Environment
from markupsafe import Markup

LOGO = ('<svg viewBox="27 27 106 106" aria-hidden="true" fill="currentColor"><path d="M34 29 80 55.5 126 29V50L80 76.5 34 50Z"/>'
        '<path d="M36 66 76 89V131L36 108Z"/><path d="M124 66 84 89V131L124 108Z"/></svg>')

WORDMARK = ('<svg class="word" viewBox="0 0 209 28" role="img" aria-label="COSTERA" fill="currentColor"><path d="M16.76 28.56Q13.44 28.56 10.62 27.5Q7.8 26.44 5.74 24.48Q3.68 22.52 2.52 19.86Q1.36 17.2 1.36 14.0Q1.36 10.8 2.52 8.14Q3.68 5.48 5.74 3.5199999999999996Q7.8 1.5599999999999987 10.62 0.4999999999999982Q13.44 -0.5600000000000023 16.76 -0.5600000000000023Q20.64 -0.5600000000000023 23.700000000000003 0.7999999999999989Q26.76 2.16 28.8 4.719999999999999L23.76 9.280000000000001Q22.400000000000002 7.68 20.78 6.84Q19.16 6.0 17.16 6.0Q15.44 6.0 14.0 6.5600000000000005Q12.56 7.120000000000001 11.54 8.18Q10.52 9.239999999999998 9.94 10.719999999999999Q9.36 12.2 9.36 14.0Q9.36 15.799999999999999 9.94 17.279999999999998Q10.52 18.759999999999998 11.54 19.82Q12.56 20.88 14.0 21.439999999999998Q15.44 22.0 17.16 22.0Q19.16 22.0 20.78 21.16Q22.400000000000002 20.32 23.76 18.72L28.8 23.28Q26.76 25.8 23.700000000000003 27.18Q20.64 28.56 16.76 28.56ZM47.120000000000005 28.56Q43.76 28.56 40.92 27.479999999999997Q38.08 26.4 35.980000000000004 24.419999999999998Q33.88 22.439999999999998 32.72 19.799999999999997Q31.56 17.16 31.56 14.0Q31.56 10.84 32.72 8.2Q33.88 5.559999999999999 35.980000000000004 3.5799999999999983Q38.08 1.5999999999999979 40.92 0.5199999999999978Q43.76 -0.5600000000000023 47.120000000000005 -0.5600000000000023Q50.519999999999996 -0.5600000000000023 53.339999999999996 0.5199999999999978Q56.16 1.5999999999999979 58.239999999999995 3.5799999999999983Q60.32 5.559999999999999 61.5 8.2Q62.68000000000001 10.84 62.68000000000001 14.0Q62.68000000000001 17.16 61.5 19.82Q60.32 22.48 58.239999999999995 24.439999999999998Q56.16 26.4 53.339999999999996 27.479999999999997Q50.519999999999996 28.56 47.120000000000005 28.56ZM47.120000000000005 22.0Q48.72 22.0 50.1 21.439999999999998Q51.480000000000004 20.88 52.5 19.82Q53.519999999999996 18.759999999999998 54.099999999999994 17.279999999999998Q54.68 15.799999999999999 54.68 14.0Q54.68 12.16 54.099999999999994 10.7Q53.519999999999996 9.239999999999998 52.5 8.18Q51.480000000000004 7.120000000000001 50.1 6.5600000000000005Q48.72 6.0 47.120000000000005 6.0Q45.519999999999996 6.0 44.14 6.5600000000000005Q42.76 7.120000000000001 41.739999999999995 8.18Q40.72 9.239999999999998 40.14 10.7Q39.56 12.16 39.56 14.0Q39.56 15.799999999999999 40.14 17.279999999999998Q40.72 18.759999999999998 41.739999999999995 19.82Q42.76 20.88 44.14 21.439999999999998Q45.519999999999996 22.0 47.120000000000005 22.0ZM77.68 28.56Q74.24000000000001 28.56 71.06 27.7Q67.88000000000001 26.84 65.88000000000001 25.48L68.48 19.64Q70.36000000000001 20.84 72.82000000000001 21.619999999999997Q75.28 22.4 77.72 22.4Q79.36000000000001 22.4 80.36000000000001 22.1Q81.36000000000001 21.8 81.82000000000001 21.3Q82.28 20.8 82.28 20.12Q82.28 19.16 81.4 18.6Q80.52000000000001 18.04 79.12 17.68Q77.72 17.32 76.02000000000001 16.96Q74.32000000000001 16.6 72.62 16.04Q70.92 15.48 69.52000000000001 14.58Q68.12 13.68 67.24000000000001 12.219999999999999Q66.36 10.759999999999998 66.36 8.52Q66.36 6.0 67.74000000000001 3.959999999999999Q69.12 1.9199999999999982 71.88 0.6799999999999979Q74.64 -0.5600000000000023 78.76 -0.5600000000000023Q81.52000000000001 -0.5600000000000023 84.18 0.05999999999999872Q86.84 0.6799999999999997 88.92 1.879999999999999L86.48 7.759999999999998Q84.48 6.68 82.52000000000001 6.139999999999999Q80.56 5.599999999999998 78.72 5.599999999999998Q77.08000000000001 5.599999999999998 76.08000000000001 5.9399999999999995Q75.08000000000001 6.280000000000001 74.64000000000001 6.84Q74.2 7.399999999999999 74.2 8.120000000000001Q74.2 9.04 75.06 9.58Q75.92 10.120000000000001 77.34 10.46Q78.76 10.8 80.46000000000001 11.16Q82.16000000000001 11.52 83.86000000000001 12.059999999999999Q85.56 12.6 86.96000000000001 13.5Q88.36000000000001 14.4 89.22000000000001 15.86Q90.08000000000001 17.32 90.08000000000001 19.52Q90.08000000000001 21.96 88.70000000000002 24.02Q87.32000000000001 26.08 84.58000000000001 27.32Q81.84 28.56 77.68 28.56ZM100.68 28.0V6.280000000000001H92.08V0.0H117.16V6.280000000000001H108.6V28.0ZM121.12 28.0V0.0H143.08V6.120000000000001H128.96V21.88H143.60000000000002V28.0ZM128.4 16.759999999999998V10.84H141.4V16.759999999999998ZM149.00000000000003 28.0V0.0H161.52Q167.64000000000001 0.0 170.94 2.7799999999999994Q174.24 5.559999999999999 174.24 10.36Q174.24 13.52 172.72000000000003 15.819999999999999Q171.20000000000002 18.119999999999997 168.42000000000002 19.339999999999996Q165.64000000000001 20.56 161.8 20.56H153.4L156.92000000000002 17.240000000000002V28.0ZM166.32000000000002 28.0 159.36 17.799999999999997H167.8L174.8 28.0ZM156.92000000000002 18.08 153.4 14.44H161.32000000000002Q163.8 14.44 165.02 13.36Q166.24 12.28 166.24 10.36Q166.24 8.399999999999999 165.02 7.3199999999999985Q163.8 6.239999999999998 161.32000000000002 6.239999999999998H153.4L156.92000000000002 2.599999999999998ZM176.24 28.0 188.60000000000002 0.0H196.4L208.8 28.0H200.56L190.88000000000002 3.879999999999999H194.0L184.32000000000002 28.0ZM183.0 22.56 185.04000000000002 16.72H198.72000000000003L200.76000000000002 22.56Z"/></svg>')

ICONS = {
    "desk": '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
    "shifts": '<rect x="3" y="6" width="18" height="14" rx="2"/><path d="M7 6V4h10v2M7 11h2m3 0h2m3 0h1M8 15h8"/>',
    "invoices": '<path d="M6 3h12v18l-2-1.5-2 1.5-2-1.5-2 1.5-2-1.5L6 21z"/><path d="M9 8h6M9 12h6M9 16h4"/>',
    "inventory": '<path d="M9 5H5v16h14V5h-4M9 3h6v4H9zM8 13l2 2 5-5"/>',
    "finance": '<path d="M4 19V5m0 14h16M7 15l4-4 3 2 5-7"/>',
    "menu": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
}
TABS = [("desk", "/desk", "Стол"), ("shifts", "/shifts", "Смены"), ("invoices", "/invoices", "Накладные"),
        ("inventory", "/inventory", "Инвентаризация"),
        ("menu", "/menu", "Профиль")]
DNAV = [("desk", "/desk", "Рабочий стол"), ("shifts", "/shifts", "Смены"), ("invoices", "/invoices", "Накладные"),
        ("inventory", "/inventory", "Инвентаризация"), ("add", "/add", "Добавить"), ("finance", "/finance", "Расходы"), ("control", "/audit-check", "Опасные операции"), ("pnl", "/pnl", "ОПиУ"),
        ("phone", "/phone", "Как на телефоне")]

BASE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="theme-color" content="#ffffff"><meta name="color-scheme" content="light">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="/apple-touch-icon.png?v=2">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="COSTERA"><meta name="apple-mobile-web-app-status-bar-style" content="default">
<title>{{ title or 'COSTERA' }} · COSTERA</title>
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
.busy{position:fixed;inset:0;z-index:2000;background:#0a1018d9;display:none;align-items:center;justify-content:center;flex-direction:column;color:#fff;text-align:center;padding:24px;font-size:18px}
.busy.on{display:flex}.spin{width:46px;height:46px;border:5px solid #ffffff4d;border-top-color:#fff;border-radius:50%;animation:sp 1s linear infinite;margin-bottom:16px}@keyframes sp{to{transform:rotate(360deg)}}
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
 .tabs a[href="/invoices"] svg{width:31px;height:31px;stroke-width:1.9}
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

/* iOS размывает самый верх экрана: шапку держим ниже этой зоны и не прилепляем при прокрутке */
@media(max-width:820px){
 .top{position:relative!important}
 .logo{transform:none!important}
}
@media(display-mode:standalone) and (max-width:820px){.top{padding-top:calc(env(safe-area-inset-top) + 16px)!important}}
.top .place{margin-left:auto;font-size:13px;font-weight:700;color:inherit;text-decoration:none;white-space:nowrap;max-width:45vw;overflow:hidden;text-overflow:ellipsis;padding:6px 10px;border:1px solid #8884;border-radius:999px}
input,select,textarea{font-size:16px!important}
html,body{touch-action:pan-x pan-y;-webkit-text-size-adjust:100%;text-size-adjust:100%}

/* Название, переключатель заведения и загрузка фото по макету */
.logo .word{display:block;height:21px;width:auto;overflow:visible}
.logo span{width:24px;height:24px}.logo span svg,.logo .logo span svg{width:24px!important;height:24px!important}
.top .place{display:flex;align-items:center;gap:8px;min-height:44px;padding:0 12px 0 6px;border:0;border-radius:14px;background:#f2f2f2;font-size:14px}
.place i{font-style:normal;width:32px;height:32px;display:flex;align-items:center;justify-content:center;border-radius:10px;background:#151515;color:#fff;flex:none}
.place span{overflow:hidden;text-overflow:ellipsis}.place svg{width:14px;height:14px;flex:none;fill:none;stroke:currentColor;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}
[hidden]{display:none!important}
.upl{display:grid;gap:12px;margin-bottom:22px}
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
.pick-list button{display:flex;width:100%;justify-content:space-between;text-align:left;min-height:50px;padding:10px 4px;background:none!important;color:#151515;border-bottom:1px solid #eee;border-radius:0;font-size:15px;font-weight:500}
.pick-list button.on{font-weight:700}.pick-list button.on:after{content:"✓"}
</style></head><body class="{{ 'bare' if bare }}">
{% if not bare %}<header class="top"><div class="top-in"><a class="logo" href="/desk"><span>{{ logo|safe }}</span>{{ wordmark|safe }}</a>
<nav class="dnav">{% for k,u,l in dnav %}<a href="{{ u }}" class="{{ 'on' if k==active }}">{{ l }}</a>{% endfor %}</nav><a class="place" href="/places"><i>{{ place_name()[:1]|upper }}</i><span>{{ place_name() }}</span><svg viewBox="0 0 24 24"><path d="M7 9l5-5 5 5M7 15l5 5 5-5"/></svg></a><a class="out" href="/logout">Выйти</a></div></header>{% endif %}
<main class="wrap">{% for kind,text in flashes() %}<div class="note {{ kind }}">{{ text }}</div>{% endfor %}
{% block content %}{% endblock %}</main>
{% if not bare %}<nav class="tabs">{% for k,u,l in tabs %}<a href="{{ u }}" class="{{ 'on' if k==tab }}"><svg viewBox="0 0 24 24">{{ icons[k]|safe }}</svg><span>{{ l }}</span></a>{% endfor %}</nav>{% endif %}
<div class="busy" id="busy"><div class="spin"></div><div id="busyText"></div></div>
<script>
(function(){var b=document.getElementById('busy');
document.querySelectorAll('form[data-busy]').forEach(function(f){f.addEventListener('submit',function(){document.getElementById('busyText').innerHTML=f.dataset.busy;b.classList.add('on');});});
window.addEventListener('pageshow',function(){b.classList.remove('on');});})();
document.querySelectorAll('.tabs a,.dnav a').forEach(function(a){a.addEventListener('click',function(e){
if(e.metaKey||e.ctrlKey||e.shiftKey)return;
a.parentNode.querySelectorAll('a').forEach(function(x){x.classList.remove('on');});a.classList.add('on');});});
(function(){
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function open(title,items,current,search,done){
var back=el('div','pick-back'),box=el('div','pick-box'),head=el('div','pick-head'),x=el('button','', 'Закрыть'),list=el('div','pick-list'),q=el('input');
x.type='button';head.appendChild(el('span','',title));head.appendChild(x);box.appendChild(head);
q.placeholder='Поиск';q.autocomplete='off';if(search)box.appendChild(q);box.appendChild(list);back.appendChild(box);document.body.appendChild(back);
document.body.style.overflow='hidden';
function close(){back.remove();document.body.style.overflow='';}
function draw(){var f=q.value.trim().toLowerCase(),n=0;list.textContent='';
items.forEach(function(it){if(n>=200||(f&&it.text.toLowerCase().indexOf(f)<0))return;n++;var b=el('button',it.value===current?'on':'',it.text);b.type='button';
b.addEventListener('click',function(){close();done(it.value);});list.appendChild(b);});
if(!n)list.appendChild(el('p','muted','Ничего не найдено'));}
x.addEventListener('click',close);back.addEventListener('click',function(e){if(e.target===back)close();});q.addEventListener('input',draw);draw();}
function title(node,fallback){var l=node.closest('label');return (l&&l.firstChild&&l.firstChild.nodeType===3&&l.firstChild.textContent.trim())||fallback;}
document.querySelectorAll('select').forEach(function(s){
var b=el('button','sel-btn'),t=el('span');b.type='button';b.appendChild(t);
function show(){var o=s.options[s.selectedIndex];t.textContent=o?o.text:'Выберите';}
s.classList.add('sel-native');s.tabIndex=-1;s.parentNode.insertBefore(b,s.nextSibling);s.addEventListener('change',show);show();
b.addEventListener('click',function(e){e.preventDefault();
var items=Array.prototype.filter.call(s.options,function(o){return o.value;}).map(function(o){return {value:o.value,text:o.text};});
open(title(s,'Выберите'),items,s.value,items.length>8,function(v){s.value=v;s.dispatchEvent(new Event('change',{bubbles:true}));});});});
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
env.globals.update(place_name=lambda: os.getenv("MAIN_PLACE_NAME", "ARNA") if tenant.is_main() else tenant.place().get("name", ""), csrf=csrf, flashes=flashes, tabs=TABS, dnav=DNAV, logo=LOGO, wordmark=WORDMARK, icons=ICONS)


CAMERA = '<svg viewBox="0 0 24 24"><path d="M3 8h4l2-3h6l2 3h4v11H3z"/><circle cx="12" cy="13" r="3.5"/></svg>'


def uploader(action, busy, link, link_text):
    """Две кнопки (камера и галерея) копят фото в одно поле photos, чтобы страниц могло быть несколько."""
    return ("""<form class="upl" method="post" action="%s" enctype="multipart/form-data" data-busy="%s">{{ csrf() }}
<label class="shot">""" + CAMERA + """Сфотографировать<input class="pick" type="file" accept="image/*" capture="environment" hidden></label>
<label class="gal">Выбрать из галереи<input class="pick" type="file" accept="image/*" multiple hidden></label>
<a class="lnk" href="%s">%s</a><input class="all" type="file" name="photos" multiple hidden><div class="thumbs"></div>
<button class="btn full" type="submit" disabled>Распознать</button></form>
<script>(function(){var f=document.querySelector('.upl'),all=f.querySelector('.all'),box=f.querySelector('.thumbs'),go=f.querySelector('button'),dt=new DataTransfer();
f.querySelectorAll('.pick').forEach(function(p){p.addEventListener('change',function(){Array.prototype.forEach.call(p.files,function(file){dt.items.add(file);
var i=new Image();i.src=URL.createObjectURL(file);box.appendChild(i);});all.files=dt.files;go.disabled=!dt.files.length;p.value='';});});})();</script>""") % (action, busy, link, link_text)


def render(body, active="", title="", bare=False, **ctx):
    tab = active if active in {t[0] for t in TABS} else "menu"
    tpl = env.from_string("{% extends 'base.html' %}{% block content %}" + body + "{% endblock %}")
    return tpl.render(active=active, tab=tab, title=title, bare=bare, **ctx)
