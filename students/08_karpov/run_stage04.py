"""Локальная проверка m08. Никаких запросов к сети или записи в gold."""

import os

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
import sys, time, tempfile
from collections import Counter
import check_local as c
import check_windows
from mathkg.model import Context
from report04 import report

TUNE = tuple(c.IDS[::2])
TEST = tuple(c.IDS[1::2])
THRS = (0.50, 0.65, 0.75, 0.80, 0.90, 0.95)


def score(answers, truth, scope, ids):
    real = {a for a in truth if a[0] in ids}
    pred = {a for a in answers if a[0] in ids and a[:2] in scope}
    return c.metrics(real, pred)


def edges(facts):
    return {(k, x.subj, x.pred, x.obj) for k, f in facts.items() for x in f.relations}


def collect(path, docs):
    data = {}
    for k, d in docs.items():

        def load(name):
            return c.pipeline.load_facts(str(path), name, k)

        ctx = Context(d, {n: load(n) for n in c.registry.REGISTRY[c.NAME].requires})
        data[k] = (ctx, load(c.NAME))
    return data


def tune(module, docs, data, truth, scope):
    rows = {v: {} for v in module.PROMPTS}
    for k in TUNE:
        ctx, f = data[k]
        sample = module.candidates(docs[k], ctx, f)
        print("Подбор порога", k, "| ссылок", len(sample), flush=True)
        for v in rows:
            rows[v][k] = module.classify(sample, v)
    trials = []
    for v in rows:
        for t in THRS:
            answers = edges({k: module.apply_predictions(data[k][1], rows[v][k], t) for k in TUNE})
            trials.append(dict(variant=v, threshold=t, **score(answers, truth, scope, TUNE)))
    best = max(trials, key=lambda x: (x["f1"], x["threshold"], x["variant"] == "A"))
    return best, trials


def main():
    check_windows.select_profile()
    folder = c.corpus()
    docs = c.read_docs(folder)
    labels = c.read_labels(docs)
    truth, scope = labels[:2]
    directory = c.WORK
    result = c.Path(
        tempfile.mkdtemp(dir=directory, prefix="stage04_" + time.strftime("%Y%m%d_%H%M%S_"))
    )
    print("Результаты", result, flush=True)
    os.environ["MATHKG_M08"] = "rules"
    info = c.inspect_version(folder, docs, result / "rules", True, labels)
    if "score" not in info:
        raise RuntimeError("Разметка или позиции изменились. Оценка остановлена.")
    print("Правила проверены. F1", info["score"]["all"]["f1"])
    data = collect(result / "rules", docs)
    rules = edges({k: f for k, (_, f) in data.items()})
    m = sys.modules["student_m08_references"]
    print("Загрузка mDeBERTa из кэша компьютера...", flush=True)
    start = time.perf_counter()
    import torch, transformers

    if not torch.cuda.is_available():
        torch.set_num_threads(min(4, torch.get_num_threads()))
    pipe = m.get_model()
    device = torch.cuda.get_device_name(pipe.device) if pipe.device.type == "cuda" else "CPU"
    print("Устройство", device, flush=True)
    loaded = round(time.perf_counter() - start, 2)
    best, trials = tune(m, docs, data, truth, scope)
    c.put(result / "thresholds.json", trials)
    v = best["variant"]
    t = best["threshold"]
    print("Выбраны гипотезы", v, "и порог", t, flush=True)
    os.environ.update(MATHKG_M08="model", MATHKG_M08_THR=str(t), MATHKG_M08_PROMPT=v)
    c.pipeline.setup(student_modules=str(c.ROOT / "modules"))
    m = sys.modules["student_m08_references"]
    if m.get_model() is not pipe:
        raise RuntimeError("Нарушена повторная загрузка из кэша.")
    # Записываем оценки того же вызова, который строит граф. В таймер не входит запись файлов.
    rows = []

    def record(doc, predictions):
        for row in predictions:
            (s, p, o), ok = m.decide(row, t)
            r = dict(
                row,
                accepted=ok,
                new_subj=s,
                new_pred=p,
                new_obj=o,
                changed=(s, p, o) != (row["subj"], row["pred"], row["obj"]),
                split="test" if doc.doc_id in TEST else "tune",
            )
            if (doc.doc_id, s) in scope:
                r["match"] = (doc.doc_id, s, p, o) in truth
            else:
                r["match"] = None
            rows.append(r)

    m.model_observer = record
    target = result / "model"
    print("Проверка модели на десяти статьях", flush=True)
    stats = c.pipeline.run_corpus(str(folder), str(target), names=[c.NAME], log_every=1)
    if stats[c.NAME].get("docs") != 10 or any(q.get("errors") for q in stats.values()):
        raise RuntimeError(f"Ошибка прогона {stats}")
    checked = c.check.check_module(
        c.NAME, str(folder), str(target), list((c.ROOT / "ontology").glob("*.ttl"))
    )
    c.put(target / "checks.json", checked)
    if any(not e.startswith("среднее время") for e in checked["errors"]):
        raise RuntimeError(str(checked["errors"][:3]))
    model = {k: c.pipeline.load_facts(str(target), c.NAME, k) for k in docs}
    ans = edges(model)
    if len(rows) != sum(1 for r in rules if r[2] in m.SEMANTIC_REFERS) or not rows:
        raise RuntimeError("Число связей не совпало с числом ответов модели.")
    for row in rows:
        if (row["doc_id"], row["new_subj"], row["new_pred"], row["new_obj"]) not in ans:
            raise RuntimeError("Журнал модели расходится с фактическим результатом.")
    c.put(result / "predictions.json", rows)
    c.put(
        target / "evaluate_full.json",
        c.evaluate.evaluate(c.NAME, str(c.ANN / "m08_arxiv.jsonl"), str(folder), str(target)),
    )
    fields = "doc_id page split subj pred obj ref label score accepted new_subj new_pred changed match silver sentence".split()

    def safe(x):
        return "'" + x if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")) else x

    c.csvout(result / "review.csv", fields, [[safe(r[k]) for k in fields] for r in rows])
    scores = {}
    for key, ids in (("tune", TUNE), ("test", TEST), ("all", c.IDS)):
        scores[key] = {
            n: score(a, truth, scope, ids) for n, a in (("rules", rules), ("model", ans))
        }
        print(key, "F1 rules", scores[key]["rules"]["f1"], "| F1 model", scores[key]["model"]["f1"])
    examples = {(r["doc_id"], r["sentence"]): r["silver"] for r in rows if r["silver"]}
    summary = dict(
        profile=c.ANN.name,
        model=m.MODEL_ID,
        device=device,
        load_s=loaded,
        torch=str(torch.__version__),
        transformers=transformers.__version__,
        dtype=str(pipe.model.dtype),
        rules_check=info["check"],
        model_check=checked,
        docs=list(docs),
        tune=TUNE,
        test=TEST,
        best=best,
        trials=trials,
        scores=scores,
        candidates=len(rows),
        accepted=sum(r["accepted"] for r in rows),
        changed=sum(r["changed"] for r in rows),
        silver=dict(Counter(examples.values())),
        labels=dict(Counter(r["label"] for r in rows)),
        scope=len(scope),
        unresolved=len(c.evaluate.read_gold(c.ANN / "unresolved.jsonl")),
        by_doc={k: dict(n=sum(r["doc_id"] == k for r in rows), seconds=model[k].sec) for k in docs},
    )
    c.put(result / "summary.json", summary)
    md = report(summary, rows)
    (result / "REPORT.md").write_text(md, encoding="utf-8")
    stage = c.HERE / "stage04"
    stage.mkdir(exist_ok=True)
    for name in ["REPORT.md", "summary.json"]:
        destination = stage / name
        if not destination.exists():
            with destination.open("xb") as h:
                h.write((result / name).read_bytes())
    print(
        "Кандидатов",
        len(rows),
        "| принято",
        summary["accepted"],
        "| изменено связей",
        summary["changed"],
    )
    print(
        "check_module",
        "OK" if checked["passed"] else checked["errors"],
        "| мс на статью",
        checked["ms_per_doc"],
    )
    print("Отчёт", result / "REPORT.md")
    print("ГОТОВО" if checked["passed"] else "ПРОГОН ЗАВЕРШЁН С ПРЕВЫШЕНИЕМ ВРЕМЕНИ")
    return result


if __name__ == "__main__":
    main()
