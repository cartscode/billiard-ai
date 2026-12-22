"""Turn the saved training log and paired evaluation files into an offline scorecard."""
from pathlib import Path
import csv
import html
import json

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'runs/rafael_960'
COMPARE = ROOT / 'runs/comparison'


def pct(v):
    return f"{v:.2%}"


def curve(rows, best):
    values = [float(row["metrics/mAP50-95(B)"]) for row in rows]
    lo = int(min(values) * 100 - 0.5)
    hi = int(max(values) * 100 + 1.5)
    x = lambda i: round(60 + 800 * i / max(1, len(rows)-1), 1)
    y = lambda a: round(190 - 156 * (100*a-lo) / (hi-lo), 1)
    points = " ".join(f"{x(i)},{y(v)}" for i,v in enumerate(values))
    out = ['<svg viewBox="0 0 895 230" role="img" aria-label="Validation mAP50–95 by epoch">']
    for p in [lo,(lo+hi)/2,hi]:
        yy = y(p/100)
        out.append(f'<path d="M60 {yy} H860" stroke="#dbe4df"/><text x="5" y="{yy+5}">{p:g}%</text>')
    out.append(f'<polyline fill="none" stroke="#137865" stroke-width="3" points="{points}"/>')
    b = best - 1
    out.append(f'<circle cx="{x(b)}" cy="{y(values[b])}" r="6" fill="#e19727" stroke="white" stroke-width="2"/>')
    for i in [0, len(values)//2,len(values)-1]:
        out.append(f'<text x="{x(i)}" y="217" text-anchor="middle">{i+1}</text>')
    return "".join(out) + "</svg>"


def section(split, title):
    a, b = [json.loads((COMPARE / f"{n}_{split}/metrics.json").read_text()) for n in ["original","trained"]]
    assert a["all"]["actual"] == b["all"]["actual"]
    def swaps(m):
        return m["one_as_nine"]+m["nine_as_one"]
    def row(label, fun):
        return f"<tr><td>{label}</td><td>{fun(a)}</td><td>{fun(b)}</td></tr>"
    out = f'<section><h2>{title}</h2><p>{a["frames"]} frames · {a["all"]["actual"]:,} labeled objects</p>'
    out += f'<p>Yellow-ball swaps changed from <b>{swaps(a)}</b> to <b>{swaps(b)}</b>. Correct 1-ball detections changed from {a["per_class"]["1_ball"]["correct"]} to {b["per_class"]["1_ball"]["correct"]} and correct 9-ball detections from {a["per_class"]["9_ball"]["correct"]} to {b["per_class"]["9_ball"]["correct"]}.</p>'
    out += '<table><thead><tr><th>Metric</th><th>Carter</th><th>Fine-tuned</th></tr></thead>'
    out += row("1-ball predicted as 9",lambda m: f'{m["one_as_nine"]} of {m["per_class"]["1_ball"]["actual"]}')
    out += row("9-ball predicted as 1",lambda m: f'{m["nine_as_one"]} of {m["per_class"]["9_ball"]["actual"]}')
    out += row("Yellow-ball swaps", swaps)
    out += row("Unmatched predictions",lambda m:m["unmatched_predictions"])
    out += row("Missed objects",lambda m:m["misses"])
    out += row("Ball precision",lambda m:pct(m["balls"]["precision"]))
    out += row("Ball recall",lambda m:pct(m["balls"]["recall"]))
    out += row("mAP50 · all classes",lambda m:pct(m["map50"]))
    out += row("mAP50–95 · all classes",lambda m:pct(m["map50_95"]))
    out += '</table><h3>Precision and recall by class</h3><div class="wrap"><table><thead><tr><th>Object</th><th>Labels</th><th>Original P</th><th>New P</th><th>Original R</th><th>New R</th></tr></thead>'
    for name in a["per_class"]:
        u, v = a["per_class"][name],b["per_class"][name]
        assert u["actual"] == v["actual"]
        tag = ' class="yellow"' if name in ('1_ball','9_ball') else ''
        out += f'<tr{tag}><td>{html.escape(name.replace("_","-"))}</td><td>{u["actual"]}</td>'
        for key in ["precision","recall"]:
            out += f'<td>{pct(u[key])}</td><td>{pct(v[key])}</td>'
        out += '</tr>'
    out += '</table></div><p>'
    out += ' &nbsp; · &nbsp; '.join(f'<a href="{n}_{split}/errors.csv">{s} errors</a> &nbsp; <a href="{n}_{split}/metrics.json">Metrics</a>' for n,s in [('original','Original'),('trained','Fine-tuned')])
    return out + '</p></section>'


def main():
    with (RUN / "results.csv").open() as f:
        rows = list(csv.DictReader(f))
    top = max(rows, key=lambda row: (float(row["metrics/mAP50-95(B)"]),int(row["epoch"])))
    epoch = int(top["epoch"])
    doc = """<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>9-ball detector • Training results</title>
    <style>
    body{margin:auto;background:#f2f4ef;color:#193e39;font:16px/1.5 "Segoe UI",sans-serif;max-width:970px;padding:24px}
    header,section{background:white;border:1px solid #dbe4df;padding:clamp(16px,3vw,34px);margin:0 0 18px;border-radius:14px}
    header{color:white;background:#103a37}header a{color:#a8e7cd}a{color:#126356}
    h1,h2,h3,p{margin:0 0 12px}h3{margin-top:23px}h1{letter-spacing:-1px}small{color:#ffdb81;text-transform:uppercase;letter-spacing:1.5px}
    .wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:15px;margin-bottom:12px}
    th,td{text-align:right;white-space:nowrap;padding:8px;border-bottom:1px solid #e1e8e5}
    td:first-child,th:first-child{text-align:left;white-space:normal}th{background:#e8f2ee}.yellow{background:#fff5d9}
    svg{width:100%;fill:#50716a}footer{font-size:14px;padding:0 0 24px}
    </style><header><small>YOLO26s · RTX 4060 Laptop GPU · 960 px</small><h1>9-ball detector results</h1>"""
    doc += f'<p>Trained on 194 frames. Selected epoch {epoch} of {len(rows)} completed epochs using validation mAP50–95. The run took {float(rows[-1]["time"])/60:.1f} minutes through the last logged epoch.</p>'
    doc += '<a href="../rafael_960/weights/best.pt">Best checkpoint</a> &nbsp; · &nbsp; <a href="../rafael_960/results.csv">Training log</a> &nbsp; · &nbsp; <a href="../../dataset/reviewed/changes.csv">Label changes</a></header>'
    doc += '<section><h2>How to read the numbers</h2><p>Both models use the same reviewed labels. Counts, precision and recall use the dashboard confidence threshold of 0.35 with a box overlap threshold of 0.50. Precision (P) measures the fraction of predictions that were correct. Recall (R) measures the fraction of labeled objects found correctly.</p><p>Ball metrics exclude pockets. Mean average precision (mAP) covers all 11 classes over a range of confidence thresholds. These are frame-level detector results from one match. They do not measure shot tracking, scoring or performance on new tables.</p></section>'
    doc += section("test","Held-out test")
    doc += f'<section><h2>Training progress</h2><p>Validation mAP50–95 by epoch. The gold point marks the selected checkpoint at {pct(float(top["metrics/mAP50-95(B)"]))}.</p>'+curve(rows,epoch)+'</section>'
    doc += '<p>The training curve uses batch validation during training. Counts in the tables use individual frames with the same padding as the dashboard. Different padding can affect small-object detections even at the same threshold.</p>'
    doc += section("val","Validation")
    doc += '<footer>Corrected 49 yellow-ball labels across 48 frames and removed 16 duplicate validation boxes before scoring. The test split was kept out of training and checkpoint selection. The original export and Carter’s weights are unchanged.</footer></html>'
    (COMPARE/"index.html").write_text(doc,encoding="utf-8")
    print("Report saved",COMPARE/"index.html")


if __name__ == "__main__":
    main()
