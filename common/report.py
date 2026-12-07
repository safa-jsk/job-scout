"""The HTML report shared by both scouts: KPI boxes, search + checkbox filters, a sortable
table of postings and a collapsible site-coverage table. Each scout supplies the columns,
row HTML, KPIs and filters."""
from __future__ import annotations

import html
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

CSS = """
:root{--fg:#1c2330;--mut:#5d6878;--bd:#e3e7ee;--bg:#f7f8fb;--acc:#1f5fbf}
*{box-sizing:border-box}body{font:14px/1.5 system-ui,Segoe UI,Roboto,sans-serif;color:var(--fg);background:var(--bg);margin:0;padding:28px}
h1{margin:0 0 4px;font-size:22px}.sub{color:var(--mut);margin-bottom:18px}
.kpis{display:flex;gap:12px;margin:0 0 18px;flex-wrap:wrap}.kpi{background:#fff;border:1px solid var(--bd);border-radius:10px;padding:10px 16px}
.kpi b{display:block;font-size:22px}.kpi span{color:var(--mut);font-size:12px}
.bar{display:flex;gap:10px;margin-bottom:10px;flex-wrap:wrap;align-items:center}
input[type=search]{padding:8px 10px;border:1px solid var(--bd);border-radius:8px;min-width:280px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--bd);border-radius:10px;overflow:hidden}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--bd);vertical-align:top}
th{background:#eef1f6;cursor:pointer;font-size:12px;text-transform:uppercase;letter-spacing:.03em;color:var(--mut)}
a{color:var(--acc);text-decoration:none}a:hover{text-decoration:underline}
.snip{color:var(--mut);font-size:12px;margin-top:3px}.small{font-size:12px;word-break:break-all}
.new{background:#d9480f;color:#fff;border-radius:4px;padding:1px 6px;font-size:11px;font-weight:600}
.st{border-radius:20px;padding:1px 8px;font-size:12px}.ok{background:#e3f5e8;color:#1b7a3a}.bad{background:#fde8e8;color:#b42318}.unk{background:#eef1f6;color:var(--mut)}
td[data-v]{white-space:nowrap}tr.expired td{opacity:.55}.warn{display:block;background:#fff4e5;color:#9a4b00;border:1px solid #f5c98a;border-radius:6px;padding:2px 7px;font-size:12px;font-weight:600;margin-bottom:4px}.req{font-size:12px}.pref{color:#9a6b00}.okreq{color:#1b7a3a}details{margin-top:26px}summary{cursor:pointer;font-weight:600;margin-bottom:10px}
.sal{font-weight:600;white-space:nowrap}.sal-neg{color:var(--mut);font-weight:600}.sal-est{font-style:italic;color:var(--mut);border-bottom:1px dashed #b6bfcc;cursor:help;white-space:nowrap}.sal-none{color:#aab2bf}.salnote{display:block;color:var(--mut);font-size:11px}
""".strip()

JS = """
const q=document.getElementById('q'),F=__FILTERS__.map(x=>Object.assign(x,{el:document.getElementById(x.id)}));
function f(){const s=q.value.toLowerCase();document.querySelectorAll('#jobs tbody tr').forEach(r=>{
 let ok=r.textContent.toLowerCase().includes(s);
 for(const x of F){if(!x.el.checked)continue;const has=r.matches(x.sel)||!!r.querySelector(x.sel);if(x.mode==='hide'?has:!has)ok=false;}
 r.style.display=ok?'':'none';});}
[q,...F.map(x=>x.el)].forEach(x=>x.addEventListener('input',f));f();
document.querySelectorAll('#jobs th').forEach((th,i)=>th.addEventListener('click',()=>{
 const tb=th.closest('table').tBodies[0],rs=[...tb.rows],asc=th.dataset.asc!=='1';th.dataset.asc=asc?'1':'0';
 const v=r=>(r.cells[i]?.dataset.v||r.cells[i]?.textContent||'').trim().toLowerCase();
 rs.sort((a,b)=>asc?v(a).localeCompare(v(b)):v(b).localeCompare(v(a)));rs.forEach(r=>tb.appendChild(r));}));
""".strip()


@dataclass
class Filter:
    """A checkbox. mode 'hide': when ticked, hide rows matching `sel` (on the <tr> or inside it).
    mode 'only': when ticked, show only rows matching `sel`."""
    id: str
    label: str
    sel: str
    mode: str = "hide"
    checked: bool = False


@dataclass
class Select:
    """A drop-down: show only rows whose data-<attr> equals the chosen value ('' = all)."""
    id: str
    label: str
    attr: str
    options: Sequence[str]


SELECT_JS = """
const S=__SELECTS__.map(x=>Object.assign(x,{el:document.getElementById(x.id)}));
function g(){f();document.querySelectorAll('#jobs tbody tr').forEach(r=>{for(const x of S){
 const v=x.el.value;if(v&&r.dataset[x.attr]!==v)r.style.display='none';}});}
[q,...F.map(x=>x.el),...S.map(x=>x.el)].forEach(x=>x.addEventListener('input',g));g();
""".strip()


def render_report(path: Path, *, page_title: str, heading: str, subtitle: str,
                  kpis: Sequence[tuple[object, str]], search_placeholder: str,
                  filters: Sequence[Filter], columns: Sequence[str], rows: Sequence[str],
                  empty_message: str, coverage_summary: str, coverage_columns: Sequence[str],
                  coverage_rows: Sequence[str], extra_css: str = "", selects: Sequence[Select] = (),
                  notes_html: str = ""):
    """selects / notes_html are optional; when left out the page is exactly as before."""
    e = html.escape
    kpi_html = "".join(f'<div class="kpi"><b>{v}</b><span>{e(label)}</span></div>' for v, label in kpis)
    boxes = "".join(f'\n<label><input type="checkbox" id="{f.id}"{" checked" if f.checked else ""}> {e(f.label)}</label>'
                    for f in filters)
    head = "".join(f"<th>{e(c)}</th>" for c in columns)
    chead = "".join(f"<th>{e(c)}</th>" for c in coverage_columns)
    js = JS.replace("__FILTERS__", json.dumps([{"id": f.id, "sel": f.sel, "mode": f.mode} for f in filters]))
    if selects:
        boxes += "".join(
            f'\n<label>{e(x.label)} <select id="{x.id}"><option value="">all</option>'
            + "".join(f'<option value="{e(o)}">{e(o)}</option>' for o in x.options) + "</select></label>"
            for x in selects)
        js += "\n" + SELECT_JS.replace("__SELECTS__", json.dumps([{"id": x.id, "attr": x.attr} for x in selects]))
    empty = f"<tr><td colspan={len(columns)}>{e(empty_message)}</td></tr>"
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(page_title)}</title>
<style>
{CSS}{extra_css}
</style></head><body>
<h1>{e(heading)}</h1>
<div class="sub">{e(subtitle)}</div>
<div class="kpis">{kpi_html}</div>{notes_html}
<div class="bar"><input type="search" id="q" placeholder="{e(search_placeholder)}">{boxes}</div>
<table id="jobs"><thead><tr>{head}</tr></thead>
<tbody>{''.join(rows) or empty}</tbody></table>
<details><summary>{e(coverage_summary)}</summary>
<table><thead><tr>{chead}</tr></thead>
<tbody>{''.join(coverage_rows)}</tbody></table></details>
<script>
{js}
</script></body></html>"""
    path.write_text(doc, encoding="utf-8")
