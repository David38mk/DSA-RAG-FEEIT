"""
Build a readable HTML review sheet from the grading CSV.

Excel truncates the long RAG answers in a cell, which makes grading painful.
This writes validation/outputs/review_manual30.html — one card per question
with the full question, the RAG answer and the baseline answer side by side,
plus the answer key (expected facts / hallucination risks) so you can grade
against ground truth. Open it in a browser; grade scores back in the CSV.

Run:  python validation/review_sheet.py
"""

from __future__ import annotations

import csv as _csv
import html
import json
from pathlib import Path

# Self-contained on purpose: importing `common` pulls in matplotlib + seaborn
# (a ~30-60s first-load), which this HTML-only script does not need.
ROOT = Path(__file__).resolve().parent.parent
MANUAL_DIR = Path(__file__).resolve().parent / "manual_inputs"
OUT_DIR = Path(__file__).resolve().parent / "outputs"
OUT_DIR.mkdir(exist_ok=True)


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


CSV_PATH = MANUAL_DIR / "grading_manual30.csv"
KEY_PATH = ROOT / "evaluation" / "datasets" / "manual_test_30_answers.json"
OUT = OUT_DIR / "review_manual30.html"

CSS = """
body{font-family:Segoe UI,Arial,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#222}
.card{border:1px solid #ccc;border-radius:8px;padding:16px;margin:18px 0;box-shadow:0 1px 3px #0001}
.q{font-size:1.15em;font-weight:700;margin-bottom:4px}
.meta{color:#666;font-size:.85em;margin-bottom:10px}
.cols{display:flex;gap:16px}
.col{flex:1;background:#fafafa;border:1px solid #eee;border-radius:6px;padding:10px;white-space:pre-wrap;font-size:.92em;max-height:340px;overflow:auto}
.rag{border-left:4px solid #4472c4}.base{border-left:4px solid #ed7d31}
.lbl{font-weight:700;margin-bottom:6px}
.key{background:#fffdf0;border:1px solid #f0e6b0;border-radius:6px;padding:8px;margin-top:10px;font-size:.85em}
.miss{color:#b00}
"""


def esc(s) -> str:
    return html.escape(str(s or "")).replace("\n", "<br>")


def main() -> None:
    if not CSV_PATH.exists():
        print(f"No {CSV_PATH}.")
        return
    with open(CSV_PATH, encoding="utf-8") as f:
        rows = [{k: (v or "") for k, v in row.items()} for row in _csv.DictReader(f)]
    key = {str(q["id"]): q for q in load_json(KEY_PATH)}

    cards = []
    for r in rows:
        k = key.get(str(r["id"]), {})
        facts = "".join(f"<li>{esc(f)}</li>" for f in k.get("key_facts", []))
        risks = "".join(f"<li>{esc(f)}</li>" for f in k.get("hallucination_risks", []))
        rag, base = r.get("rag_answer", ""), r.get("baseline_answer", "")
        rag_disp = esc(rag) if rag.strip() else "<span class='miss'>— не е собрано —</span>"
        base_disp = esc(base) if base.strip() else "<span class='miss'>— не е собрано —</span>"
        cards.append(f"""
        <div class="card">
          <div class="q">Q{esc(r['id'])} [{esc(r['category'])}] · {esc(r['language'])}</div>
          <div class="meta">{esc(r['question'])}</div>
          <div class="cols">
            <div class="col rag"><div class="lbl">RAG</div>{rag_disp}</div>
            <div class="col base"><div class="lbl">Основна линија</div>{base_disp}</div>
          </div>
          <div class="key"><b>Очекувани факти:</b><ul>{facts}</ul>
          <b>Ризици од измислување:</b><ul>{risks}</ul></div>
        </div>""")

    page = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style>" \
           f"<title>Review manual30</title></head><body>" \
           f"<h1>Преглед за оценување — 30 прашања</h1>" \
           f"<p>Оценете ги резултатите во CSV. Овде се читаат целосните одговори.</p>" \
           f"{''.join(cards)}</body></html>"
    OUT.write_text(page, encoding="utf-8")
    print(f"Review sheet -> {OUT.relative_to(ROOT)}")
    print("Open it in a browser to read full answers while you grade the CSV.")


if __name__ == "__main__":
    main()
