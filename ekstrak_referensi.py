#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ekstrak_referensi.py
====================
Lanjutan dari slr_fetch.py. Membaca hasil_slr/hasil_gabungan.csv, lalu:

  1. Mengekstrak daftar referensi tiap artikel (OpenAlex; cadangan: Crossref)
  2. Membuat graph sitasi  (artikel -> referensi yang dikutip)
  3. Analisis KOSITASI     (dua referensi yang dikutip oleh artikel yang sama)
  4. Bonus: bibliographic coupling (dua artikel yang mengutip referensi yang sama)

Cara pakai (PowerShell, di folder yang sama dengan hasil_slr):
    pip install requests networkx matplotlib
    python ekstrak_referensi.py --email emailkamu@kampus.ac.id

Tidak butuh API key. Bisa dihentikan lalu dijalankan lagi (data tersimpan di cache).
"""
import argparse
import csv
import itertools
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests
import networkx as nx

OPENALEX = "https://api.openalex.org"
CROSSREF = "https://api.crossref.org/works/"


def log(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


# --------------------------------------------------------------------------
# HTTP + cache
# --------------------------------------------------------------------------
class Klien:
    def __init__(self, email, cache_path):
        self.email = email
        self.s = requests.Session()
        self.s.headers["User-Agent"] = f"SLR-kuliah (mailto:{email})"
        self.cache_path = Path(cache_path)
        self.cache = {}
        if self.cache_path.exists():
            self.cache = json.loads(self.cache_path.read_text(encoding="utf-8"))

    def simpan(self):
        self.cache_path.write_text(json.dumps(self.cache), encoding="utf-8")

    def get(self, url, params=None, tries=4):
        """Return (status, json|None). Mengulang saat 429/5xx."""
        for i in range(tries):
            try:
                r = self.s.get(url, params=params, timeout=40)
            except requests.RequestException:
                time.sleep(2 * (i + 1))
                continue
            if r.status_code == 200:
                return 200, r.json()
            if r.status_code == 404:
                return 404, None
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(3 * (i + 1))
                continue
            return r.status_code, None
        return 0, None


def bersih_doi(doi):
    d = (doi or "").strip().lower()
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
    return d


def oa_short(oa_id):
    return (oa_id or "").rsplit("/", 1)[-1]


# --------------------------------------------------------------------------
# Ekstrak referensi satu artikel
# --------------------------------------------------------------------------
def ambil_artikel(k, doi):
    """Return dict: {id, doi, refs:[id...], sumber} atau None."""
    key = "art:" + doi
    if key in k.cache:
        return k.cache[key]

    hasil = None
    st, js = k.get(f"{OPENALEX}/works/doi:{quote(doi, safe='/:()')}",
                   {"select": "id,doi,referenced_works", "mailto": k.email})
    if st == 200 and js:
        refs = [oa_short(x) for x in js.get("referenced_works", [])]
        if refs:
            hasil = {"id": oa_short(js["id"]), "doi": doi, "refs": refs,
                     "sumber": "openalex"}
        else:
            hasil = {"id": oa_short(js["id"]), "doi": doi, "refs": [],
                     "sumber": "openalex-kosong"}

    # cadangan: Crossref (hanya referensi yang punya DOI)
    if hasil is None or not hasil["refs"]:
        st, js = k.get(CROSSREF + quote(doi, safe="/:()"),
                       {"mailto": k.email})
        if st == 200 and js:
            refs = []
            for r in js.get("message", {}).get("reference", []):
                d = bersih_doi(r.get("DOI", ""))
                if d:
                    refs.append("doi:" + d)
            if refs:
                pid = hasil["id"] if hasil else "doi:" + doi
                hasil = {"id": pid, "doi": doi, "refs": refs, "sumber": "crossref"}

    if hasil is None:
        hasil = {"id": "doi:" + doi, "doi": doi, "refs": [], "sumber": "tidak-ditemukan"}
    k.cache[key] = hasil
    return hasil


# --------------------------------------------------------------------------
# Metadata referensi (judul, tahun, penulis) dari OpenAlex, per batch
# --------------------------------------------------------------------------
def ambil_meta_ref(k, ids):
    perlu = [i for i in ids if i.startswith("W") and ("meta:" + i) not in k.cache]
    for i in range(0, len(perlu), 50):
        batch = perlu[i:i + 50]
        st, js = k.get(f"{OPENALEX}/works", {
            "filter": "openalex_id:" + "|".join(batch),
            "per-page": 50,
            "select": "id,doi,title,publication_year,authorships,primary_location",
            "mailto": k.email})
        got = set()
        if st == 200 and js:
            for w in js.get("results", []):
                wid = oa_short(w["id"])
                pen = ""
                au = w.get("authorships") or []
                if au:
                    nama = (au[0].get("author") or {}).get("display_name") or ""
                    pen = nama.split()[-1] if nama else ""
                src = ((w.get("primary_location") or {}).get("source") or {})
                k.cache["meta:" + wid] = {
                    "title": w.get("title") or "",
                    "year": w.get("publication_year") or "",
                    "doi": bersih_doi(w.get("doi") or ""),
                    "first_author": pen,
                    "source": src.get("display_name") or ""}
                got.add(wid)
        for wid in batch:                       # yang tidak ketemu: tandai kosong
            if wid not in got:
                k.cache.setdefault("meta:" + wid, {"title": "", "year": "",
                                                    "doi": "", "first_author": "", "source": ""})
        k.simpan()
        time.sleep(0.2)
    out = {}
    for i in ids:
        if i.startswith("doi:"):
            out[i] = {"title": "", "year": "", "doi": i[4:], "first_author": "", "source": ""}
        else:
            out[i] = k.cache.get("meta:" + i, {"title": "", "year": "",
                                                "doi": "", "first_author": "", "source": ""})
    return out


def label(rid, meta):
    m = meta.get(rid, {})
    a, y = m.get("first_author", ""), m.get("year", "")
    if a or y:
        return f"{a} {y}".strip()
    return m.get("doi") or rid


# --------------------------------------------------------------------------
# Analisis (murni, tanpa jaringan)
# --------------------------------------------------------------------------
def hitung_kositasi(refs_per_artikel, min_bobot=2):
    """refs_per_artikel: {artikel_id: set(ref_id)}.  Return Counter {(a,b): bobot}."""
    c = Counter()
    for refs in refs_per_artikel.values():
        for a, b in itertools.combinations(sorted(refs), 2):
            c[(a, b)] += 1
    return Counter({p: w for p, w in c.items() if w >= min_bobot})


def hitung_coupling(refs_per_artikel, min_bobot=1):
    """Dua artikel yang mengutip referensi yang sama; bobot = jumlah referensi bersama."""
    ids = sorted(refs_per_artikel)
    c = Counter()
    for a, b in itertools.combinations(ids, 2):
        n = len(refs_per_artikel[a] & refs_per_artikel[b])
        if n >= min_bobot:
            c[(a, b)] = n
    return c


def tulis_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def gambar_png(G, path, judul, top_n=40, label_fn=None):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        log("matplotlib tidak ada -> gambar PNG dilewati (graphml tetap dibuat)")
        return
    if G.number_of_nodes() == 0:
        return
    deg = dict(G.degree(weight="weight"))
    top = sorted(deg, key=deg.get, reverse=True)[:top_n]
    H = G.subgraph(top)
    pos = nx.spring_layout(H, seed=7, k=1.2 / max(1, H.number_of_nodes()) ** 0.5)
    fig, ax = plt.subplots(figsize=(13, 10))
    ws = [H[u][v].get("weight", 1) for u, v in H.edges()]
    mx = max(ws) if ws else 1
    nx.draw_networkx_edges(H, pos, ax=ax, alpha=0.35,
                           width=[0.5 + 3.5 * w / mx for w in ws])
    ukuran = [80 + 40 * deg[n] for n in H.nodes()]
    warna = ["#E4572E" if H.nodes[n].get("tipe") == "artikel" else "#2E86AB"
             for n in H.nodes()]
    nx.draw_networkx_nodes(H, pos, ax=ax, node_size=ukuran, node_color=warna, alpha=0.9)
    labels = {n: (label_fn(n) if label_fn else str(n)) for n in H.nodes()}
    nx.draw_networkx_labels(H, pos, labels=labels, ax=ax, font_size=7)
    ax.set_title(judul)
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def analisis(artikel, meta, out_dir, min_kositasi=2, top_n=40):
    """artikel: list dict {id, doi, title, year, refs}. meta: {ref_id: {...}}."""
    out_dir = Path(out_dir)
    out_dir.mkdir(exist_ok=True)
    judul_art = {a["id"]: a for a in artikel}
    refs_per = {a["id"]: set(a["refs"]) for a in artikel if a["refs"]}

    # 1. tabel referensi per artikel
    rows = []
    for a in artikel:
        for r in a["refs"]:
            m = meta.get(r, {})
            rows.append([a["doi"], a["title"], r, m.get("doi", ""),
                         m.get("title", ""), m.get("year", ""), m.get("first_author", ""),
                         m.get("source", "")])
    tulis_csv(out_dir / "referensi_per_artikel.csv",
              ["artikel_doi", "artikel_judul", "ref_id", "ref_doi", "ref_judul",
               "ref_tahun", "ref_penulis_pertama", "ref_sumber"], rows)

    # 2. ringkasan per artikel
    tulis_csv(out_dir / "ringkasan_per_artikel.csv",
              ["doi", "judul", "tahun", "jumlah_referensi", "sumber_data"],
              [[a["doi"], a["title"], a["year"], len(a["refs"]), a["sumber"]]
               for a in artikel])

    # 3. frekuensi referensi (paling sering dikutip)
    frek = Counter(r for refs in refs_per.values() for r in refs)
    tulis_csv(out_dir / "referensi_terbanyak_dikutip.csv",
              ["ref_id", "ref_doi", "ref_judul", "ref_tahun", "dikutip_oleh_n_artikel"],
              [[r, meta.get(r, {}).get("doi", ""), meta.get(r, {}).get("title", ""),
                meta.get(r, {}).get("year", ""), n] for r, n in frek.most_common()])

    # 4. graph sitasi: artikel -> referensi
    G = nx.DiGraph()
    for aid, refs in refs_per.items():
        a = judul_art[aid]
        G.add_node(aid, tipe="artikel", label=(a["title"] or aid)[:80], tahun=str(a["year"]))
        for r in refs:
            if r not in G:
                G.add_node(r, tipe="referensi", label=label(r, meta),
                           tahun=str(meta.get(r, {}).get("year", "")))
            G.add_edge(aid, r, weight=1)
    nx.write_graphml(G, out_dir / "graph_sitasi.graphml")
    # untuk gambar: hanya referensi yang dikutip >= min_kositasi artikel
    pop = {r for r, n in frek.items() if n >= 2}
    Gs = nx.Graph()
    for aid, refs in refs_per.items():
        for r in refs & pop:
            Gs.add_node(aid, tipe="artikel", label=judul_art[aid]["doi"])
            Gs.add_node(r, tipe="referensi", label=label(r, meta))
            Gs.add_edge(aid, r, weight=1)
    gambar_png(Gs, out_dir / "graph_sitasi.png",
               "Graph sitasi (merah = artikel, biru = referensi yang dikutip >=2 artikel)",
               top_n, label_fn=lambda n: Gs.nodes[n]["label"] if Gs.nodes[n]["tipe"] == "referensi" else "")

    # 5. kositasi
    ko = hitung_kositasi(refs_per, min_kositasi)
    tulis_csv(out_dir / "kositasi_pasangan.csv",
              ["ref_A", "judul_A", "ref_B", "judul_B", "jumlah_artikel_pengutip_bersama"],
              [[a, meta.get(a, {}).get("title", "") or label(a, meta),
                b, meta.get(b, {}).get("title", "") or label(b, meta), w]
               for (a, b), w in ko.most_common()])
    K = nx.Graph()
    for (a, b), w in ko.items():
        for n in (a, b):
            if n not in K:
                K.add_node(n, tipe="referensi", label=label(n, meta),
                           judul=(meta.get(n, {}).get("title", "") or "")[:100])
        K.add_edge(a, b, weight=w)
    nx.write_graphml(K, out_dir / "graph_kositasi.graphml")
    gambar_png(K, out_dir / "graph_kositasi.png",
               f"Graph kositasi (bobot = jumlah artikel pengutip bersama, minimum {min_kositasi})",
               top_n, label_fn=lambda n: K.nodes[n]["label"])

    # 6. bibliographic coupling (bonus)
    cp = hitung_coupling(refs_per, 1)
    tulis_csv(out_dir / "coupling_pasangan_artikel.csv",
              ["artikel_A", "judul_A", "artikel_B", "judul_B", "jumlah_referensi_bersama"],
              [[judul_art[a]["doi"], judul_art[a]["title"], judul_art[b]["doi"],
                judul_art[b]["title"], w] for (a, b), w in cp.most_common()])

    return {"artikel_dgn_referensi": len(refs_per), "artikel_total": len(artikel),
            "referensi_unik": len(frek), "pasangan_kositasi": len(ko),
            "pasangan_coupling": len(cp)}


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def baca_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--email", required=True, help="email kamu (sopan ke API OpenAlex/Crossref)")
    ap.add_argument("--csv", default="hasil_slr/hasil_gabungan.csv")
    ap.add_argument("--out", default="hasil_referensi")
    ap.add_argument("--min-kositasi", type=int, default=2,
                    help="minimal jumlah artikel pengutip bersama (default 2)")
    ap.add_argument("--top", type=int, default=40, help="jumlah node pada gambar PNG")
    ap.add_argument("--batas", type=int, default=0, help="uji coba: hanya N artikel pertama")
    a = ap.parse_args()

    if not Path(a.csv).exists():
        sys.exit(f"File {a.csv} tidak ditemukan. Jalankan dari folder yang berisi hasil_slr.")
    out = Path(a.out)
    out.mkdir(exist_ok=True)
    k = Klien(a.email, out / "cache_referensi.json")

    baris = baca_csv(a.csv)
    if a.batas:
        baris = baris[:a.batas]
    log(f"{len(baris)} artikel dibaca dari {a.csv}")

    artikel, tanpa_doi = [], []
    for n, row in enumerate(baris, 1):
        doi = bersih_doi(row.get("doi", ""))
        if not doi:
            tanpa_doi.append(row)
            continue
        info = ambil_artikel(k, doi)
        artikel.append({**info, "title": row.get("title", ""), "year": row.get("year", "")})
        if n % 20 == 0:
            k.simpan()
            log(f"  {n}/{len(baris)} artikel diproses")
        time.sleep(0.12)
    k.simpan()

    semua_ref = sorted({r for x in artikel for r in x["refs"]})
    log(f"Mengambil metadata untuk {len(semua_ref)} referensi unik ...")
    meta = ambil_meta_ref(k, semua_ref)

    if tanpa_doi:
        tulis_csv(out / "artikel_tanpa_doi.csv", ["judul", "tahun", "sumber"],
                  [[r.get("title", ""), r.get("year", ""), r.get("source", "")] for r in tanpa_doi])
    kosong = [x for x in artikel if not x["refs"]]
    if kosong:
        tulis_csv(out / "artikel_referensi_kosong.csv", ["doi", "sumber_data"],
                  [[x["doi"], x["sumber"]] for x in kosong])

    ringkas = analisis(artikel, meta, out, a.min_kositasi, a.top)
    log("SELESAI")
    log(f"  Artikel dengan referensi : {ringkas['artikel_dgn_referensi']} dari {ringkas['artikel_total']}"
        f" (tanpa DOI: {len(tanpa_doi)})")
    log(f"  Referensi unik           : {ringkas['referensi_unik']}")
    log(f"  Pasangan kositasi (>={a.min_kositasi}) : {ringkas['pasangan_kositasi']}")
    log(f"  Pasangan coupling        : {ringkas['pasangan_coupling']}")
    log(f"  Hasil di folder          : {out}")


if __name__ == "__main__":
    main()
