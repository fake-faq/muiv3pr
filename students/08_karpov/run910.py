"""Этапы 9–10. Запуск из локальной копии репозитория."""

import os, sys, time, tempfile, subprocess, unittest, argparse, json
from pathlib import Path
from collections import Counter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
from query_tools import q08_dependencies as h
from show910 import render

WORK = h.WORK

for k, v in {
    "HF_HUB_DISABLE_XET": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1",
    "HF_HUB_DOWNLOAD_TIMEOUT": "180",
    "HF_HUB_ETAG_TIMEOUT": "35",
    "TOKENIZERS_PARALLELISM": "false",
}.items():
    os.environ.setdefault(k, v)


def prepare_faiss():
    try:
        return h.faiss_lib()
    except ModuleNotFoundError as ex:
        if ex.name != "faiss":
            raise
    target = WORK / "faiss_1_13_2"
    print("FAISS для поиска по векторам. Загрузка в рабочую папку без изменения .venv", flush=True)
    spec = "faiss-cpu==1.13.2"
    if os.name == "nt" and sys.version_info[:2] == (3, 13) and sys.maxsize > 2**32:
        spec += " --hash=sha256:cb4b5ee184816a4b099162ac93c0d7f0033d81a88e7c1291d0a9cc41ec348984"
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        req = Path(tmp) / "requirements.txt"
        req.write_text(spec + "\n", encoding="ascii")
        stage = Path(tmp) / "lib"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--only-binary=:all:",
                "--no-deps",
                "--disable-pip-version-check",
                "--target",
                str(stage),
                "-r",
                str(req),
            ],
            check=True,
        )
        stage.rename(target)
    return h.faiss_lib()


def controls():
    return [
        [json.loads(l) for l in h.read(f).splitlines() if l.strip()]
        for f in (HERE / "local08.jsonl", ROOT / "eval/queries_08.jsonl")
    ]


def evaluate(g, rows, index, encoder):
    local, group = controls()
    if len(local) != 5 or len(group) != 5:
        raise ValueError("Ожидалось два списка по пять запросов")
    for q in local:
        if q["quote"] not in g["items"][q["key"]]["text"]:
            raise ValueError("Нужно сверить цитату " + q["key"])
    vec = encoder.encode(["query: " + q["query"] for q in local + group])
    hits = h.ranked(rows, index, vec, g, 5, "refs")
    raw = h.ranked(rows, index, vec[: len(local)], g, 5, "all")
    for i, q in enumerate(local + group):
        q["hits"] = hits[i]
        if i < len(local):
            for name, lst in [("rank", hits[i]), ("rank_all", raw[i])]:
                q[name] = next((j + 1 for j, t in enumerate(lst) if t["key"] == q["key"]), None)
            q["page"] = g["items"][q["key"]]["page"]
            q["baseline"] = raw[i]
        for x in hits[i]:
            x["card"] = h.card(g, x["key"])

    def score(key):
        ranks = [q[key] for q in local]
        return dict(
            hit1=sum(r == 1 for r in ranks),
            hit5=sum(bool(r) for r in ranks),
            mrr5=round(sum(1 / r for r in ranks if r) / len(ranks), 4),
        )

    return dict(local=local, group=group, metrics=score("rank"), all_metrics=score("rank_all"))


def choose_graph():
    for path in sorted(WORK.glob("m08s78_*"), reverse=True):
        if all(
            (path / name).is_file()
            for name in ["graph.nt", "results/evidence.json", "summary.json", "stage08/REPORT.md"]
        ):
            return path
    raise FileNotFoundError("Не найден завершённый граф этапа 8 в " + str(WORK))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--query")
    parser.add_argument("--scope", default="all", choices=["all", "refs", "statements"])
    parser.add_argument("--doc", default="")
    parser.add_argument("--rebuild", action="store_true")
    args = parser.parse_args()
    if args.query:
        for i, x in enumerate(h.search_m08(args.query, 5, args.scope, args.doc), 1):
            print(i, x["key"], "стр.", x["card"]["hit"]["page"], x["score"], x["passage"][:235])
            for p in x["card"]["root"]["proofs"]:
                for child in p["uses"]:
                    print("   ", child["label"], "стр.", child["page"], child["evidence"]["flag"])
                    for cp in child.get("proofs", []):
                        print("      ", cp["label"], "стр.", cp["page"])
        return
    source = choose_graph()
    print("Граф этапа 8", source.name, flush=True)
    fingerprint = h.digest(source / "graph.nt")
    last = h.latest()
    if (
        last
        and not args.rebuild
        and h.get(last / "done.json")["graph_sha256"] == fingerprint
        and (last / "Karpov08_search.html").is_file()
    ):
        print("Уже готово. Для принудительной пересборки есть --rebuild")
        out = last
    else:
        t = time.monotonic()
        g = h.graph_data(source)
        print(
            "Проверено зависимостей",
            len(g["flags"]),
            "| фрагментов для поиска",
            len(h.corpus(g)),
            flush=True,
        )
        import test910

        suite = unittest.defaultTestLoader.loadTestsFromModule(test910)
        test910.GRAPH = g
        if not unittest.TextTestRunner().run(suite).wasSuccessful():
            raise SystemExit("Остановка после тестов")
        print(
            "Подготовка PyTorch. При первом запуске загрузка может занять несколько минут.",
            flush=True,
        )
        import torch

        f = prepare_faiss()
        enc = h.Encoder()
        out = Path(tempfile.mkdtemp(dir=WORK, prefix="m08s910_" + time.strftime("%Y%m%d_%H%M%S_")))
        rows, index = h.build_index(out, g, enc)
        index = h.load_index(out)
        if index.ntotal != len(rows) or index.d != 768:
            raise ValueError("Ошибка проверки индекса")
        print("Этап 9 | FAISS", index.ntotal, "векторов | размерность", index.d, flush=True)
        results = evaluate(g, rows, index, enc)
        summary = dict(
            source=source.name,
            graph_sha256=fingerprint,
            model=h.MODEL,
            revision=h.REV,
            device=enc.name,
            faiss=f.__version__,
            seconds=round(time.monotonic() - t, 1),
            counts=dict(Counter(g["items"][k]["kind"] for k in h.corpus(g))),
            fragments=len(h.corpus(g)),
            vectors=index.ntotal,
            dimension=index.d,
            dependencies=len(g["flags"]),
            review=sum(x["flag"] != "ok" for x in g["flags"].values()),
            metrics=results["metrics"],
            all_metrics=results["all_metrics"],
        )
        h.save(out / "results.json", results)
        h.save(out / "example.json", h.card(g, "K08_01/st-0003"))
        render(out, summary, results, g)
        h.save(out / "done.json", summary)
    s = h.get(out / "done.json")
    print(
        "Этап 10 | найдено контрольных фрагментов в топ-5",
        s["metrics"]["hit5"],
        "из 5 | MRR@5",
        s["metrics"]["mrr5"],
    )
    print("Запросы группы без оценки. Нужен общий набор.")
    view = out / "Karpov08_search.html"
    print("Карточки", view)
    print("ГОТОВО", flush=True)
    if os.name == "nt" and not args.no_open:
        try:
            os.startfile(str(view))
        except OSError:
            print("Открой HTML вручную.")


if __name__ == "__main__":
    main()
