# -*- coding: utf-8 -*-
"""Logika analisis bibliometrik: sitasi, ko-sitasi, kopling bibliografis, klaster."""
import csv
import io
import itertools
import threading
from collections import Counter, defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import networkx as nx  # noqa: E402

_plot_lock = threading.Lock()
PALET = ["#2E86AB", "#E4572E", "#76B041", "#F2A541", "#8E5572", "#17BEBB",
         "#A1869E", "#C44536", "#4F6D7A", "#9C8F3E"]


# ----------------------------------------------------------------------------
# Memuat data
# ----------------------------------------------------------------------------
class Data:
    def __init__(self):
        self.artikel = {}      # doi -> {judul, tahun, n_ref, sumber}
        self.refs_per = {}     # doi -> set(ref_id)
        self.meta = {}         # ref_id -> {judul, tahun, doi, penulis, sumber}
        self.ada = False


def _baca(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def muat_data(folder):
    d = Data()
    folder = Path(folder)
    f_ref = folder / "referensi_per_artikel.csv"
    if not f_ref.exists():
        return d
    refs_per = defaultdict(set)
    for r in _baca(f_ref):
        doi = r["artikel_doi"]
        rid = r["ref_id"]
        refs_per[doi].add(rid)
        d.artikel.setdefault(doi, {"judul": r.get("artikel_judul", ""), "tahun": "",
                                   "n_ref": 0, "sumber": ""})
        if rid not in d.meta:
            d.meta[rid] = {"judul": r.get("ref_judul", ""), "tahun": r.get("ref_tahun", ""),
                           "doi": r.get("ref_doi", ""),
                           "penulis": r.get("ref_penulis_pertama", ""),
                           "sumber": r.get("ref_sumber", "")}
    f_rk = folder / "ringkasan_per_artikel.csv"
    if f_rk.exists():
        for r in _baca(f_rk):
            d.artikel[r["doi"]] = {"judul": r.get("judul", ""), "tahun": r.get("tahun", ""),
                                   "n_ref": int(r.get("jumlah_referensi") or 0),
                                   "sumber": r.get("sumber_data", "")}
    for doi, refs in refs_per.items():
        d.artikel[doi]["n_ref"] = len(refs)
    d.refs_per = {doi: set(refs) for doi, refs in refs_per.items()}
    d.ada = True
    return d


def label_ref(d, rid):
    m = d.meta.get(rid, {})
    a, y = m.get("penulis", ""), m.get("tahun", "")
    if a or y:
        return f"{a} {y}".strip()
    return m.get("doi") or rid


def label_artikel(d, doi):
    a = d.artikel.get(doi, {})
    return (a.get("judul") or doi)[:60]


# ----------------------------------------------------------------------------
# Perhitungan
# ----------------------------------------------------------------------------
def frekuensi(refs_per):
    c = Counter()
    for refs in refs_per.values():
        c.update(refs)
    return c


def filter_k(refs_per, k):
    """Pertahankan hanya referensi yang dikutip oleh >= k artikel."""
    frek = frekuensi(refs_per)
    ok = {r for r, n in frek.items() if n >= k}
    return {doi: refs & ok for doi, refs in refs_per.items()}


def kositasi(refs_per, k=2, w=2):
    """Counter {(ref_a, ref_b): jumlah artikel pengutip bersama}, hanya bobot >= w."""
    c = Counter()
    for refs in filter_k(refs_per, k).values():
        for a, b in itertools.combinations(sorted(refs), 2):
            c[(a, b)] += 1
    return Counter({p: n for p, n in c.items() if n >= w})


def kopling(refs_per, s=2):
    """Counter {(artikel_a, artikel_b): jumlah referensi bersama}, hanya >= s."""
    indeks = defaultdict(list)
    for doi, refs in refs_per.items():
        for r in refs:
            indeks[r].append(doi)
    c = Counter()
    for papers in indeks.values():
        for a, b in itertools.combinations(sorted(papers), 2):
            c[(a, b)] += 1
    return Counter({p: n for p, n in c.items() if n >= s})


def graf_dari_pasangan(pasangan):
    G = nx.Graph()
    for (a, b), w in pasangan.items():
        G.add_edge(a, b, weight=w)
    return G


def klaster(G):
    """Louvain. Return (daftar_klaster [set], modularity, peta node->nomor)."""
    if G.number_of_nodes() == 0 or G.number_of_edges() == 0:
        return [], 0.0, {}
    kom = nx.community.louvain_communities(G, weight="weight", seed=7)
    kom = sorted(kom, key=len, reverse=True)
    peta = {n: i + 1 for i, c in enumerate(kom) for n in c}
    mod = nx.community.modularity(G, kom, weight="weight")
    return kom, mod, peta


def peringkat_kositasi(G):
    """Referensi diurutkan berdasarkan total bobot ko-sitasi (weighted degree)."""
    wd = dict(G.degree(weight="weight"))
    dg = dict(G.degree())
    return sorted(((n, wd[n], dg[n]) for n in G.nodes()), key=lambda x: (-x[1], -x[2]))


def peringkat_jurnal(d, rank):
    tot, jml = Counter(), Counter()
    for rid, wd, _ in rank:
        s = d.meta.get(rid, {}).get("sumber", "").strip()
        if s:
            tot[s] += wd
            jml[s] += 1
    return [(s, t, jml[s]) for s, t in tot.most_common()]


def metrik(G):
    if G.number_of_nodes() == 0:
        return {"node": 0, "edge": 0, "density": 0.0}
    return {"node": G.number_of_nodes(), "edge": G.number_of_edges(),
            "density": round(nx.density(G), 4)}


def betweenness_top(G, n=5):
    if G.number_of_nodes() < 3:
        return []
    b = nx.betweenness_centrality(G, k=min(300, G.number_of_nodes()), seed=7)
    return sorted(b.items(), key=lambda x: -x[1])[:n]


# ----------------------------------------------------------------------------
# Gambar
# ----------------------------------------------------------------------------
def gambar(G, peta_klaster, label_fn, judul, top_n=45):
    """Return bytes PNG. Hanya top_n node dengan weighted degree tertinggi."""
    buf = io.BytesIO()
    with _plot_lock:
        fig, ax = plt.subplots(figsize=(12, 9))
        if G.number_of_nodes() == 0:
            ax.text(0.5, 0.5, "Tidak ada data pada ambang ini.\nTurunkan nilai k / w / s.",
                    ha="center", va="center", fontsize=14)
            ax.axis("off")
        else:
            wd = dict(G.degree(weight="weight"))
            top = sorted(wd, key=wd.get, reverse=True)[:top_n]
            H = G.subgraph(top)
            pos = nx.spring_layout(H, seed=7, weight="weight",
                                   k=1.5 / max(1, H.number_of_nodes()) ** 0.5)
            ws = [H[u][v]["weight"] for u, v in H.edges()]
            mx = max(ws) if ws else 1
            nx.draw_networkx_edges(H, pos, ax=ax, alpha=0.35,
                                   width=[0.5 + 4 * w / mx for w in ws])
            warna = [PALET[(peta_klaster.get(n, 1) - 1) % len(PALET)] for n in H.nodes()]
            ukuran = [min(1000, 90 + 12 * wd[n]) for n in H.nodes()]
            nx.draw_networkx_nodes(H, pos, ax=ax, node_size=ukuran, node_color=warna,
                                   alpha=0.92, linewidths=0.6, edgecolors="white")
            nx.draw_networkx_labels(H, pos, labels={n: label_fn(n) for n in H.nodes()},
                                    ax=ax, font_size=7)
            ax.axis("off")
        ax.set_title(judul, fontsize=11)
        fig.tight_layout()
        fig.savefig(buf, format="png", dpi=130)
        plt.close(fig)
    return buf.getvalue()


def graphml_bytes(G, label_fn, peta_klaster):
    H = nx.Graph()
    for n in G.nodes():
        H.add_node(n, label=label_fn(n), klaster=int(peta_klaster.get(n, 0)))
    for a, b, dd in G.edges(data=True):
        H.add_edge(a, b, weight=int(dd["weight"]))
    buf = io.BytesIO()
    nx.write_graphml(H, buf)
    return buf.getvalue()


def graf_svg(G, peta_klaster, label_fn, top_n=45, W=1000, H=700):
    """SVG interaktif (zoom/geser dilakukan JavaScript di halaman). None jika graf kosong."""
    if G.number_of_nodes() == 0:
        return None
    wd = dict(G.degree(weight="weight"))
    top = sorted(wd, key=wd.get, reverse=True)[:top_n]
    S = G.subgraph(top)
    pos = nx.spring_layout(S, seed=7, weight="weight",
                           k=1.5 / max(1, S.number_of_nodes()) ** 0.5)
    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)

    def peta_x(v):
        return 70 + (v - x0) / ((x1 - x0) or 1) * (W - 140)

    def peta_y(v):
        return 50 + (v - y0) / ((y1 - y0) or 1) * (H - 100)

    ws = [S[u][v]["weight"] for u, v in S.edges()]
    mx = max(ws) if ws else 1
    garis, titik, teks = [], [], []
    for u, v in S.edges():
        w = S[u][v]["weight"]
        garis.append(f'<line x1="{peta_x(pos[u][0]):.1f}" y1="{peta_y(pos[u][1]):.1f}" '
                     f'x2="{peta_x(pos[v][0]):.1f}" y2="{peta_y(pos[v][1]):.1f}" '
                     f'stroke-width="{0.5 + 3.5 * w / mx:.2f}"><title>bobot {w}</title></line>')
    for n in S.nodes():
        cx, cy = peta_x(pos[n][0]), peta_y(pos[n][1])
        warna = PALET[(peta_klaster.get(n, 1) - 1) % len(PALET)]
        r = 6 + min(18, 2.2 * wd[n] ** 0.5)
        lab = escape(str(label_fn(n)))
        titik.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{warna}">'
                     f'<title>{lab} | total bobot {wd[n]} | klaster {peta_klaster.get(n, 0)}</title></circle>')
        teks.append(f'<text x="{cx:.1f}" y="{cy + r + 11:.1f}" text-anchor="middle">{lab}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" '
            f'aria-label="Graf jaringan">'
            f'<g id="vp"><g class="e">{"".join(garis)}</g><g class="n">{"".join(titik)}</g>'
            f'<g class="t">{"".join(teks)}</g></g></svg>')