def personalized_pagerank(adj, reset, damping=0.5, max_iter=50, tol=1e-6):
    """adj: {node: {neighbor: weight}} undirected weighted. reset: {node: prob} sums to 1.
    Returns {node: score}. Dangling mass is redistributed to reset."""
    nodes = list(adj)
    if not nodes or not reset:
        return {}
    total = sum(reset.values())
    if total <= 0:
        return {}
    reset = {n: w / total for n, w in reset.items() if w > 0}
    r = dict(reset)
    out_w = {n: sum(adj[n].values()) for n in nodes}
    for _ in range(max_iter):
        nxt = {n: (1.0 - damping) * reset.get(n, 0.0) for n in nodes}
        dangling = 0.0
        for n in nodes:
            rn = r.get(n, 0.0)
            if rn <= 0.0:
                continue
            if out_w[n] <= 0:
                dangling += rn
                continue
            share = damping * rn / out_w[n]
            for m, w in adj[n].items():
                nxt[m] = nxt.get(m, 0.0) + share * w
        if dangling:
            for n, p in reset.items():
                nxt[n] = nxt.get(n, 0.0) + damping * dangling * p
        diff = sum(abs(nxt.get(n, 0.0) - r.get(n, 0.0)) for n in nodes)
        r = nxt
        if diff < tol:
            break
    return r
