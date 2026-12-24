"""Повтор измерений по локальным tokenizer.json. Установка весов моделей не нужна.
Дополнительный пакет tokenizers==0.21.4. Параметр — каталог с e5.json и qwen.json.
"""

from pathlib import Path
import sys
import hashlib
from statistics import mean
from check_local import corpus, read_docs, put, WORK

SOURCES = {
    "e5": "https://huggingface.co/intfloat/multilingual-e5-base/resolve/main/tokenizer.json",
    "qwen": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct/resolve/main/tokenizer.json",
}


def measure_tokens(docs, directory):
    from tokenizers import Tokenizer

    report = {}
    for name, url in SOURCES.items():
        path = Path(directory) / (name + ".json")
        t = Tokenizer.from_file(str(path))
        t.no_truncation()
        t.no_padding()

        def count(text):
            return len(t.encode(text, add_special_tokens=False).ids)

        rows = []
        for key, d in docs.items():
            pars = [count(d.text[p.start : p.end]) for p in d.paragraphs]
            eq = [count(f.text) for f in d.formulas]
            rows.append(
                dict(
                    doc=key,
                    lang=d.lang,
                    tokens=count(d.text),
                    words=len(d.text.split()),
                    pars=len(pars),
                    par_tokens=sum(pars),
                    long_pars=sum(x > 512 for x in pars),
                    formula_tokens=sum(eq),
                    formulas=len(eq),
                )
            )
        report[name] = dict(
            source=url,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            results=rows,
            example=t.encode(r"\frac{x^2}{2}", add_special_tokens=False).tokens,
        )
    return report


def describe(report):
    for name, model in report.items():
        rows = model["results"]

        def ratio(x, y):
            return round(sum(r[x] for r in rows) / max(1, sum(r[y] for r in rows)), 2)

        print(
            name,
            "статья",
            mean(r["tokens"] for r in rows),
            "абзац",
            ratio("par_tokens", "pars"),
            "формула",
            ratio("formula_tokens", "formulas"),
            "статей длиннее 512 и 32768",
            [sum(r["tokens"] > v for r in rows) for v in (512, 32768)],
        )
        for lang in ["ru", "en"]:
            sub = [r for r in rows if r["lang"] == lang]
            print(
                lang,
                "токенов на элемент текста между пробелами",
                round(sum(r["tokens"] for r in sub) / sum(r["words"] for r in sub), 3),
            )
        print("LaTeX", model["example"])


if __name__ == "__main__":
    data = measure_tokens(read_docs(corpus()), sys.argv[1])
    describe(data)
    put(WORK / "tokens_repeat.json", data)
