"""Автономная интерактивная схема и два отчёта."""

import csv, json, re
from pathlib import Path
import check_local as c

HERE = Path(__file__).resolve().parent


def short(x):
    return x.rsplit("/", 1)[-1]


def build_view(out, s, a, raw, ev, docs):
    with (c.WORK / "index.csv").open(encoding="utf-8-sig", newline="") as h:
        meta = {r["doc_id"]: r for r in csv.DictReader(h)}
    data = {}
    for k, d in docs.items():
        name = meta[k]
        if (
            not re.fullmatch(r"[0-9.]+v[0-9]+", name["arxiv"])
            or name["file"] != Path(d.meta["file"]).name
        ):
            raise ValueError(f"{k} не совпадает индекс")
        labels = {}
        for mod in ("extract_statements", "extract_definitions", "extract_proofs"):
            for f in c.pipeline.load_facts(str(out / "facts"), mod, k).fragments:
                labels[f.id] = dict(
                    name=f.label or f.id, page=f.page, kind=f.cls[4:], start=f.start
                )
        edges = []
        for e in ev:
            if e["doc_id"] != k:
                continue
            base = labels[e["proof"]]["start"]
            e = dict(e)
            e["left"] = d.text[max(0, base, e["start"] - 105) : e["start"]]
            e["right"] = d.text[e["end"] : e["end"] + 112]
            if e["source"] is None:
                e["source"] = e["proof"]
            edges.append(e)
        data[k] = dict(
            title=name["title"],
            arxiv=name["arxiv"],
            nodes=labels,
            edges=edges,
            proofs=next(
                (x for x in a["proofs"] if short(x["doc"]) == k), dict(total=0, used=0, refs=0)
            ),
            query=(out / "queries" / ("dependencies_" + k + ".rq")).read_text(encoding="utf-8"),
            raw=[
                dict(
                    proof=short(r["proof"]),
                    x=r["xLabel"] or short(r["x"]),
                    y=r["yLabel"] or short(r["y"]),
                    rel=r["rel"].split("#")[-1],
                )
                for r in raw[k]
            ],
        )
    report = dict(
        data=data,
        stats={
            k: s[k]
            for k in (
                "triples",
                "used",
                "refs",
                "total",
                "relations",
                "percent",
                "uses",
                "flags",
                "props",
            )
            if k in s
        },
        unused=a["unused"],
        relations=a["relations"],
    )
    payload = (
        json.dumps(report, ensure_ascii=False, separators=(",", ":"))
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    html = (HERE / "view78.html.in").read_text(encoding="utf-8").replace("__DATA__", payload)
    (out / "Karpov08_graph.html").write_text(html, encoding="utf-8")


def reports(out, s, a, raw, ev):
    heading = "**Карпов Олег Денисович · Вариант 08 · student-08 · m08**"
    props = "\n".join(f"| `{k}` | {v} |" for k, v in s["props"].items())
    totals = "\n".join(
        f"| {short(r['doc'])} | {r['total']} | {r['refs']} | {r['used']} |" for r in a["proofs"]
    )
    first = [r for r in raw["K08_01"] if r["xLabel"] == "Теорема 2"]
    demo = "\n".join(
        f"| {r['xLabel']} | {r['rel'].split('#')[-1]} | {r['yLabel']} | {short(r['proof'])} |"
        for r in first
    )
    steps = s["per_query"]
    failed = [x["module"] for x in s["checks"] if not x["passed"]]
    status = (
        "Все десять модулей прошли проверку."
        if not failed
        else "Нужно проверить время модулей " + ", ".join(failed) + "."
    )
    per = s["percent"]
    main = f"""# Этап 07. Локальный граф математических статей

{heading}

## Данные и построение

В эксперименте использованы 10 статей arXiv, прошедших проверку текстового слоя. Для каждой статьи сохранены результаты десяти модулей. Для m08 и пяти его зависимостей взяты файлы из последнего полного прогона этапа 6. Модули 1, 5, 9 и 10 запущены дополнительно. Время в `checks.json` относится к соответствующим запускам. {status}

В этой сборке использованы модуль метаданных m01 Ускова К. И., мой модуль ссылок m08 и восемь базовых модулей. Для поиска авторов и организаций в m01 применяется модель Babelscape/wikineural-multilingual-ner. Полный эксперимент требует утверждённой групповой сборки, личного корпуса из 1000 статей и загрузки в GraphDB. На этом этапе применён PyOxigraph без автоматического логического вывода.

Штатная функция `to_rdf.corpus_to_ntriples` записала {s["lines"]} строк в `graph.nt`. После устранения одинаковых RDF-троек при загрузке осталось **{s["triples"]} уникальных троек**. Имя локального графа — `{s["graph"]}`.

## Доказательства и зависимости

Из {s["total"]} доказательств хотя бы одна зависимость есть у {s["used"]}. Доля составляет **{str(per).replace(".", ",")} %** от всех доказательств. В знаменатель включены и доказательства без ссылок. Число доказательств со ссылками — {s["refs"]}. В {s["refs"] - s["used"]} из них ссылки ведут только на другие объекты, например на формулы или литературу. Число доказательств без распознанных ссылок — {s["total"] - s["refs"]}.

| Статья | Доказательства | Со ссылкой | С зависимостью |
|---|---:|---:|---:|
{totals}

## Связи по свойствам

Число связей по свойствам m08 в графе — {s["relations"]}. В их числе {s["uses"]} прямых зависимостей. Одно доказательство может использовать несколько результатов. Подсчёт SPARQL по каждому свойству сопоставлен с исходными фактами.

| Свойство | Число |
|---|---:|
{props}

## Ограничения

Результаты зависят от того, как модуль 7 выделил доказательства. Например, в K08_10 заголовок говорит о теореме 2.4, а связь `proves` указывает на лемму A.1, которую использует это же доказательство. В RDF сохранена исходная связь. В представлении для разбора предложено уточнение по заголовку с предупреждением. Точность этих выводов нужно проверить по PDF.
"""
    second = f"""# Этап 08. Запросы к графу зависимостей

{heading}

## Инструмент

Функция `statement_dependency_graph(doc_id)` зарегистрирована в `query_tools/q08_dependencies.py`. По идентификатору статьи она находит доказательства, их цели `moc:proves` и четыре вида использования — леммы, теоремы, определения и другого результата. Одна строка соответствует паре «доказательство и использованный объект» с типом зависимости. Поле page содержит начало доказательства. Точная страница ссылки берётся из файла `results/evidence.json` по границам фрагмента.

Вызов инструмента для всех десяти статей вернул **{s["raw"]} строк**. Проверены идентификаторы источника, доказательства и цели, свойство и дословная цитата из текста. Совпадение с фактами модуля подтверждает перенос данных в RDF. Оно само по себе не подтверждает математическую корректность связей.

## Проверка по тексту статьи

Вызов `statement_dependency_graph("K08_01")` возвращает в числе прочих следующие строки.

| Что доказывают | Использование | На что опираются | Доказательство |
|---|---|---|---|
{demo}

В тексте на странице 7 читаем «По теореме 1 и лемме 2 выполнено…». Обе ссылки обнаружены. Если перейти на следующий уровень, видно, что доказательство леммы 2 также опирается на теорему 1.

## Дополнительные выборки

| Файл запроса | Содержание | Строк |
|---|---|---:|
| properties.rq | Частоты свойств m08 | {steps["properties"]} |
| proofs.rq | Доказательства и доли по статьям | {steps["proofs"]} |
| unused.rq | Леммы без входящей связи usesLemma | {steps["unused"]} |
| chains.rq | Пути из двух шагов без повторения узлов | {steps["chains"]} |
| relations.rq | Прямые отношения между утверждениями | {steps["relations"]} |
| citations.rq | Ссылки из доказательств на библиографические записи | {steps["citations"]} |
| doubts.rq | Нет цели доказательства или цель совпадает с зависимостью | {steps["doubts"]} |

Отсутствие входящей связи означает только, что в распознанных доказательствах модуль не нашёл такого использования. Возможны ссылки без номера и ошибки разбора. Цепочки вычислены по исходной разметке m07. Для {s["flags"].get("unresolved", 0)} зависимостей заголовок не удалось однозначно сопоставить с результатом, ещё для {s["flags"].get("mismatch", 0)} имеется расхождение. Визуализация выделяет эти случаи. Число строк в doubts.rq относится только к структурной проверке RDF.

## Воспроизведение

Локальный прогон создаёт файлы запросов в `queries/` и результаты в `results/`. Для повторного запуска в PowerShell из корня проекта

```powershell
.\\.venv\\Scripts\\python.exe -u .\\students\\08_karpov\\run78.py
```

Запросы выполнены в PyOxigraph на пробной выборке. Подключение к серверу группы и проверка на общем наборе остаются отдельным шагом.
"""
    for n, body in ((7, main), (8, second)):
        path = out / f"stage{n:02}"
        path.mkdir(exist_ok=True)
        (path / "REPORT.md").write_text(body, encoding="utf-8")
        dest = HERE / path.name
        dest.mkdir(exist_ok=True)
        if not (dest / "REPORT.md").exists():
            with (dest / "REPORT.md").open("x", encoding="utf-8") as h:
                h.write(body)
