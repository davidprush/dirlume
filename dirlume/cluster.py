"""Content-based grouping algorithms.

* tfidf  — TF-IDF vectors (pure Python, sparse) + k-means++ (seeded, cosine) or average-link
           agglomerative clustering; scikit-learn is used automatically when installed.
* embed  — dense embeddings from the local server (OpenAI /v1/embeddings or Ollama /api/embed),
           then k-means.
* date   — event clustering: files sorted by date, a new group starts after a gap
           (photo-library style), labelled by date range.
Every algorithm returns {file_id: [folder, ...]} like a structure method, so proposals,
hybrids, naming and apply work unchanged.
"""

from __future__ import annotations

import json
import math
import random
import re
import urllib.request
from collections import Counter, defaultdict
from datetime import date as _date

from .names import slugify, split_ext
from .ops import Operation
from .rules import Facts
from .scan import FileNode

STOP = set(["a", "about", "above", "after", "again", "all", "also", "am", "an", "and", "any", "are", "as", "at", "be", "because", "been", "before", "being", "below", "between", "both", "but", "by", "can", "could", "did", "do", "does", "doing", "down", "during", "each", "few", "for", "from", "further", "had", "has", "have", "having", "he", "her", "here", "hers", "him", "his", "how", "i", "if", "in", "into", "is", "it", "its", "itself", "just", "me", "more", "most", "my", "no", "nor", "not", "now", "of", "off", "on", "once", "only", "or", "other", "our", "out", "over", "own", "same", "she", "should", "so", "some", "such", "than", "that", "the", "their", "them", "then", "there", "these", "they", "this", "those", "through", "to", "too", "under", "until", "up", "very", "was", "we", "were", "what", "when", "where", "which", "while", "who", "whom", "why", "will", "with", "would", "you", "your", "yours", "file", "files", "document", "page", "pages", "new", "copy", "final", "draft", "untitled", "image", "img", "dsc", "scan", "scanned", "http", "https", "www", "com", "pdf", "docx", "xlsx", "txt", "jpg", "png", "data", "info", "folder", "folders", "misc", "stuff", "desktop", "downloads", "documents", "old", "deep", "dump", "phone", "temp", "tmp"])

Vec = dict[int, float]


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[^\W\d_]{3,}", (text or "").lower()) if w not in STOP][:3000]


def doc_text(f: FileNode, fa: Facts | None = None) -> str:
    stem = split_ext(f.name)[0]
    bits = [stem.replace("_", " ").replace("-", " ")] * 3 + [f.rel.rpartition("/")[0].replace("/", " ")] * 2
    if fa:
        bits += [fa.topic, fa.project]
    bits.append(f.excerpt[:4000])
    return " ".join(bits)


def tfidf(docs: list[list[str]], max_terms: int = 5000) -> tuple[list[Vec], list[str]]:
    df: Counter[str] = Counter()
    for d in docs:
        df.update(set(d))
    n = len(docs)
    vocab_terms = [t for t, c in df.most_common() if c < max(2, 0.6 * n) or n < 4][:max_terms]
    vocab = {t: i for i, t in enumerate(vocab_terms)}
    idf = {t: math.log((1 + n) / (1 + df[t])) + 1 for t in vocab}
    vecs: list[Vec] = []
    for d in docs:
        tf = Counter(t for t in d if t in vocab)
        v = {vocab[t]: (1 + math.log(c)) * idf[t] for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({k: x / norm for k, x in v.items()})
    return vecs, vocab_terms


def _dot(a: Vec, b: Vec) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(k, 0.0) for k, x in a.items())


def _normalise(v: Vec) -> Vec:
    norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
    return {k: x / norm for k, x in v.items()}


def kmeans(vecs: list[Vec], k: int, iters: int = 20, seed: int = 7) -> list[int]:
    """Spherical k-means with k-means++ seeding on sparse unit vectors."""
    n = len(vecs)
    if n == 0:
        return []
    k = max(1, min(k, n))
    rnd = random.Random(seed)
    centers = [dict(vecs[rnd.randrange(n)])]
    dist = [1.0 - _dot(v, centers[0]) for v in vecs]
    while len(centers) < k:
        total = sum(d * d for d in dist)
        if total <= 0:
            break
        r, acc, pick = rnd.random() * total, 0.0, 0
        for i, d in enumerate(dist):
            acc += d * d
            if acc >= r:
                pick = i
                break
        centers.append(dict(vecs[pick]))
        dist = [min(dist[i], 1.0 - _dot(v, centers[-1])) for i, v in enumerate(vecs)]
    labels = [0] * n
    for _ in range(iters):
        changed = False
        for i, v in enumerate(vecs):
            best = max(range(len(centers)), key=lambda c: _dot(v, centers[c]))
            if best != labels[i]:
                labels[i], changed = best, True
        sums: list[dict[int, float]] = [defaultdict(float) for _ in centers]
        for i, v in enumerate(vecs):
            for t, x in v.items():
                sums[labels[i]][t] += x
        centers = [_normalise(dict(s)) if s else centers[c] for c, s in enumerate(sums)]
        if not changed:
            break
    return labels


def agglomerative(vecs: list[Vec], k: int) -> list[int]:
    """Ward agglomerative clustering on the TF-IDF vectors (squared Euclidean distance).
    Lance-Williams updates plus a cached nearest neighbour per row: O(n^2) memory, about O(n^2) time
    in practice. Ward keeps clusters balanced, unlike average linkage, which chains everything into one
    big cluster on sparse text. Callers use it up to ~1500 documents and fall back to k-means above that."""
    n = len(vecs)
    if n <= max(1, k):
        return list(range(n))
    sq = [_dot(v, v) for v in vecs]
    D = [[0.0] * n for _ in range(n)]
    for a in range(n):
        va, row = vecs[a], D[a]
        for b in range(a + 1, n):
            row[b] = D[b][a] = max(0.0, sq[a] + sq[b] - 2 * _dot(va, vecs[b]))
    size = [1] * n
    alive = set(range(n))
    members: dict[int, list[int]] = {i: [i] for i in range(n)}
    INF = float("inf")

    def row_best(i: int) -> tuple[int, float]:
        row, bj, bd = D[i], -1, INF
        for j in alive:
            if j != i and row[j] < bd:
                bj, bd = j, row[j]
        return bj, bd
    best = {i: row_best(i) for i in alive}
    while len(alive) > max(1, k):
        i = min(alive, key=lambda x: (best[x][1], x))
        j = best[i][0]
        ni, nj, dij = size[i], size[j], D[i][j]
        Di, Dj = D[i], D[j]
        for c in alive:
            if c != i and c != j:
                nc = size[c]
                v = ((ni + nc) * Di[c] + (nj + nc) * Dj[c] - nc * dij) / (ni + nj + nc)
                Di[c] = D[c][i] = v
        size[i] += nj
        members[i] += members.pop(j)
        alive.discard(j)
        best.pop(j, None)
        for c in alive:
            if c == i or best[c][0] in (i, j):
                best[c] = row_best(c)
            elif D[c][i] < best[c][1]:
                best[c] = (i, D[c][i])
    labels = [0] * n
    for lab, c in enumerate(sorted(members)):
        for m in members[c]:
            labels[m] = lab
    return labels


def choose_k(n: int, k: int = 0) -> int:
    if k:
        return max(1, min(k, n))
    return max(2, min(12, round(math.sqrt(max(n, 1) / 2)))) if n > 3 else 1


def label_clusters(labels: list[int], docs: list[list[str]], n_terms: int = 2) -> dict[int, str]:
    df: Counter[str] = Counter()
    for d in docs:
        df.update(set(d))
    by: dict[int, Counter[str]] = defaultdict(Counter)
    for lab, d in zip(labels, docs, strict=True):
        by[lab].update(set(d))
    out: dict[int, str] = {}
    used: set[str] = set()
    for lab, c in sorted(by.items(), key=lambda kv: -sum(kv[1].values())):
        size = sum(1 for x in labels if x == lab)
        scored = sorted(c, key=lambda t: -(c[t] / size) * math.log(1 + len(docs) / df[t]))
        terms = [t for t in scored if c[t] >= max(1, size * 0.2)][:n_terms] or scored[:n_terms]
        name = slugify(" ".join(terms)) or "misc"
        base, i = name, 2
        while name in used:
            name, i = f"{base}-{i}", i + 1
        used.add(name)
        out[lab] = name
    return out


def _sk_kmeans(texts: list[str], k: int) -> list[int] | None:
    try:
        from sklearn.cluster import KMeans  # type: ignore[import-not-found,unused-ignore]
        from sklearn.feature_extraction.text import TfidfVectorizer  # type: ignore[import-not-found,unused-ignore]
    except Exception:
        return None
    x = TfidfVectorizer(stop_words=list(STOP), token_pattern=r"(?u)\b[^\W\d_]{3,}\b", max_features=20000, sublinear_tf=True).fit_transform(texts)
    return [int(v) for v in KMeans(n_clusters=k, n_init=3, random_state=7).fit_predict(x)]


def tfidf_assign(files: list[FileNode], facts: dict[str, Facts], k: int = 0, method: str = "kmeans",
                 op: Operation | None = None, use_sklearn: bool = True) -> dict[str, list[str]]:
    texts = [doc_text(f, facts.get(f.id)) for f in files]
    docs = [tokens(t) for t in texts]
    k = choose_k(len(files), k)
    labels = None
    if use_sklearn and method == "kmeans" and len(files) > 50:
        labels = _sk_kmeans(texts, k)
    if labels is None:
        vecs, _ = tfidf(docs)
        if op is not None:
            op.check()
        labels = agglomerative(vecs, k) if method == "agglomerative" and len(files) <= 1500 else kmeans(vecs, k)
    names = label_clusters(labels, docs)
    return {f.id: [names[lab]] for f, lab in zip(files, labels, strict=True)}


# ---------------------------------------------------------------- embeddings
def embed(endpoint: str, model: str, texts: list[str], api_key: str = "", timeout: float = 120.0, batch: int = 64,
          op: Operation | None = None) -> list[list[float]]:
    """OpenAI-compatible /v1/embeddings, falling back to Ollama's /api/embed."""
    out: list[list[float]] = []
    base = endpoint.rstrip("/")
    for i in range(0, len(texts), batch):
        if op is not None:
            op.check()
        chunk = [t[:2000] or " " for t in texts[i:i + batch]]
        try:
            data = _post(base + "/embeddings", {"model": model, "input": chunk}, api_key, timeout)
            vecs = [row["embedding"] for row in sorted(data["data"], key=lambda r: r.get("index", 0))]
        except Exception:
            root = base.removesuffix("/v1")
            data = _post(root + "/api/embed", {"model": model, "input": chunk}, api_key, timeout)
            vecs = data["embeddings"]
        if len(vecs) != len(chunk):
            raise RuntimeError("embedding server returned the wrong number of vectors")
        out += vecs
        if op is not None:
            op.done += len(chunk)
    return out


def _post(url: str, body: dict, api_key: str, timeout: float) -> dict:
    from .memguard import before_request
    before_request(str(body.get("model") or ""), url)      # 1.3: swap protection on every model request
    from .localonly import check_endpoint

    check_endpoint(url, "embedding server")  # 1.2.0: embeddings carry file text, so local / LAN only
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def embed_assign(files: list[FileNode], facts: dict[str, Facts], endpoint: str, model: str, k: int = 0,
                 api_key: str = "", op: Operation | None = None) -> dict[str, list[str]]:
    texts = [doc_text(f, facts.get(f.id)) for f in files]
    dense = embed(endpoint, model, texts, api_key, op=op)
    vecs = [_normalise({i: x for i, x in enumerate(v) if x}) for v in dense]
    labels = kmeans(vecs, choose_k(len(files), k))
    names = label_clusters(labels, [tokens(t) for t in texts])
    return {f.id: [names[lab]] for f, lab in zip(files, labels, strict=True)}


# ---------------------------------------------------------------- date events
def _parse(d: str) -> _date | None:
    try:
        parts = [int(x) for x in d.split("-")]
        return _date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)
    except (ValueError, IndexError):
        return None


def date_assign(files: list[FileNode], facts: dict[str, Facts], gap_days: int = 3) -> dict[str, list[str]]:
    """Events: a new group whenever consecutive dates are more than gap_days apart.
    Folder: YYYY / YYYY-MM-DD[–DD] <top topic>."""
    dated = []
    out: dict[str, list[str]] = {}
    for f in files:
        d = _parse((facts.get(f.id).date if facts.get(f.id) else "") or f.mtime)
        if d is None:
            out[f.id] = ["undated"]
        else:
            dated.append((d, f))
    dated.sort(key=lambda x: (x[0], x[1].rel))
    groups: list[list[tuple[_date, FileNode]]] = []
    for d, f in dated:
        if groups and (d - groups[-1][-1][0]).days <= gap_days:
            groups[-1].append((d, f))
        else:
            groups.append([(d, f)])
    for g in groups:
        a, b = g[0][0], g[-1][0]
        span = a.isoformat() if a == b else (f"{a.isoformat()}–{b.day:02d}" if (a.year, a.month) == (b.year, b.month) else f"{a.isoformat()}–{b.isoformat()}")
        topics = Counter((facts[f.id].topic if f.id in facts else "") for _, f in g)
        top = slugify(topics.most_common(1)[0][0]) if topics else ""
        folder = f"{span} {top}".strip() if top and top != "general" else span
        for _, f in g:
            out[f.id] = [str(a.year), folder]
    return out
