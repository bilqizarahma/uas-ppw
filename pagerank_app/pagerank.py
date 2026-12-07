def pagerank(nodes, edges, d=0.85, max_iter=100, tol=1e-6):
    """
    PageRank dengan power iteration.
    PR(u) = (1-d)/N + d * ( sum_{v->u} PR(v)/outdeg(v) + dangling/N )
    Node tanpa link keluar (dangling) membagi skornya merata ke semua node.
    Return: (dict skor, jumlah iterasi)
    """
    n = len(nodes)
    if n == 0:
        return {}, 0

    out_links = {u: set() for u in nodes}
    in_links = {u: set() for u in nodes}
    for s, t in edges:
        out_links[s].add(t)
        in_links[t].add(s)

    pr = {u: 1.0 / n for u in nodes}
    iterasi = 0

    for iterasi in range(1, max_iter + 1):
        dangling = sum(pr[u] for u in nodes if not out_links[u])
        new = {}
        for u in nodes:
            incoming = sum(pr[v] / len(out_links[v]) for v in in_links[u])
            new[u] = (1 - d) / n + d * (incoming + dangling / n)
        diff = sum(abs(new[u] - pr[u]) for u in nodes)
        pr = new
        if diff < tol:
            break

    return pr, iterasi