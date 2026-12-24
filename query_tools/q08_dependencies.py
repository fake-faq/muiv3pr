"""Вариант 08. Локальный именованный граф в PyOxigraph или подключаемый SPARQL SELECT."""

import os
import csv
import json
import sys
import hashlib
from collections import defaultdict
import re
from pathlib import Path
from mathkg.registry import query_tool
from mathkg.common import MP
from mathkg.to_rdf import NS

GRAPH = "https://w3id.org/mocassinplus/graph/student-08"
PREFIX = f"PREFIX moc: <{NS['moc']}>\n"
USES = "moc:usesLemma moc:usesTheorem moc:usesDefinition moc:usesResult"
backend = None
loaded = None
store = None


def set_sparql_backend(fn):
    """Функция SELECT для GraphDB либо None для локального режима."""
    global backend
    backend = fn


def local_store(graph_path=None):
    import pyoxigraph as ox

    global loaded, store
    value = graph_path or os.getenv("KG_GRAPH_PATH")
    if not value:
        raise RuntimeError(
            "Укажи KG_GRAPH_PATH с путём к graph.nt или подключи SPARQL через set_sparql_backend."
        )
    path = Path(value).resolve()
    signature = (path, path.stat().st_size, path.stat().st_mtime_ns)
    if signature != loaded:
        db = ox.Store()
        with path.open("rb") as f:
            db.load(f, ox.RdfFormat.N_TRIPLES, to_graph=ox.NamedNode(GRAPH))
        loaded, store = signature, db
    return store


def select(query):
    if backend is not None:
        return backend(query)
    result = local_store().query(query)
    fields = [v.value for v in result.variables]
    return [{k: ("" if v is None else v.value) for k, v in zip(fields, sol)} for sol in result]


def doc_iri(doc_id):
    if not isinstance(doc_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", doc_id):
        raise ValueError("Ожидается идентификатор статьи, например K08_01.")
    return MP + "doc/" + doc_id


def query(body, projection, tail=""):
    return PREFIX + f"SELECT {projection}\nWHERE {{ GRAPH <{GRAPH}> {{\n{body}\n}} }}\n{tail}\n"


def dependency_query(doc_id):
    return query(
        f"""  VALUES ?rel {{ {USES} }}
  ?proof a moc:Proof ; moc:segmentOf <{doc_iri(doc_id)}> ; moc:proves ?x ; ?rel ?y .
  OPTIONAL {{ ?x moc:hasLabel ?xLabel }}
  OPTIONAL {{ ?y moc:hasLabel ?yLabel }}
  OPTIONAL {{ ?proof moc:hasPageNumber ?page }}""",
        "DISTINCT ?x ?xLabel ?rel ?y ?yLabel ?proof ?page",
        "ORDER BY ?proof ?rel ?y",
    )


@query_tool(name="statement_dependency_graph", author="Карпов О. Д.")
def statement_dependency_graph(doc_id: str) -> list[dict]:
    """Что доказывают в статье и на какие утверждения или определения опирается доказательство. Источник задаёт m07."""
    return select(dependency_query(doc_id))


def queries(preds):
    predlist = " ".join(sorted(preds))
    return {
        "properties": query(
            f"""  VALUES ?rel {{ {predlist} }}
  ?source ?rel ?target .""",
            "?rel (COUNT(*) AS ?n)",
            "GROUP BY ?rel ORDER BY DESC(?n) ?rel",
        ),
        "proofs": query(
            f"""  ?pr a moc:Proof ; moc:segmentOf ?doc .
  OPTIONAL {{ VALUES ?use {{ {USES} }} ?pr ?use ?y . BIND(?pr AS ?active) }}
  OPTIONAL {{ VALUES ?ref {{ {predlist} }} ?pr ?ref ?obj . BIND(?pr AS ?referencing) }}""",
            "?doc (COUNT(DISTINCT ?pr) AS ?total) (COUNT(DISTINCT ?active) AS ?used) (COUNT(DISTINCT ?referencing) AS ?refs)",
            "GROUP BY ?doc ORDER BY ?doc",
        ),
        "unused": query(
            """  ?lemma a moc:Lemma ; moc:segmentOf ?doc .
  OPTIONAL { ?lemma moc:hasLabel ?label }
  OPTIONAL { ?lemma moc:hasPageNumber ?page }
  FILTER NOT EXISTS { ?proof a moc:Proof ; moc:segmentOf ?doc ; moc:usesLemma ?lemma }""",
            "DISTINCT ?doc ?lemma ?label ?page",
            "ORDER BY ?doc ?lemma",
        ),
        "chains": query(
            f"""  VALUES ?r1 {{ {USES} }} VALUES ?r2 {{ {USES} }}
  ?p a moc:Proof ; moc:segmentOf ?doc ; moc:proves ?x ; ?r1 ?via .
  ?q a moc:Proof ; moc:segmentOf ?doc ; moc:proves ?via ; ?r2 ?z .
  FILTER(?x != ?via && ?via != ?z && ?x != ?z)
  OPTIONAL {{ ?x moc:hasLabel ?origin }} OPTIONAL {{ ?via moc:hasLabel ?middle }}
  OPTIONAL {{ ?z moc:hasLabel ?target }}""",
            "DISTINCT ?doc ?x ?origin ?via ?middle ?z ?target ?p ?q",
            "ORDER BY ?doc ?x ?via ?z",
        ),
        "relations": query(
            """  VALUES ?type { moc:generalizes moc:specializes moc:hasConsequence }
  ?a moc:segmentOf ?doc ; ?type ?b .
  OPTIONAL { ?a moc:hasLabel ?source } OPTIONAL { ?b moc:hasLabel ?target }""",
            "DISTINCT ?doc ?a ?source ?type ?b ?target",
            "ORDER BY ?doc ?a ?b",
        ),
        "citations": query(
            """  ?proof a moc:Proof ; moc:segmentOf ?doc ; moc:proves ?statement ; moc:citesBibliographicReference ?entry .
  OPTIONAL { ?statement moc:hasLabel ?label }
  OPTIONAL { ?entry moc:hasNumber ?num }
  OPTIONAL { ?entry moc:mentions ?work }""",
            "DISTINCT ?doc ?proof ?statement ?label ?entry ?num ?work",
            "ORDER BY ?doc ?proof ?num",
        ),
        "doubts": query(
            f"""  VALUES ?rel {{ {USES} }}
  ?proof a moc:Proof ; moc:segmentOf ?doc ; ?rel ?target .
  OPTIONAL {{ ?proof moc:proves ?x }}
  FILTER(!BOUND(?x) || ?x = ?target)""",
            "DISTINCT ?doc ?proof ?target ?x ?rel",
            "ORDER BY ?doc ?proof",
        ),
    }

# Неявные ссылки

@query_tool(name="resolve_implicit_refs", author="Карпов О. Д.")
def resolve_implicit_refs(doc_id: str) -> list:
    """Разобрать все неявные ссылки статьи, в том числе отложенные после первых пяти."""
    module = sys.modules.get("student_m08_references")
    if module is None:
        raise RuntimeError("Вызовите pipeline.setup с папками modules и query_tools.")
    return module.resolve_implicit_refs(doc_id)

# Поиск и раскрытие зависимостей

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work" / "karpov08_arxiv"
MODEL = "intfloat/multilingual-e5-base"
REV = "d128750597153bb5987e10b1c3493a34e5a4502a"
def read(p):
    return p.read_text(encoding="utf-8-sig")


def save(p, data):
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def get(p):
    return json.loads(read(p))


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def graph_data(source):
    s = get(source / "summary.json")
    db = local_store(source / "graph.nt")
    if len(db) != s["triples"]:
        raise ValueError("Граф и сводка расходятся.")

    def select(body, fields):
        stmt = query(body, fields)
        rs = db.query(stmt)
        names = [v.value for v in rs.variables]
        return [{k: (v.value if v is not None else "") for k, v in zip(names, item)} for item in rs]

    meta = {x["doc_id"]: x for x in csv.DictReader(read(source.parent / "index.csv").splitlines())}

    def key(uri):
        return "/".join(uri.split("/")[-2:])

    pred = " ".join(s["props"])
    refs = defaultdict(list)
    for x in select("VALUES ?r { " + pred + " } ?a ?r ?b .", "?a ?r ?b"):
        a, b = key(x["a"]), key(x["b"])
        if a.split("/")[0] != b.split("/")[0]:
            raise ValueError("Межстатейная ссылка " + a)
        refs[a].append((x["r"].split("#")[-1], b))
    for lst in refs.values():
        lst.sort()
    items = {}
    targets = {v for vs in refs.values() for _, v in vs}
    rows = select(
        """?x moc:segmentOf ?d ; a ?c .
    OPTIONAL { ?x moc:hasText ?t }
    OPTIONAL { ?x moc:hasPageNumber ?p }
    OPTIONAL { ?x moc:hasLabel ?l }
    OPTIONAL { ?x moc:hasNumber ?num }""",
        "?x ?c ?t ?p ?l ?num",
    )
    rows += select(
        """?d <https://scilib.ai/ontology/scilibreco#containsFormula> ?x .
    ?x a moc:Formula ; moc:hasNumber ?num .
    BIND(moc:Formula AS ?c)
    OPTIONAL { ?x moc:hasPlainText ?t }
    OPTIONAL { ?x moc:hasPageNumber ?p }""",
        "?x ?c ?t ?p ?num",
    )
    for x in sorted(rows, key=lambda a: a["c"]):
        k = key(x["x"])
        doc, fid = k.split("/")
        if doc not in meta:
            continue
        kind = x["c"].split("#")[-1]
        if kind == "Paragraph" and k not in refs:
            continue
        if not (fid.startswith(("st-", "prf-", "def-")) or kind == "Paragraph" or k in targets):
            continue
        label = x.get("l") or {
            "Paragraph": "Абзац",
            "ReferenceEntry": "Источник",
            "Formula": "Формула",
            "Equation": "Уравнение",
            "Proof": "Доказательство",
        }.get(kind, kind)
        if not x.get("l") and x["num"]:
            label += " " + x["num"]
        items[k] = dict(
            key=k,
            doc=doc,
            fid=fid,
            label=label,
            kind=kind,
            page=int(x["p"] or 0),
            text=" ".join(x["t"].split()),
            title=meta[doc]["title"],
            arxiv=meta[doc]["arxiv"],
        )
    if targets - items.keys():
        raise ValueError("Не найдена цель ссылки " + str(sorted(targets - items.keys())[:3]))
    proofs = defaultdict(list)
    owner = {}
    for x in select("?p a moc:Proof ; moc:proves ?t .", "?p ?t"):
        a, b = key(x["p"]), key(x["t"])
        if a in items and b in items:
            proofs[b].append(a)
            owner[a] = b
    for v in proofs.values():
        v.sort()
    flags = {}
    for e in get(source / "results/evidence.json"):
        k = e["doc_id"] + "/" + e["proof"]
        t = e["doc_id"] + "/" + e["target"]
        if (e["pred"].split(":")[-1], t) not in refs[k]:
            raise ValueError("Связь вне графа " + k)
        flags[k + "|" + t] = {f: e[f] for f in ("flag", "page", "quote", "left", "right")}
    if len(flags) != s["raw"]:
        raise ValueError("Количество оснований не совпадает с этапом 8.")
    return dict(items=items, refs=dict(refs), proofs=dict(proofs), owner=owner, flags=flags)


def corpus(g):
    return [
        k
        for k, x in sorted(g["items"].items())
        if x["text"] and (x["kind"] == "Paragraph" or x["fid"].startswith(("st-", "prf-", "def-")))
    ]


def model_path():
    if os.getenv("M08_E5_PATH"):
        return Path(os.environ["M08_E5_PATH"])
    try:
        import truststore
        truststore.inject_into_ssl()
    except ImportError:
        pass
    from huggingface_hub import hf_hub_download

    for f in [
        "config.json",
        "tokenizer_config.json",
        "special_tokens_map.json",
        "tokenizer.json",
        "sentencepiece.bpe.model",
        "model.safetensors",
    ]:
        print("E5", f, flush=True)
        args = dict(repo_id=MODEL, filename=f, revision=REV, token=False)
        try:
            p = hf_hub_download(**args, local_files_only=True)
        except FileNotFoundError:
            p = hf_hub_download(**args)
    return Path(p).parent


class Encoder:
    def __init__(self):
        print("Загружаю PyTorch и E5...", flush=True)
        path = model_path()
        if (
            digest(path / "model.safetensors")
            != "a18a44fad1d0b46ded15928144138cff1135d5cc8233bdd90be5f18822de09a7"
        ):
            raise RuntimeError("Проверьте файл весов E5. Контрольная сумма не совпала.")
        import torch
        from transformers import AutoModel, AutoTokenizer

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.name = torch.cuda.get_device_name(0) if self.device == "cuda" else "CPU"
        self.tok = AutoTokenizer.from_pretrained(str(path), local_files_only=True)
        self.model = (
            AutoModel.from_pretrained(str(path), use_safetensors=True, local_files_only=True)
            .eval()
            .to(self.device)
        )
        print("Устройство", self.name, flush=True)

    def passages(self, g):
        rows = []
        for k in corpus(g):
            x = g["items"][k]
            pref = "passage: " + x["title"][:140] + ". "
            tokens = self.tok(
                x["text"], add_special_tokens=False, return_offsets_mapping=True, verbose=False
            )["offset_mapping"]
            for start in range(0, len(tokens), 192):
                end = min(len(tokens), start + 224)
                a, b = tokens[start][0], tokens[end - 1][1]
                rows.append(dict(key=k, start=a, end=b, input=pref + x["text"][a:b]))
                if end == len(tokens):
                    break
        return rows

    def encode(self, texts, progress=False):
        import numpy as np, torch

        batch = 12 if self.device == "cuda" else 6
        vec = np.empty((len(texts), self.model.config.hidden_size), dtype="float32")
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        with torch.inference_mode():
            for i in range(0, len(order), batch):
                ids = order[i : i + batch]
                data = self.tok(
                    [texts[j] for j in ids],
                    padding=True,
                    truncation=True,
                    max_length=512,
                    return_tensors="pt",
                ).to(self.device)
                h = self.model(**data).last_hidden_state
                mask = data["attention_mask"].unsqueeze(-1)
                mean = (h * mask).sum(1) / mask.sum(1).clamp(min=1)
                vec[ids] = torch.nn.functional.normalize(mean, dim=1).cpu().numpy()
                if progress and (i % (batch * 8) == 0 or i + batch >= len(order)):
                    print("Векторы", min(i + batch, len(order)), "/", len(order), flush=True)
        if not np.allclose(np.linalg.norm(vec, axis=1), 1, atol=1e-4):
            raise ValueError("Ошибка нормализации")
        return vec


def faiss_lib():
    extra = WORK / "faiss_1_13_2"
    if extra.is_dir() and str(extra) not in sys.path:
        sys.path.insert(0, str(extra))
    import faiss

    return faiss


def build_index(folder, g, enc):
    import numpy as np

    rows = enc.passages(g)
    vectors = enc.encode([x.pop("input") for x in rows], True)
    faiss = faiss_lib()
    idx = faiss.IndexFlatIP(vectors.shape[1])
    idx.add(vectors)
    # Bytes avoid native path limitations on Windows.
    (folder / "vectors.faiss").write_bytes(faiss.serialize_index(idx).tobytes())
    save(folder / "windows.json", rows)
    save(folder / "catalog.json", g)
    np.testing.assert_allclose(idx.reconstruct_n(0, idx.ntotal), vectors, atol=1e-6)
    return rows, idx


def load_index(folder):
    import numpy as np

    f = faiss_lib()
    return f.deserialize_index(
        np.frombuffer((folder / "vectors.faiss").read_bytes(), dtype=np.uint8).copy()
    )


def ranked(rows, idx, vectors, g, limit=5, scope="all", doc=""):
    """Максимальное сходство по окнам одного фрагмента. Фильтры до отсечения top-k."""
    if scope not in ("all", "refs", "statements"):
        raise ValueError("scope: all, refs, statements")
    if not 1 <= limit <= 100:
        raise ValueError("limit от 1 до 100")
    if idx.ntotal != len(rows):
        raise ValueError("Длина индекса не совпала с таблицей окон.")
    scores, ids = idx.search(vectors, idx.ntotal)
    result = []
    for ss, ii in zip(scores, ids):
        seen = set()
        found = []
        for score, i in zip(ss, ii):
            row = rows[int(i)]
            k = row["key"]
            if k in seen:
                continue
            seen.add(k)
            x = g["items"][k]
            if doc and x["doc"] != doc:
                continue
            if scope == "refs" and (
                x["kind"] not in ("Paragraph", "Proof") or not g["refs"].get(k)
            ):
                continue
            if scope == "statements" and not x["fid"].startswith("st-"):
                continue
            found.append(
                dict(key=k, score=round(float(score), 6), start=row["start"], end=row["end"])
            )
            if len(found) == limit:
                break
        result.append(found)
    return result


def card(g, k):
    """Два шага uses со вставкой доказательств, с защитой от циклов."""
    items = g["items"]
    root = g["owner"].get(k, k)

    def brief(key):
        x = items[key]
        return dict(key=key, label=x["label"], page=x["page"], excerpt=x["text"][:290])

    def branch(a, depth, seen):
        node = brief(a)
        node["proofs"] = []
        if a in seen:
            node["cycle"] = True
            return node
        if depth >= 2:
            return node
        for pid in g["proofs"].get(a, []):
            p = brief(pid)
            p["uses"] = []
            for rel, b in g["refs"].get(pid, []):
                if not rel.startswith("uses"):
                    continue
                evidence = g["flags"].get(pid + "|" + b, {"flag": "unresolved"})
                child = branch(b, depth + 1, seen | {a}) if evidence["flag"] == "ok" else brief(b)
                child.update(rel=rel, evidence=evidence)
                p["uses"].append(child)
            node["proofs"].append(p)
        return node

    tree = branch(root, 0, set())
    if k not in g["owner"] and items[k]["kind"] == "Proof":
        tree["unassigned"] = True
    refs = [dict(rel=r, **brief(t)) for r, t in g["refs"].get(k, [])]
    return dict(hit=brief(k), root=tree, refs=refs)


_ENGINE = {}


def latest():
    return next(
        (d for d in sorted(WORK.glob("m08s910_*"), reverse=True) if (d / "done.json").is_file()),
        None,
    )


@query_tool(name="search_m08", author="Карпов О. Д.")
def search_m08(query: str, limit: int = 5, scope: str = "all", doc_id: str = "") -> list:
    """Смысловой поиск с карточкой доказательства. scope — all, refs или statements."""
    query = query.strip()
    if not query or len(query) > 1500:
        raise ValueError("Нужен запрос от 1 до 1500 символов.")
    folder = latest()
    if folder is None:
        raise FileNotFoundError("Сначала выполни run910.py")
    if _ENGINE.get("folder") != folder:
        _ENGINE.update(
            folder=folder,
            enc=Encoder(),
            g=get(folder / "catalog.json"),
            rows=get(folder / "windows.json"),
            idx=load_index(folder),
        )
    e = _ENGINE
    g = e["g"]
    v = e["enc"].encode(["query: " + query])
    hits = ranked(e["rows"], e["idx"], v, g, limit, scope, doc_id)[0]
    return [
        dict(
            **h,
            doc=g["items"][h["key"]]["doc"],
            title=g["items"][h["key"]]["title"],
            passage=g["items"][h["key"]]["text"][h["start"] : h["end"]],
            card=card(g, h["key"]),
        )
        for h in hits
    ]
