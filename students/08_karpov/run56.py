"""Локальный прогон 05–06. При первом запуске скачиваются только файлы Qwen."""

import os

os.environ["HF_HUB_DISABLE_XET"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["HF_HUB_DOWNLOAD_TIMEOUT"] = "120"
os.environ["HF_HUB_ETAG_TIMEOUT"] = "35"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
import time, sys, tempfile, json, hashlib, unittest
from pathlib import Path
from collections import Counter
import check_local as c
import check_windows
from mathkg.model import Context
from report56 import render

REV = "989aa7980e4cf806f80c7fef2b1adb7bc71aa306"
SHA = "dd924a11b4c220f385b51ffa522daea7c9f3d850e31b162bb5661df483c6d3ee"


def prepare(module):
    path = os.getenv("M08_QWEN_PATH")
    if not path:
        try:
            import truststore
            truststore.inject_into_ssl()
        except ImportError:
            pass
        from huggingface_hub import hf_hub_download

        for item in (
            "config.json",
            "generation_config.json",
            "tokenizer_config.json",
            "tokenizer.json",
            "merges.txt",
            "vocab.json",
            "model.safetensors",
        ):
            print("Qwen", item, flush=True)
            file = hf_hub_download(module.MODEL, item, revision=REV, token=False)
        path = str(Path(file).parent)
    print("Проверяю файл модели...", flush=True)
    with (Path(path) / "model.safetensors").open("rb") as h:
        if hashlib.file_digest(h, "sha256").hexdigest() != SHA:
            raise RuntimeError("Не совпала контрольная сумма модели.")
    os.environ["M08_QWEN_PATH"] = path
    os.environ["HF_HUB_OFFLINE"] = "1"


def select(n, folder):
    os.environ.update(
        MATHKG_M08="llm" if n == 6 else "rules", MATHKG_M08_STAGE=str(n), M08_BASE_DIR=str(folder)
    )
    c.pipeline.setup(
        student_modules=str(c.ROOT / "modules"), query_tools=str(c.ROOT / "query_tools")
    )
    return sys.modules["student_m08_references"]


def run(n, folder, docs, where, labels, module):
    log = {}
    module.link_observer = lambda k, rows: log.update({k: rows})
    stats = c.pipeline.run_corpus(str(folder), str(where), names=[c.NAME], log_every=1)
    if (
        stats[c.NAME].get("docs") != 10
        or len(log) != 10
        or any(q.get("errors") for q in stats.values())
    ):
        raise RuntimeError(f"Неполный прогон {stats}")
    checked = c.check.check_module(
        c.NAME, str(folder), str(where), list((c.ROOT / "ontology").glob("*.ttl"))
    )
    c.put(where / "checks.json", checked)
    if any(not e.startswith("среднее время") for e in checked["errors"]):
        raise RuntimeError(str(checked["errors"][:3]))
    truth, sources, scope, rows, changed = labels
    answers = set()
    audits = []
    elapsed = {}
    for k, d in docs.items():

        def load(name):
            return c.pipeline.load_facts(str(where), name, k)

        ctx = Context(d, {r: load(r) for r in c.registry.REGISTRY[c.NAME].requires})
        f = load(c.NAME)
        spans = c.evaluate._spans(d, [x for ff in ctx.upstream.values() for x in ff.fragments])
        for r in scope:
            if r["doc_id"] == k and spans.get(r["subj"]) != (r["start"], r["end"]):
                raise ValueError(f"{k} не совпали позиции источников")
        for r in rows:
            if r["doc_id"] != k:
                continue
            for side in ("subj", "obj"):
                label = r.get(side + "_quote")
                if (
                    r[side] not in spans
                    or label
                    and c.evaluate.locate(d, label) != spans[r[side]][0]
                ):
                    raise ValueError(f"{k} не совпали цитаты")
        elapsed[k] = f.sec
        audit = module.audit(d, ctx, f)
        if audit["local_errors"]:
            raise RuntimeError(str(audit["local_errors"][:3]))
        audits.append(audit)
        answers.update((k, r.subj, r.pred, r.obj) for r in f.relations)
    if changed:
        raise ValueError("Разметка требует сверки.")
    visible = {r for r in answers if r[:2] in sources}
    filters = {
        "all": lambda p: True,
        "uses": lambda p: p.startswith("moc:uses"),
        "bib": lambda p: p == "moc:citesBibliographicReference",
        "pdf": lambda p: p in ("moc:citesBibliographicReference", "moc:refersToFormula"),
    }

    def subset(seq):
        return {r for r in seq if fn(r[2]) and (kind != "pdf" or docs[r[0]].links)}

    scores = {}
    for kind, fn in filters.items():
        scores[kind] = c.metrics(subset(truth), subset(visible))
    full = c.evaluate.evaluate(c.NAME, str(c.ANN / "m08_arxiv.jsonl"), str(folder), str(where))
    c.put(where / "evaluate_full.json", full)
    decisions = [r for group in log.values() for r in group]
    c.put(where / "audit.json", audits)
    c.put(where / "implicit.json", decisions)
    c.put(where / "diff.json", dict(extra=sorted(visible - truth), missed=sorted(truth - visible)))
    dep = [r for a in audits for r in a["dependencies"]]
    missing = [r for a in audits for r in a["missing"]]

    def csvfile(name, rows, cols):
        def safe(x):
            if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")):
                return "'" + x
            return x

        c.csvout(where / (name + ".csv"), cols, [[safe(r.get(a)) for a in cols] for r in rows])

    csvfile(
        "dependencies",
        dep,
        "doc_id proof source label pred target used m07 m07_self self_link method page quote".split(),
    )
    csvfile("missing", missing, "doc_id proof page kinds".split())
    csvfile(
        "implicit",
        decisions,
        "doc_id page start ref subj answer label target pred status first_token_p sentence".split(),
    )
    totals = {
        key: sum(a[key] for a in audits) for key in ["proofs", "with_refs", "with_uses", "bridges"]
    }
    issues = [r for a in audits for r in a["issues"]]
    semantic = [[a["doc_id"]] + r for a in audits for r in a["semantic"]]
    self_raw = [r for r in dep if r["m07_self"]]
    summary = dict(
        stage=n,
        profile=c.ANN.name,
        check=checked,
        score=scores,
        total=len(answers),
        **totals,
        dependencies=len(dep),
        missing=len(missing),
        issues=issues,
        only_other=sum(
            not any(
                x in ("moc:refersToStatement", "moc:refersToTheorem", "moc:refersToDefinition")
                for x in r["kinds"]
            )
            for r in missing
        ),
        self_raw=self_raw,
        self_remaining=sum(r["self_link"] for r in dep),
        local_errors=sum(len(a["local_errors"]) for a in audits),
        semantic=semantic,
        seconds=elapsed,
        decisions=decisions,
        counts=dict(Counter(r["status"] for r in decisions)),
        per_doc={k: len(v) for k, v in log.items()},
        scope=len(sources),
        n_gold=len(truth),
    )
    print(
        "Этап",
        n,
        "| связей",
        len(answers),
        "| ошибок локальности",
        summary["local_errors"],
        "| зависимостей",
        len(dep),
    )
    print(
        "F1",
        scores["all"]["f1"],
        "| check_module",
        "OK" if checked["passed"] else checked["errors"],
        "| мс на статью",
        checked["ms_per_doc"],
    )
    return summary


def save(path, s, prev=None):
    report = render(s, prev)
    c.put(path / "summary.json", s)
    (path / "REPORT.md").write_text(report, encoding="utf-8")
    target = c.HERE / f"stage{s['stage']:02}"
    target.mkdir(exist_ok=True)
    for name in ("REPORT.md", "summary.json"):
        if not (target / name).exists():
            with (target / name).open("xb") as h:
                h.write((path / name).read_bytes())
    print("Отчёт", path / "REPORT.md", flush=True)


def main():
    os.environ.update(MATHKG_M08="rules", MATHKG_M08_STAGE="0")
    import test_rules, test_stage04, test_stage56

    tests = unittest.TestSuite(
        unittest.defaultTestLoader.loadTestsFromModule(x)
        for x in (test_rules, test_stage04, test_stage56)
    )
    if not unittest.TextTestRunner().run(tests).wasSuccessful():
        raise SystemExit("Ошибка тестов")
    check_windows.select_profile()
    folder = c.corpus()
    docs = c.read_docs(folder)
    labels = c.read_labels(docs)
    out = Path(tempfile.mkdtemp(dir=c.WORK, prefix="m08s56_" + time.strftime("%Y%m%d_%H%M%S_")))
    print("Рабочая папка", out, flush=True)
    versions = {}
    for name, student in [("base", False), ("rules", True)]:
        r = c.inspect_version(folder, docs, out / name, student, labels)
        versions[name] = r["score"]["all"]["f1"]
    prev = next(
        (x for x in sorted(c.WORK.glob("stage04_*/summary.json"), reverse=True) if x.is_file()),
        None,
    )
    if prev:
        prev = json.loads(prev.read_text(encoding="utf-8"))
        if prev["profile"] == c.ANN.name:
            versions["model"] = prev["scores"]["all"]["model"]["f1"]
    print("Этап 05. Сверяю доказательства и цели ссылок")
    m = select(5, folder)
    a = run(5, folder, docs, out / "stage05", labels, m)
    a["versions"] = versions
    save(out / "stage05", a)
    print(
        "Доказательств со ссылками",
        a["with_refs"],
        "| без uses",
        a["missing"],
        "| расхождений с заголовками или неоднозначных целей",
        len(a["issues"]),
    )
    if "--stage05" in sys.argv:
        return
    print("Этап 06. Qwen2.5-1.5B-Instruct. При первом запуске потребуется около 3,1 ГБ трафика.")
    prepare(m)
    m = select(6, folder)
    t = time.perf_counter()
    import torch, transformers

    if not torch.cuda.is_available():
        torch.set_num_threads(min(4, torch.get_num_threads()))
    tok, model = m.get_qwen()
    device = torch.cuda.get_device_name(model.device) if model.device.type == "cuda" else "CPU"
    loaded = round(time.perf_counter() - t, 2)
    print("Модель загружена", device, "за", loaded, "с", flush=True)
    s = run(6, folder, docs, out / "stage06", labels, m)
    s.update(
        versions=versions,
        device=device,
        load_s=loaded,
        dtype=str(model.dtype),
        model=m.MODEL,
        revision=REV,
        torch=str(torch.__version__),
        transformers=transformers.__version__,
    )
    s["deferred_results"] = []
    for k, n in s["per_doc"].items():
        if n > 5:
            print("Отдельный вызов resolve_implicit_refs", k, flush=True)
            extra = c.registry.REGISTRY["resolve_implicit_refs"].func(k)
            if len(extra) != n or any(r["status"] == "deferred" for r in extra):
                raise RuntimeError("Не совпали результаты для отложенных ссылок")
            c.put(out / "stage06" / (k + "_full.json"), extra)
            s["deferred_results"].extend(extra[5:])
    save(out / "stage06", s, a)
    print(
        "Qwen | кандидатов",
        len(s["decisions"]),
        "| добавлено",
        s["counts"].get("added", 0),
        "| отдельно проверено",
        len(s["deferred_results"]),
    )
    print(
        "Основные метрики | база",
        versions["base"],
        "| правила",
        versions["rules"],
        "| этап 05",
        a["score"]["all"]["f1"],
        "| этап 06",
        s["score"]["all"]["f1"],
    )
    print(
        "ГОТОВО"
        if s["check"]["passed"] and a["check"]["passed"]
        else "ЗАВЕРШЕНО. Проверь время в отчёте."
    )


if __name__ == "__main__":
    main()
