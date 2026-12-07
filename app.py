# -*- coding: utf-8 -*-
"""
Aplikasi web analisis bibliometrik berbasis graf untuk SLR.
Membaca data/referensi_per_artikel.csv (hasil ekstrak_referensi.py), lalu menampilkan:
- sitasi langsung (karya paling banyak dikutip)
- ko-sitasi (dua referensi dikutip bersama) + peringkat tertinggi
- kopling bibliografis (graf paper-paper)
"""
import csv
import io
import os
from functools import lru_cache
from pathlib import Path

from flask import Flask, Response, abort, jsonify, render_template, request

import analisis as an
from pagerank_app.routes import pagerank_bp

app = Flask(__name__)
app.register_blueprint(pagerank_bp, url_prefix="/pagerank")

DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))

_cache = {"mtime": None, "data": None}


def get_data():
    f = DATA_DIR / "referensi_per_artikel.csv"
    mt = f.stat().st_mtime if f.exists() else None
    if _cache["data"] is None or _cache["mtime"] != mt:
        _cache["data"] = an.muat_data(DATA_DIR)
        _cache["mtime"] = mt
        hitung_kositasi_cache.cache_clear()
        hitung_kopling_cache.cache_clear()
    return _cache["data"]


def param(nama, default, lo, hi):
    try:
        v = int(request.args.get(nama, default))
    except ValueError:
        v = default
    return max(lo, min(hi, v))


def params():
    return {"k": param("k", 3, 1, 50), "w": param("w", 2, 1, 50),
            "s": param("s", 3, 1, 50), "top": param("top", 45, 10, 120)}


@lru_cache(maxsize=32)
def hitung_kositasi_cache(k, w, versi):
    d = get_data()
    pas = an.kositasi(d.refs_per, k, w)
    G = an.graf_dari_pasangan(pas)
    kom, mod, peta = an.klaster(G)
    return pas, G, kom, mod, peta


@lru_cache(maxsize=32)
def hitung_kopling_cache(s, versi):
    d = get_data()
    pas = an.kopling(d.refs_per, s)
    G = an.graf_dari_pasangan(pas)
    kom, mod, peta = an.klaster(G)
    return pas, G, kom, mod, peta


def kositasi_hasil(p):
    return hitung_kositasi_cache(p["k"], p["w"], _cache["mtime"])


def kopling_hasil(p):
    return hitung_kopling_cache(p["s"], _cache["mtime"])


def tabel_klaster(G, kom, rank_fn, n_top=5):
    out = []
    wd = dict(G.degree(weight="weight"))
    for i, c in enumerate(kom, 1):
        top = sorted(c, key=lambda x: -wd[x])[:n_top]
        out.append({"no": i, "anggota": len(c), "top": [rank_fn(x) for x in top]})
    return out


@app.context_processor
def umum():
    return {"p": params(), "nomor_mhs": os.environ.get("NOMOR_MHS", "")}


@app.route("/")
def index():
    d = get_data()
    if not d.ada:
        return render_template("kosong.html")
    frek = an.frekuensi(d.refs_per)
    ringkas = {
        "n_artikel": len(d.artikel),
        "n_dengan_ref": len(d.refs_per),
        "n_ref_unik": len(frek),
        "n_ref_total": sum(frek.values()),
        "rata_ref": round(sum(frek.values()) / max(1, len(d.refs_per)), 1),
    }
    teratas = [{"label": an.label_ref(d, r), "judul": d.meta.get(r, {}).get("judul", ""),
                "doi": d.meta.get(r, {}).get("doi", ""), "n": n}
               for r, n in frek.most_common(15)]
    return render_template("index.html", r=ringkas, teratas=teratas)


@app.route("/sitasi")
def sitasi():
    d = get_data()
    if not d.ada:
        return render_template("kosong.html")
    frek = an.frekuensi(d.refs_per)
    p = params()
    baris = [{"label": an.label_ref(d, r), "judul": d.meta.get(r, {}).get("judul", ""),
              "sumber": d.meta.get(r, {}).get("sumber", ""),
              "tahun": d.meta.get(r, {}).get("tahun", ""), "n": n}
             for r, n in frek.most_common(50) if n >= p["k"]]
    return render_template("sitasi.html", baris=baris)


@app.route("/kositasi")
def kositasi_halaman():
    d = get_data()
    if not d.ada:
        return render_template("kosong.html")
    p = params()
    pas, G, kom, mod, peta = kositasi_hasil(p)
    rank = an.peringkat_kositasi(G)
    top_pasangan = [{"a": an.label_ref(d, a), "ja": d.meta.get(a, {}).get("judul", ""),
                     "b": an.label_ref(d, b), "jb": d.meta.get(b, {}).get("judul", ""),
                     "w": w} for (a, b), w in pas.most_common(25)]
    top_ref = [{"label": an.label_ref(d, r), "judul": d.meta.get(r, {}).get("judul", ""),
                "sumber": d.meta.get(r, {}).get("sumber", ""), "wd": wd, "deg": dg,
                "klaster": peta.get(r, 0)} for r, wd, dg in rank[:25]]
    jurnal = an.peringkat_jurnal(d, rank)[:15]
    bw = [{"label": an.label_ref(d, n), "nilai": round(v, 4)}
          for n, v in an.betweenness_top(G)]
    return render_template("kositasi.html", top_pasangan=top_pasangan, top_ref=top_ref,
                           jurnal=jurnal, m=an.metrik(G), mod=round(mod, 3),
                           klaster=tabel_klaster(G, kom, lambda x: an.label_ref(d, x)),
                           bw=bw, n_pasangan=len(pas),
                           svg=an.graf_svg(G, peta, lambda n: an.label_ref(d, n), p["top"]),
                           png_url=f"/gambar/kositasi.png?k={p['k']}&w={p['w']}&top={p['top']}")


@app.route("/kopling")
def kopling_halaman():
    d = get_data()
    if not d.ada:
        return render_template("kosong.html")
    p = params()
    pas, G, kom, mod, peta = kopling_hasil(p)
    top_pasangan = [{"a": an.label_artikel(d, a), "b": an.label_artikel(d, b), "w": w}
                    for (a, b), w in pas.most_common(25)]
    return render_template("kopling.html", top_pasangan=top_pasangan, m=an.metrik(G),
                           mod=round(mod, 3), n_pasangan=len(pas),
                           klaster=tabel_klaster(G, kom, lambda x: an.label_artikel(d, x)),
                           svg=an.graf_svg(G, peta, lambda n: d.artikel[n]["judul"][:28], p["top"]),
                           png_url=f"/gambar/kopling.png?s={p['s']}&top={p['top']}")


@app.route("/artikel")
def artikel_daftar():
    d = get_data()
    if not d.ada:
        return render_template("kosong.html")
    baris = sorted(d.artikel.items(), key=lambda x: (x[1]["tahun"] or "", x[1]["judul"]))
    return render_template("artikel.html", baris=baris)


@app.route("/artikel/<path:doi>")
def artikel_detail(doi):
    d = get_data()
    if doi not in d.artikel:
        abort(404)
    refs = sorted(d.refs_per.get(doi, []), key=lambda r: d.meta.get(r, {}).get("tahun", ""))
    return render_template("artikel_detail.html", doi=doi, a=d.artikel[doi],
                           refs=[(r, an.label_ref(d, r), d.meta.get(r, {})) for r in refs])


# ---------------------------- gambar & unduhan -----------------------------
@app.route("/gambar/<jenis>.png")
def gambar(jenis):
    d = get_data()
    if not d.ada:
        abort(404)
    p = params()
    if jenis == "kositasi":
        pas, G, kom, mod, peta = kositasi_hasil(p)
        png = an.gambar(G, peta, lambda n: an.label_ref(d, n),
                        f"Graf ko-sitasi (k={p['k']}, w={p['w']}); warna = klaster Louvain", p["top"])
    elif jenis == "kopling":
        pas, G, kom, mod, peta = kopling_hasil(p)
        png = an.gambar(G, peta, lambda n: d.artikel[n]["judul"][:28],
                        f"Graf paper-paper / kopling bibliografis (s={p['s']})", p["top"])
    else:
        abort(404)
    return Response(png, mimetype="image/png")


def csv_response(nama, header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={nama}"})


@app.route("/unduh/<jenis>")
def unduh(jenis):
    d = get_data()
    if not d.ada:
        abort(404)
    p = params()
    if jenis == "kositasi_pasangan.csv":
        pas, *_ = kositasi_hasil(p)
        return csv_response(jenis, ["ref_A", "judul_A", "ref_B", "judul_B", "bobot"],
                            [[an.label_ref(d, a), d.meta.get(a, {}).get("judul", ""),
                              an.label_ref(d, b), d.meta.get(b, {}).get("judul", ""), w]
                             for (a, b), w in pas.most_common()])
    if jenis == "kositasi_peringkat.csv":
        pas, G, kom, mod, peta = kositasi_hasil(p)
        return csv_response(jenis, ["peringkat", "referensi", "judul", "jurnal",
                                    "total_bobot_kositasi", "jumlah_mitra", "klaster"],
                            [[i, an.label_ref(d, r), d.meta.get(r, {}).get("judul", ""),
                              d.meta.get(r, {}).get("sumber", ""), wd, dg, peta.get(r, 0)]
                             for i, (r, wd, dg) in enumerate(an.peringkat_kositasi(G), 1)])
    if jenis == "kopling_pasangan.csv":
        pas, *_ = kopling_hasil(p)
        return csv_response(jenis, ["artikel_A", "artikel_B", "referensi_bersama"],
                            [[d.artikel[a]["judul"], d.artikel[b]["judul"], w]
                             for (a, b), w in pas.most_common()])
    if jenis == "kositasi.graphml":
        pas, G, kom, mod, peta = kositasi_hasil(p)
        return Response(an.graphml_bytes(G, lambda n: an.label_ref(d, n), peta),
                        mimetype="application/xml",
                        headers={"Content-Disposition": f"attachment; filename={jenis}"})
    if jenis == "kopling.graphml":
        pas, G, kom, mod, peta = kopling_hasil(p)
        return Response(an.graphml_bytes(G, lambda n: d.artikel[n]["judul"][:60], peta),
                        mimetype="application/xml",
                        headers={"Content-Disposition": f"attachment; filename={jenis}"})
    abort(404)


@app.route("/api/kositasi")
def api_kositasi():
    d = get_data()
    if not d.ada:
        abort(404)
    p = params()
    pas, G, kom, mod, peta = kositasi_hasil(p)
    return jsonify({
        "parameter": p, "modularity": mod,
        "peringkat": [{"referensi": an.label_ref(d, r), "judul": d.meta.get(r, {}).get("judul", ""),
                       "total_bobot": wd, "jumlah_mitra": dg}
                      for r, wd, dg in an.peringkat_kositasi(G)[:50]],
        "pasangan_teratas": [{"a": an.label_ref(d, a), "b": an.label_ref(d, b), "bobot": w}
                             for (a, b), w in pas.most_common(50)]})


@app.route("/kesehatan")
def kesehatan():
    return jsonify({"status": "ok", "data_tersedia": get_data().ada})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))