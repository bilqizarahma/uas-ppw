import re
import time
from collections import deque
from urllib.parse import urljoin, urlparse, urldefrag
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "LabCrawler/1.0 (tugas kuliah Pencarian dan Penambangan Web)"}
SKIP_EXT = (
    ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico", ".pdf", ".zip",
    ".rar", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".mp3", ".mp4",
    ".avi", ".css", ".js", ".xml", ".json",
)

# Host valid: huruf/angka/tanda minus, dipisah titik (contoh: youtube.com)
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


def normalize_url(url):
    """Hapus fragment & query, samakan format, hanya http/https dengan host valid."""
    url, _ = urldefrag(url)
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    host = (p.hostname or "").lower()
    if not HOST_RE.match(host):      # buang host rusak seperti "http:"
        return None
    path = p.path or "/"
    if path != "/":
        path = path.rstrip("/")
    if path.lower().endswith(SKIP_EXT):
        return None
    return f"{p.scheme}://{p.netloc.lower()}{path}"


def host_of(url):
    """Nama website dari sebuah URL (tanpa awalan www)."""
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def node_of(url, mode):
    """Tentukan node graph: per website atau per halaman."""
    return url if mode == "page" else host_of(url)


class Crawler:
    def __init__(self, seeds, max_depth=2, max_pages=30, per_domain=10,
                 delay=0.5, mode="domain", respect_robots=True, timeout=8):
        self.seeds = [u for u in (normalize_url(s) for s in seeds) if u]
        self.max_depth = max_depth      # batas kedalaman WEBSITE (None = tanpa batas)
        self.max_pages = max_pages      # batas total halaman (None = tanpa batas)
        self.per_domain = per_domain    # batas halaman per website (None = tanpa batas)
        self.delay = delay
        self.mode = mode
        self.respect_robots = respect_robots
        self.timeout = timeout
        self._robots = {}

    def _allowed(self, url):
        if not self.respect_robots:
            return True
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            rp = RobotFileParser()
            try:
                r = requests.get(base + "/robots.txt", headers=HEADERS, timeout=self.timeout)
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                else:
                    rp.parse([])
            except requests.RequestException:
                rp.parse([])
            self._robots[base] = rp
        return self._robots[base].can_fetch(HEADERS["User-Agent"], url)

    def _fetch_links(self, url):
        """Return (status, daftar_link_ternormalisasi)."""
        try:
            r = requests.get(url, headers=HEADERS, timeout=self.timeout)
        except requests.RequestException as e:
            return f"error: {type(e).__name__}", []
        if "text/html" not in r.headers.get("Content-Type", ""):
            return f"skip ({r.status_code}, bukan HTML)", []
        if r.status_code != 200:
            return f"HTTP {r.status_code}", []
        soup = BeautifulSoup(r.text, "html.parser")
        links = []
        for a in soup.find_all("a", href=True):
            try:
                full = normalize_url(urljoin(url, a["href"]))
            except ValueError:       # href rusak, lewati saja
                continue
            if full:
                links.append(full)
        return "OK", links

    def crawl(self):
        """
        BFS pada tingkat WEBSITE (0-1 BFS).
        - Tautan ke halaman di website yang sama  -> kedalaman tetap (ke depan antrean)
        - Tautan ke website lain                  -> kedalaman + 1   (ke belakang antrean)
        - Website baru dengan kedalaman > max_depth tidak dimasukkan ke graph.
        Antrean berisi (url, kedalaman_website).
        """
        queue = deque((s, 0) for s in self.seeds)
        visited = set(self.seeds)
        host_depth = {}      # website -> kedalaman terpendek dari website awal
        host_pages = {}      # website -> jumlah halaman yang sudah dibuka
        nodes, edges, log = set(), set(), []
        evidence = {}        # (asal, tujuan) -> [(halaman_sumber, tautan_asli), ...]
        node_depth = {}      # node -> kedalaman website
        visited_nodes = set()  # node yang halamannya benar-benar dibuka

        for s in self.seeds:
            host_depth.setdefault(host_of(s), 0)
            n = node_of(s, self.mode)
            nodes.add(n)
            node_depth.setdefault(n, 0)

        while queue and (self.max_pages is None or len(log) < self.max_pages):
            url, depth = queue.popleft()
            host = host_of(url)
            src = node_of(url, self.mode)

            if self.per_domain is not None and host_pages.get(host, 0) >= self.per_domain:
                continue
            if not self._allowed(url):
                log.append({"url": url, "depth": depth, "status": "diblokir robots.txt", "links": 0})
                continue

            host_pages[host] = host_pages.get(host, 0) + 1
            status, links = self._fetch_links(url)
            visited_nodes.add(src)
            unique_links = set(links)
            log.append({"url": url, "depth": depth, "status": status, "links": len(unique_links)})

            for link in unique_links:
                dst_host = host_of(link)
                dst = node_of(link, self.mode)
                same_site = (dst_host == host)

                # Website baru: cek batas kedalaman website
                if dst_host not in host_depth:
                    new_depth = depth if same_site else depth + 1
                    if self.max_depth is not None and new_depth > self.max_depth:
                        continue   # di luar batas: tidak masuk graph
                    host_depth[dst_host] = new_depth

                nodes.add(dst)
                node_depth.setdefault(dst, host_depth[dst_host])

                if dst != src:
                    edges.add((src, dst))
                    ev = evidence.setdefault((src, dst), [])
                    if len(ev) < 3:
                        ev.append((url, link))

                if link not in visited:
                    visited.add(link)
                    if same_site:
                        queue.appendleft((link, host_depth[dst_host]))
                    else:
                        queue.append((link, host_depth[dst_host]))

            time.sleep(self.delay)

        return {
            "nodes": sorted(nodes), "edges": sorted(edges), "log": log,
            "evidence": evidence, "node_depth": node_depth, "visited_nodes": visited_nodes,
        }