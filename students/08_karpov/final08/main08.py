"""Сборка примеров, самопроверка и запуск локального интерфейса."""

import argparse, time
from core08 import *
from article08 import process
from probe08 import check_server
from web08 import render, host


def verify(a, answers, pdf, mcp, official):
    check = []

    def test(name, ok):
        if not ok:
            raise RuntimeError("Не прошла проверка — " + name)
        check.append(name)

    dep, unused, formula, cite, spec, gen, search = answers
    test(
        "Граф зависимости теоремы 2",
        {"теореме 1", "лемме 2"} == {s["quote"] for s in dep["sources"]}
        and "statement_dependency_graph" in dep["tools"],
    )
    test(
        "Леммы без входящего usesLemma",
        {"Lemma 3.3", "Lemma 3.4"} == {s["label"] for s in unused["sources"]},
    )
    test("Два места ссылки на формулу (9)", {s["page"] for s in formula["sources"]} == {1, 7})
    test("Цитирование работы [1] в доказательстве", "Теорема 2" in cite["text"])
    test("Частный случай", "Theorem 1.2" in spec["text"] and "Theorem 1.1" in spec["text"])
    test("Без ложного обобщения", gen["status"] == "empty")
    test("Смысловой поиск", bool(search["sources"]) and "search_m08" in search["tools"])
    test(
        "Полная сверка цитат с doc.text",
        all(
            s["quote"]
            and s["quote"] == a.doc(s["doc"]).text[s["start"] : s["end"]]
            and s["page"] == a.doc(s["doc"]).page_of(s["start"])
            for x in answers
            for s in x["sources"]
        ),
    )
    test("Набор группы не подменён", all(x["status"] == "missing" for x in official[:4]))
    test(
        "Уточнение номера",
        a.answer("На что опирается основная теорема в K08_01?", 0)["status"] == "clarify",
    )
    test("Запрос с двумя статьями", a.answer("Леммы K08_01 и K08_02", 1)["status"] == "clarify")
    test(
        "Порядок слоёв",
        len(pdf["layers"]) == 10
        and [r["layer"] for r in pdf["layers"]] == sorted(r["layer"] for r in pdf["layers"]),
    )
    if pdf["kind"].startswith("Учебный"):
        test(
            "Извлечение из нового учебного PDF",
            any(x["source"] == "Theorem 2" and x["used"] == "Lemma 1" for x in pdf["edges"]),
        )
    test(
        "Сервер MCP и вызовы инструментов",
        mcp["edges"] > 0 and mcp["links"] > 0 and mcp["rejected"],
    )
    test("Изоляция нового графа", len(a.dependencies("K08_01")) == mcp["edges"])
    return check


def run(a, path):
    out = Path(tempfile.mkdtemp(dir=WORK, prefix="m08s1112_" + time.strftime("%Y%m%d_%H%M%S_")))
    print("Проверка локального MCP-сервера...", flush=True)
    mcp = check_server()
    print(
        "MCP OK | инструментов",
        len(mcp["tools"]),
        "| зависимостей K08_01",
        mcp["edges"],
        flush=True,
    )
    print("Обработка отдельного PDF через 10 модулей...", flush=True)
    pdf = process(a, path, out)
    print("PDF", pdf["name"], "| зависимостей", len(pdf["edges"]), flush=True)
    print("Вопросы к графу. Загружаю Qwen из кэша. Это может занять несколько минут.", flush=True)
    choices = a.route(EXAMPLES)
    print(
        "Выбор инструмента",
        ("Qwen + правила" if a.nn else "только правила, Qwen недоступна · " + a.error),
    )
    a.cache = dict(zip(EXAMPLES, choices))
    answers = []
    for i, (q, ch) in enumerate(zip(EXAMPLES, choices), 1):
        print("Вопрос", i, "из", len(EXAMPLES), flush=True)
        answers.append(a.answer(q, ch))
    official = [a.answer(q, 4 if i == 4 else None) for i, q in enumerate(OFFICIAL)]
    checks = verify(a, answers, pdf, mcp, official)
    payload = dict(
        docs=a.docs, answers=answers, official=official, pdf=pdf, mcp=mcp, checks=checks, qwen=a.nn
    )
    save(out / "proof.json", payload)
    save(
        out / "mcp-config.json",
        {
            "mcpServers": {
                "karpov08": dict(command=sys.executable, args=["-u", str(HERE / "server08.py")])
            }
        },
    )
    (out / "Karpov08_agent.html").write_text(render(payload), encoding="utf8")
    from reports08 import reports

    reports(a, out, payload)
    print("Проверок пройдено", len(checks), "из", len(checks))
    print("Результаты", out, flush=True)
    print("ГОТОВО", flush=True)
    return payload


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--ask")
    args = parser.parse_args()
    print("Локальные этапы 11 и 12 · Карпов Олег Денисович")
    a = Agent()
    if args.ask:
        result = a.answer(args.ask)
        print(result["text"])
        for e in result["sources"]:
            print(e["doc"], "стр.", e["page"], e["quote"], e["module"], e["method"])
        return
    payload = run(a, args.pdf)
    if not args.no_open:
        host(a, payload)


if __name__ == "__main__":
    main()
