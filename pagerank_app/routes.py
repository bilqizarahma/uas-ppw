import csv
import io
import uuid

from flask import Blueprint, render_template, request, redirect, url_for, abort, Response

from .crawler import Crawler
from .pagerank import pagerank

pagerank_bp = Blueprint("pagerank", __name__, template_folder="templates")
RESULTS = {}  # penyimpanan hasil di memori

# ===== KONFIGURASI TETAP (diatur developer) =====
DELAY = 0.5            # jeda antar request (detik)
DAMPING = 0.85         # damping factor PageRank
MODE = "domain"        # "domain" = antar website, "page" = antar halaman
RESPECT_ROBOTS = True  # patuhi robots.txt
# =================================================


def to_int(value, default, lo, hi):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


@pagerank_bp.route("/")
def index():
    return render_template("pagerank/index.html")


@pagerank_bp.route("/crawl", methods=["POST"])
def crawl():
    raw = request.form.get("urls", "")
    seeds = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        if not line.startswith(("http://", "https://")):
            line = "https://" + line
        seeds.append(line)
    if not seeds:
        return render_template("pagerank/index.html", error="Masukkan minimal satu URL."), 400

    # Batas kedalaman (selalu berlaku)
    max_depth = to_int(request.form.get("max_depth"), 2, 1, 50)

    # Batas jumlah halaman (pilihan user)
    limit_type = request.form.get("limit_type", "limited")
    if limit_type == "unlimited":
        max_pages = None
        per_domain = None
    else:
        max_pages = to_int(request.form.get("max_pages"), 100, 1, 1000000)
        pd_raw = request.form.get("per_domain", "").strip()
        per_domain = to_int(pd_raw, None, 1, 1000000) if pd_raw else None

    crawler = Crawler(seeds, max_depth=max_depth, max_pages=max_pages,
                      per_domain=per_domain, delay=DELAY, mode=MODE,
                      respect_robots=RESPECT_ROBOTS)
    data = crawler.crawl()

    scores, iterasi = pagerank(data["nodes"], data["edges"], d=DAMPING)
    ranking = sorted(scores.items(), key=lambda x: x[1], reverse=True)

    in_deg = {n: 0 for n in data["nodes"]}
    out_deg = {n: 0 for n in data["nodes"]}
    for s, t in data["edges"]:
        out_deg[s] += 1
        in_deg[t] += 1

    table = [
        {"rank": i + 1, "node": n, "score": s, "in": in_deg[n], "out": out_deg[n],
         "depth": data["node_depth"].get(n, 0), "visited": n in data["visited_nodes"]}
        for i, (n, s) in enumerate(ranking)
    ]

    rid = uuid.uuid4().hex[:10]
    RESULTS[rid] = {
        "seeds": seeds, "mode": MODE, "damping": DAMPING, "iterasi": iterasi,
        "max_depth": max_depth,
        "table": table, "edges": data["edges"], "log": data["log"],
        "n_nodes": len(data["nodes"]), "n_edges": len(data["edges"]),
    }
    return redirect(url_for("pagerank.result", rid=rid))


@pagerank_bp.route("/result/<rid>")
def result(rid):
    res = RESULTS.get(rid)
    if not res:
        abort(404)
    top_score = res["table"][0]["score"] if res["table"] else 1
    graph_nodes = [
        {
            "id": r["node"],
            "label": r["node"] if len(r["node"]) <= 30 else r["node"][:27] + "...",
            "value": r["score"] / top_score * 40 + 5,
            "title": (f"{r['node']}\nPageRank: {r['score']:.6f}\nIn: {r['in']} | Out: {r['out']}"
                      f"\nKedalaman: {r['depth']}"
                      f"\nStatus: {'dikunjungi' if r['visited'] else 'hanya ditemukan'}"),
            "depth": r["depth"],
            "isTop": r["rank"] == 1,
        }
        for r in res["table"]
    ]
    graph_edges = [{"from": s, "to": t} for s, t in res["edges"]]
    return render_template("pagerank/result.html", rid=rid, res=res,
                           graph_nodes=graph_nodes, graph_edges=graph_edges)


@pagerank_bp.route("/download/<rid>")
def download(rid):
    res = RESULTS.get(rid)
    if not res:
        abort(404)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["rank", "node", "pagerank", "inlink", "outlink"])
    for r in res["table"]:
        w.writerow([r["rank"], r["node"], f"{r['score']:.8f}", r["in"], r["out"]])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=pagerank_{rid}.csv"})