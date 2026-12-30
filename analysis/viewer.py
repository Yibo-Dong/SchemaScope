from html import escape
from common import OUT, ROOT, DISPLAY, read_csv

PLOTS = [
    ("2", "Generation and certification", "rq1_validity_funnel_bw"),
    ("3", "Labels by behavior", "rq1_feature_group_label_distribution"),
    ("4", "Co-occurrence of behaviors", "rq1_feature_group_cooccurrence_heatmap"),
    ("5", "Checker outcomes", "rq2_capability_funnel"),
    ("6a", "False EQ answers", "rq2_false_eq_behavior_heatmap"),
    ("6b", "False NEQ answers", "rq2_false_neq_behavior_heatmap"),
    ("7", "Cross-dialect results", "rq4_cross_dialect_behavior"),
]
TABLES = ["Witness database", "Constraint encodings", "Syntax diversity", "LLM labels",
          "Wrong-answer families", "Multi-table results", "Calcite results"]


def link(file, label):
    if not (OUT / file).is_file():
        raise FileNotFoundError(file)
    return f'<a href="{escape(file)}">{escape(label)}</a>'


def build_index():
    claims = read_csv(OUT / "paper_numbers.csv")
    bad = [r for r in claims if r["status"] == "MISMATCH"]
    checked = sum(r["status"] != "INFO" for r in claims)
    families = read_csv(OUT / "tables/rq4/families.csv")
    distinct = len({(r["checker"], r["family_id"]) for r in families})
    charts = []
    for number, caption, name in PLOTS:
        pdf = link(f"figures/{name}.pdf", f"Figure {number} · {caption}")
        svg = link(f"figures/{name}.svg", "SVG")
        charts.append(f'<figure><figcaption>{pdf} · {svg}</figcaption>'
                      f'<img loading="lazy" src="figures/{name}.svg" alt="{caption}"></figure>')
    tables = [link("tex/figure1_overview.tex", "Figure 1 · Overview (TikZ)")]
    for index, caption in enumerate(TABLES, 1):
        source, = (OUT / "tex").glob(f"table{index}_*.tex")
        tables.append(link("tex/" + source.name, f"Table {index} · {caption}"))
    rows = []
    for r in families:
        examples = [r["example_id"], *filter(None, r["alternate_id"].split(";"))]
        calls = "<br>".join(link(f"../bugs/{key}/case.json", f"make bug ID={key}") for key in examples)
        title = DISPLAY[r["checker"]] + " · " + r["original_category"].replace("_", " ")
        rows.append(f'<tr><td>{title}<br>{escape(r["located_status"].replace("_", " "))}</td>'
                    f'<td><b>{escape(r["primary_root_cause"])}</b><br>{escape(r["rationale"])}</td>'
                    f'<td>{int(r["cases"]):,}</td><td><code>{calls}</code></td></tr>')
    claim_rows = "".join("<tr>" + "".join(f"<td>{escape(r[k])}</td>" for k in
                         ("where", "claim", "paper", "recomputed", "status")) + "</tr>" for r in claims)
    css = (ROOT / "analysis/viewer.css").read_text()
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SchemaScope · Reproduction report</title><style>{css}</style>
<main><nav>SchemaScope &nbsp; / &nbsp; Archived experiments
<a href="#plots">Figures</a><a href="#numbers">Numbers</a><a href="#examples">Examples</a></nav>
<h1>Reproduction report</h1>
<p>{checked - len(bad)} of {checked} paper checks match. {len(claims)-checked} additional values are
reported for context. This page uses the supplied results. New checker runs are in output/evaluation/.</p>
<h2>LaTeX sources</h2><div class="grid">{"".join(tables)}</div>
<h2 id="plots">Experimental figures</h2><div class="grid">{"".join(charts)}</div>
<h2 id="numbers">Paper numbers</h2>
<p>{link("paper_numbers.csv", "CSV")} · {link("paper_numbers.json", "JSON")}</p>
<details><summary>Inspect {len(claims)} values</summary><div class="scroll"><table>
<thead><tr><th>Section</th><th>Measure</th><th>Paper</th><th>Observed</th><th>Check</th></tr></thead>
<tbody>{claim_rows}</tbody></table></div></details>
<h2 id="examples">Failure examples</h2>
<p>{distinct} families across {sum(int(r["cases"]) for r in families):,} failures. VeriEQL 042 appears
under both outcomes. Open a command to inspect its SQL, schema and expected answers.
Run it from the artifact root. Add PREFIX=1 for a source patch to inspect the step that earned credit.</p>
<label>Filter by checker, cause or example ID<br><input type="search" id="filter" placeholder="e.g. polygon/128"></label>
<div class="scroll"><table><thead><tr><th>Checker and outcome</th><th>Diagnosis</th><th>Cases</th>
<th>Example</th></tr></thead><tbody id="cases">{"".join(rows)}</tbody></table></div>
</main><script>
document.querySelector("#filter").oninput = function() {{
  for (const row of document.querySelectorAll("#cases tr"))
    row.hidden = !row.textContent.toLowerCase().includes(this.value.toLowerCase().trim());
}};
</script></html>"""
    (OUT / "index.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    build_index()
