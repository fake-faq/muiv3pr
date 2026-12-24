"""Полный независимый прогон PDF через десять модулей по слоям."""

from core08 import *


def sample(path):
    import pymupdf as pdf

    with pdf.open() as f:
        p = f.new_page()
        for y, t, size in [
            (60, "Parity and squares of integers", 17),
            (98, "A local teaching example for checking the extraction of proof dependencies.", 11),
            (
                125,
                "We study the parity of squares, then use an intermediate result to prove a theorem.",
                11,
            ),
            (170, "Lemma 1. The square of every even integer is even.", 12),
            (
                210,
                "Proof. If n = 2k for some integer k, its square equals 4 times the square of k. Q.E.D.",
                11,
            ),
            (260, "Theorem 2. The sum of the squares of two even integers is even.", 12),
            (
                300,
                "Proof. By Lemma 1 both squares are even. Their sum is therefore even. Q.E.D.",
                11,
            ),
            (360, "The result applies to zero and to negative integers as well.", 11),
        ]:
            p.insert_text((42, y), t, fontsize=size)
        f.save(str(path))


def process(agent, path, out):
    dst = out / "article"
    dst.mkdir(parents=True)
    label = "NEW_01"
    if path is None:
        path = dst / "example.pdf"
        sample(path)
        kind = "Учебный PDF, созданный для технической проверки"
    else:
        path = Path(path).resolve(strict=True)
        if path.suffix.casefold() != ".pdf":
            raise ValueError("Ожидается PDF.")
        kind = "Дополнительная статья"
    doc = base.load_doc(str(path), label)
    reason = base.check_text_layer(doc)
    if reason:
        raise ValueError("Не удалось прочитать текст PDF. Причина — " + reason)
    base.save_doc(doc, str(dst / "base"))
    # Топологический порядок с дополнительной группировкой по номеру слоя.
    order = sorted(
        registry.extraction_order(),
        key=lambda n: (registry.REGISTRY[n].layer, registry.REGISTRY[n].module),
    )
    if len(order) != 10:
        raise RuntimeError("Требуются десять модулей проекта.")
    data = {}
    log = []
    from mathkg.model import Context

    for name in order:
        spec = registry.REGISTRY[name]
        facts = spec.func(doc, Context(doc=doc, upstream={k: data[k] for k in spec.requires}))
        facts.module = name
        facts.doc_id = label
        data[name] = facts
        folder = dst / "facts" / name
        folder.mkdir(parents=True)
        (folder / (label + ".json")).write_text(facts.to_json(), encoding="utf8")
        log.append(
            dict(
                name=name,
                module=spec.module,
                layer=spec.layer,
                fragments=len(facts.fragments),
                relations=len(facts.relations),
            )
        )
    nt = dst / "graph.nt"
    to_rdf.corpus_to_ntriples(
        str(dst / "base"), str(dst / "facts"), str(nt), "student-08", doc_ids=[label]
    )
    old = os.environ["KG_GRAPH_PATH"]
    try:
        os.environ["KG_GRAPH_PATH"] = str(nt)
        rows = agent.call("statement_dependency_graph", doc_id=label)
    finally:
        os.environ["KG_GRAPH_PATH"] = old
    edges = []
    for x in rows:
        rel = "moc:" + x["rel"].split("#")[-1]
        r = next(
            r
            for r in data["extract_references"].relations
            if (r.subj, r.pred, r.obj) == (short(x["proof"]), rel, short(x["y"]))
        )
        edges.append(
            dict(
                source=x["xLabel"] or short(x["x"]),
                used=x["yLabel"] or short(x["y"]),
                proof=short(x["proof"]),
                rel=rel,
                method=r.method,
                page=doc.page_of(r.start),
                quote=doc.text[r.start : r.end],
                start=r.start,
                end=r.end,
            )
        )
    result = dict(
        kind=kind,
        name=path.name,
        doc_id=label,
        layers=log,
        edges=edges,
        n_refs=len(data["extract_references"].relations),
    )
    save(dst / "result.json", result)
    return result
