"""Локальная сборка графа и проверка запросов по результатам этапа 06."""

import os, sys, shutil, tempfile, time, json
from pathlib import Path
from collections import Counter
import check_local as c
import check_windows
from mathkg import to_rdf


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def previous():
    for path in sorted(c.WORK.glob("m08s56_*/stage06"), reverse=True):
        if (path / "summary.json").is_file() and (path / "audit.json").is_file():
            if read(path / "summary.json")["profile"] == c.ANN.name:
                return path
    raise FileNotFoundError("Не найден завершённый этап 06 на этих текстах.")


def build(folder, docs, prior, out):
    os.environ.update(MATHKG_M08_STAGE="0", MATHKG_M08="rules")
    c.pipeline.setup(
        student_modules=str(c.ROOT / "modules"), query_tools=str(c.ROOT / "query_tools")
    )
    if os.getenv("M08_NER_PATH") and "student_m01_metadata" in sys.modules:
        sys.modules["student_m01_metadata"].NER_MODEL = os.environ["M08_NER_PATH"]
    tools = c.registry.extraction_order()
    if len(tools) != 10:
        raise RuntimeError("Проверь состав библиотеки. Ожидается 10 модулей.")
    reuse = set(c.registry.extraction_order([c.NAME]))
    facts = out / "facts"
    for tool in reuse:
        (facts / tool).mkdir(parents=True, exist_ok=True)
        for k in docs:
            src = prior / tool / (k + ".json")
            f = read(src)
            if f["doc_id"] != k or f["module"] != tool:
                raise RuntimeError(str(src))
            shutil.copyfile(src, facts / tool / src.name)
    print(
        "Сохранённые модули", len(reuse), "| запуск остальных", len(tools) - len(reuse), flush=True
    )
    stats = c.pipeline.run_corpus(str(folder), str(facts), log_every=5)
    if any(v.get("errors") for v in stats.values()):
        raise RuntimeError(str(stats))
    checks = c.check.build_report(
        str(folder), str(facts), list((c.ROOT / "ontology").glob("*.ttl"))
    )
    c.put(out / "checks.json", checks)
    for check in checks:
        if not all((facts / check["tool"] / (k + ".json")).is_file() for k in docs) or any(
            not x.startswith("среднее время") for x in check["first_errors"]
        ):
            raise RuntimeError(str(check))
    nt = out / "graph.nt"
    count = to_rdf.corpus_to_ntriples(str(folder), str(facts), str(nt), "student-08")
    os.environ["KG_GRAPH_PATH"] = str(nt)
    q = sys.modules["qt_q08_dependencies"]
    size = len(q.local_store())
    print("Строк N-Triples", count, "| уникальных троек", size)
    return q, dict(
        lines=count,
        triples=size,
        checks=checks,
        reused=sorted(reuse),
        graph=q.GRAPH,
        source=prior.parent.name,
    )


def short(v):
    return v.rsplit("/", 1)[-1]


def local(v):
    return "moc:" + v.rsplit("#", 1)[-1]


def analyze(q, summary, docs, prior, out):
    facts = out / "facts"
    queries = out / "queries"
    queries.mkdir()
    results = out / "results"
    results.mkdir()
    bydoc = {k: c.pipeline.load_facts(str(facts), c.NAME, k) for k in docs}
    props = Counter(r.pred for f in bydoc.values() for r in f.relations)
    allowed = set(c.registry.REGISTRY[c.NAME].produces) | {
        "moc:generalizes",
        "moc:specializes",
        "moc:hasConsequence",
    }
    if set(props) - allowed:
        raise ValueError("Неизвестное свойство m08")
    answers = {}
    for name, query in q.queries(props).items():
        (queries / (name + ".rq")).write_text(query, encoding="utf-8")
        answers[name] = q.select(query)
        c.put(results / (name + ".json"), answers[name])
    actual = {local(r["rel"]): int(r["n"]) for r in answers["properties"]}
    if actual != props:
        raise RuntimeError(f"Расхождение RDF и m08: {actual} / {props}")
    audit = {v["doc_id"]: v for v in read(prior / "audit.json")}
    rows = {short(r["doc"]): r for r in answers["proofs"]}
    tool = c.registry.REGISTRY["statement_dependency_graph"].func
    raw = {}
    evidence = []
    for k, d in docs.items():
        a = audit[k]
        totals = (
            [int(rows[k][field]) for field in ("total", "refs", "used")] if k in rows else [0] * 3
        )
        if totals != [a["proofs"], a["with_refs"], a["with_uses"]]:
            raise ValueError((k, totals))
        raw[k] = tool(k)
        (queries / ("dependencies_" + k + ".rq")).write_text(
            q.dependency_query(k), encoding="utf-8"
        )
        c.put(results / ("dependencies_" + k + ".json"), raw[k])
        targets = {
            (e["proof"], e["m07"], e["pred"], e["target"]) for e in a["dependencies"] if e["m07"]
        }
        found = {(short(e["proof"]), short(e["x"]), local(e["rel"]), short(e["y"])) for e in raw[k]}
        if found != targets:
            raise ValueError(f"{k} не совпадают ответы SPARQL и факты")
        refs = {(r.subj, r.pred, r.obj): r for r in bydoc[k].relations}
        for e in a["dependencies"]:
            r = refs[e["proof"], e["pred"], e["target"]]
            if (
                not (0 <= r.start < r.end <= len(d.text))
                or " ".join(d.text[r.start : r.end].split()) != e["quote"]
            ):
                raise ValueError(f"{k} не совпала цитата")
            if d.page_of(r.start) != e["page"]:
                raise ValueError("Не совпадает страница")
            flag = (
                "unresolved"
                if not e["source"]
                else ("mismatch" if e["source"] != e["m07"] else "ok")
            )
            evidence.append(
                dict(
                    e,
                    start=r.start,
                    end=r.end,
                    left=d.text[max(0, r.start - 112) : r.start],
                    anchor=d.text[r.start : r.end],
                    right=d.text[r.end : r.end + 125],
                    flag=flag,
                )
            )
    c.put(results / "evidence.json", evidence)
    total = sum(int(r["total"]) for r in rows.values())
    used = sum(int(r["used"]) for r in rows.values())
    n = sum(int(r["refs"]) for r in rows.values())
    summary.update(
        props=actual,
        relations=sum(props.values()),
        total=total,
        used=used,
        refs=n,
        uses=len(evidence),
        percent=round(100 * used / total, 2),
        n_docs=len(docs),
        raw=sum(map(len, raw.values())),
        per_query={k: len(v) for k, v in answers.items()},
        flags=dict(Counter(e["flag"] for e in evidence)),
    )
    print("Доказательств", total, "| с зависимостями", used, "| доля", summary["percent"], "%")
    print("SPARQL | рёбер", summary["raw"], "| лемм без usesLemma", len(answers["unused"]))
    c.put(out / "summary.json", summary)
    return answers, raw, evidence


def main():
    import unittest, test78
    if os.getenv("MATHKG_M01","model")=="model" and not os.getenv("M08_NER_PATH"):
        try:
            import truststore
            truststore.inject_into_ssl()
        except ImportError:
            pass

    if (
        not unittest.TextTestRunner()
        .run(unittest.defaultTestLoader.loadTestsFromModule(test78))
        .wasSuccessful()
    ):
        raise SystemExit("Ошибка тестов SPARQL")
    check_windows.select_profile()
    folder = c.corpus()
    docs = c.read_docs(folder)
    prior = previous()
    out = Path(tempfile.mkdtemp(dir=c.WORK, prefix="m08s78_" + time.strftime("%Y%m%d_%H%M%S_")))
    print("Источник", prior, "\nРезультаты", out, flush=True)
    q, s = build(folder, docs, prior, out)
    a, raw, ev = analyze(q, s, docs, prior, out)
    from render78 import build_view, reports

    build_view(out, s, a, raw, ev, docs)
    reports(out, s, a, raw, ev)
    print("Сверены все ссылки", len(ev), "| требуют проверки", sum(x["flag"] != "ok" for x in ev))
    print("Граф", out / "Karpov08_graph.html")
    print("ГОТОВО", flush=True)
    if os.name == "nt" and "--no-open" not in sys.argv:
        try:
            os.startfile(str(out / "Karpov08_graph.html"))
        except OSError:
            print("Открой HTML по пути выше.")
    return out, q, s, a, raw, ev, docs


if __name__ == "__main__":
    main()
