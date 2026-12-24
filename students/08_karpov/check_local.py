"""Локальная проверка этапов 02–03. Запуск из корня проекта без сети."""

from pathlib import Path
import csv
import hashlib
import json
import re
import sys
import time
import tempfile
import unittest
from collections import Counter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
from mathkg import base, check, evaluate, pipeline, registry

STUDENT, MY_MODULE, SURNAME = "student-08", "m08", "karpov"
NAME = "extract_references"
WORK = ROOT / "work" / "karpov08_arxiv"
ANN = HERE / "stage03"
IDS = [f"K08_{i:02}" for i in range(1, 11)]
PATTERNS = {
    "Утверждения и определения": r"(?i)\b(?:лемм\w*|теорем\w*|следстви\w*|предложени\w*|определени\w*|theorems?|lemmas?|corollar(?:y|ies)|propositions?|definitions?)\s+(?:[a-z]\.)?\d+(?:\.\d+)*",
    "Сокращения": r"(?i)(?:\b(?:л|теор|thm|prop|eq|fig|рис|табл|def|lem|разд)\.|§)\s*\(?\d+(?:\.\d+)*\)?",
    "Перечисления утверждений": r"(?i)\b(?:lemmas|theorems|corollaries|лемм(?:ы|ах|ам|ами)?|теорем(?:ы|ах|ам|ами)?|следствия)\s+\d+(?:\.\d+)*\s*(?:,|and|и)\s*\d+(?:\.\d+)*",
    "Диапазоны утверждений": r"(?i)\b(?:lemmas|theorems|corollaries|лемм(?:ы|ах|ам|ами)?|теорем(?:ы|ах|ам|ами)?|следствия)\s+\d+(?:\.\d+)*\s*[–—−-]\s*\d+(?:\.\d+)*",
    "Диапазоны литературы": r"\[\d+\]?\s*[–—−-]\s*\[?\d+\]",
    "Литература с уточнением": r"(?i)\[(?:see )?\d+,\s*[A-ZА-Я§][^\]\n]{1,60}\]",
    "Автор и год": r"\b[A-Z][a-z]+(?:-[A-Z][a-z]+)?(?: and [A-Z][a-z]+| et al\.)?\s*\((?:19|20)\d\d\)",
    "Неявные отсылки": r"(?i)\b(?:(?:предыдущ\w+|приведённ\w+ выше) (?:лемм\w+|теорем\w+)|(?:above|previous|preceding) (?:lemma|theorem))\b",
    "Номер в скобках": r"\(\d+(?:\.\d+)*[ab]?\)",
    "Рисунки и таблицы": r"(?i)\b(?:рис\.|рисунок|fig\.|figure|табл\.|таблица|table)\s*\d+",
}


def put(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def csvout(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.writer(h, delimiter=";")
        w.writerow(fields)
        w.writerows(rows)


def corpus():
    for run in sorted(WORK.glob("run_*"), reverse=True):
        folder = run / "base"
        summary = folder / "docs.jsonl"
        if not summary.is_file():
            continue
        rows = evaluate.read_gold(summary)
        if sorted(r["doc_id"] for r in rows if r.get("status") == "ok") == IDS and all(
            (folder / (k + ".json")).is_file() for k in IDS
        ):
            return folder
    raise FileNotFoundError("Нужны результаты этапа 1 (python students/08_karpov/run.py base) в work/karpov08_arxiv.")


def read_docs(folder):
    return {i: base.read_doc(str(folder), i) for i in IDS}


def measure(docs, folder):
    import pysbd
    from razdel import sentenize

    segment = pysbd.Segmenter(language="en", clean=False, char_span=True)
    symbols = Counter()
    targets = Counter()
    forms = Counter()
    concordance = []
    examples = []
    for name, p in PATTERNS.items():
        for key, d in docs.items():
            for m in re.finditer(p, d.text):
                sample = " ".join(d.text[max(0, m.start() - 30) : m.end() + 30].split())
                if sample.startswith(("+", "-", "@", "=")):
                    sample = "'" + sample
                concordance.append(
                    (key, d.page_of(m.start()), name, m.start(), m.end(), m[0], sample)
                )
                forms[name] += 1
    for key, d in docs.items():
        symbols.update(d.text)
        targets.update(l.target.partition(".")[0] for l in d.links)
        for i, p in enumerate(d.paragraphs):
            t = d.text[p.start : p.end]
            if (
                re.search(r"(?i)\b(?:см\.|теорем\w+|лемм\w+|lemma|theorem|fig\.|et al\.)", t)
                and 25 < len(t) < 600
            ):
                ru = [x.stop for x in sentenize(t)]
                en = [len(t[: x.end].rstrip()) for x in segment.segment(t)]
                examples.append((key, i + 1, p.page, ru, en))
    csvout(
        folder / "concordance.csv",
        ["doc_id", "page", "form", "start", "end", "match", "context"],
        concordance,
    )
    csvout(folder / "sentences.csv", ["doc_id", "paragraph", "page", "razdel", "pysbd"], examples)
    info = {
        "links": dict(targets.most_common()),
        "forms": {k: forms[k] for k in PATTERNS},
        "symbols": {c: symbols[c] for c in "-–—−ё\u00a0"},
        "tested": len(examples),
        "different": sum(x[-2] != x[-1] for x in examples),
        "unmatched_links": sum(l.start < 0 for d in docs.values() for l in d.links),
    }
    put(folder / "stage02.json", info)
    return info


def read_labels(docs):
    expected = json.loads((ANN / "texts.json").read_text(encoding="utf-8"))
    scope = evaluate.read_gold(ANN / "scope.jsonl")
    rows = evaluate.read_gold(ANN / "m08_arxiv.jsonl")
    keys = {(r["doc_id"], r["subj"], r["pred"], r["obj"]) for r in rows}
    sources = {(r["doc_id"], r["subj"]) for r in scope}
    if (
        set(expected) != set(docs)
        or len(keys) != len(rows)
        or not all(k[:2] in sources for k in keys)
    ):
        raise ValueError("Неверные идентификаторы или повторы в разметке.")
    changed = [
        k
        for k, d in docs.items()
        if hashlib.sha256(d.text.encode("utf-8")).hexdigest() != expected[k]
    ]
    return keys, sources, scope, rows, changed


def metrics(truth, answers):
    tp = len(truth & answers)
    return {
        "tp": tp,
        "fp": len(answers) - tp,
        "fn": len(truth) - tp,
        "n": len(truth),
        "precision": round(tp / max(1, len(answers)), 4),
        "recall": round(tp / max(1, len(truth)), 4),
        "f1": round(2 * tp / max(1, len(answers) + len(truth)), 4),
    }


def inspect_version(folder, docs, where, student, labels):
    keys, sources, scope, rows, changed = labels
    # Сравнение этапа 3 использует только начальные правила, независимо от режима сборки.
    from unittest.mock import patch
    import os
    with patch.dict(os.environ, MATHKG_M08_STAGE="0", MATHKG_M08="rules"):
        pipeline.setup(student_modules=str(ROOT / "modules") if student else None)
    if student and "Карпов" not in registry.REGISTRY[NAME].author:
        raise RuntimeError("Не зарегистрирован modules/m08_references.py.")
    st = pipeline.run_corpus(str(folder), str(where), names=[NAME])
    if any(v.get("errors") or v.get("docs") != len(docs) for v in st.values()):
        raise RuntimeError(f"Неполный прогон {st}")
    ttl = list((ROOT / "ontology").glob("*.ttl"))
    tested = check.check_module(NAME, str(folder), str(where), ttl)
    if not tested["passed"] or tested["docs"] != len(docs):
        raise RuntimeError(str(tested["errors"][:6]))
    raw = set()
    timing = []
    mismatch = []
    self_hits = 0
    for key, d in docs.items():
        facts = pipeline.load_facts(str(where), NAME, key)
        timing.append(facts.sec)
        upstream = [
            f
            for name in registry.REGISTRY[NAME].requires
            for f in pipeline.load_facts(str(where), name, key).fragments
        ]
        spans = evaluate._spans(d, upstream)
        proves = {
            x.subj: x.obj
            for x in pipeline.load_facts(str(where), "extract_proofs", key).relations
            if x.pred == "moc:proves"
        }
        for x in facts.relations:
            raw.add((key, x.subj, x.pred, x.obj))
            if x.pred.startswith("moc:uses") and proves.get(x.subj) == x.obj:
                self_hits += 1
        for row in scope:
            if row["doc_id"] == key and spans.get(row["subj"]) != (row["start"], row["end"]):
                mismatch.append((key, row["subj"]))
        for g in rows:
            if g["doc_id"] != key:
                continue
            for side in ("subj", "obj"):
                target = g[side]
                q = g.get(side + "_quote")
                if target not in spans or (q and evaluate.locate(d, q) != spans[target][0]):
                    mismatch.append((key, target))
    results = {
        "all": len(raw),
        "check": tested,
        "possible_self": self_hits,
        "seconds": timing,
        "author": registry.REGISTRY[NAME].author,
        "changed": changed,
        "mismatch": mismatch,
    }
    put(where / "checks.json", results)
    if changed or mismatch:
        return results
    # Общий evaluate включает все фрагменты с размеченным предикатом.
    # Его вывод сохраняется отдельно для диагностики, он не используется как F1 по области.
    full = evaluate.evaluate(NAME, str(ANN / "m08_arxiv.jsonl"), str(folder), str(where))
    put(where / "evaluate_full.json", full)
    if full["unresolved_quotes"]:
        raise RuntimeError("Не удалось сопоставить цитаты эталона.")
    answers = {k for k in raw if k[:2] in sources}
    filters = {
        "all": lambda x: True,
        "uses": lambda x: x[2].startswith("moc:uses"),
        "bib": lambda x: x[2] == "moc:citesBibliographicReference",
        "formula": lambda x: x[2] == "moc:refersToFormula",
        "pdf_bib_formula": lambda x: (
            bool(docs[x[0]].links)
            and x[2] in ("moc:citesBibliographicReference", "moc:refersToFormula")
        ),
    }
    results["score"] = {
        k: metrics(set(filter(fn, keys)), set(filter(fn, answers))) for k, fn in filters.items()
    }
    # Консервативный сценарий: каждая неразрешимая цель считается ещё одним пропуском.
    missing = evaluate.read_gold(ANN / "unresolved.jsonl")
    extended = keys | {(r["doc_id"], r["subj"], "unresolved", r["target"]) for r in missing}
    results["score"]["including_unresolved"] = metrics(extended, answers)
    results["by_doc"] = {
        k: metrics({x for x in keys if x[0] == k}, {x for x in answers if x[0] == k}) for k in IDS
    }
    results["errors"] = {"extra": sorted(answers - keys), "missed": sorted(keys - answers)}
    csvout(
        where / "diff.csv",
        ["doc_id", "subj", "pred", "obj", "status"],
        [
            (*k, "TP" if k in keys & answers else "FN" if k in keys else "FP")
            for k in sorted(keys | answers)
        ],
    )
    return results


def compare(folder, docs, output):
    labels = read_labels(docs)
    info = {}
    for version in ("base", "rules"):
        print("Проверка", version, flush=True)
        data = inspect_version(folder, docs, output / version, version == "rules", labels)
        info[version] = data
        print("Всего связей", data["all"], "| check_module OK |", data["check"]["ms_per_doc"], "мс")
        if "score" in data:
            print("На размеченных фрагментах", data["score"]["all"])
    if all("score" in x for x in info.values()):
        info["gain"] = round(
            info["rules"]["score"]["all"]["f1"] - info["base"]["score"]["all"]["f1"], 4
        )
        print(f"Прирост F1 на пробной разметке {info['gain']:+.4f}")
    else:
        print(
            "Текст или позиции фрагментов отличаются от контрольных. F1 не рассчитан. См. checks.json."
        )
    put(output / "comparison.json", info)
    return info


def main():
    import test_rules

    suite = unittest.defaultTestLoader.loadTestsFromModule(test_rules)
    if not unittest.TextTestRunner().run(suite).wasSuccessful():
        raise SystemExit("Проверка правил не прошла.")
    folder = corpus()
    print("Статьи из", folder.parent.name, flush=True)
    out = Path(tempfile.mkdtemp(dir=WORK, prefix="m08_" + time.strftime("%Y%m%d_%H%M%S_")))
    docs = read_docs(folder)
    m = measure(docs, out)
    print("Этап 2. Переходов PDF", sum(m["links"].values()), "| проверено абзацев", m["tested"])
    result = compare(folder, docs, out)
    print("Файлы проверки:", out)
    if "gain" not in result:
        raise SystemExit("Требуется сверка разметки.")
    print("ГОТОВО")


if __name__ == "__main__":
    main()
