"""Проверка с профилем разметки, выбранным по точным идентификаторам текстов."""

import check_local as c
import json
import hashlib
import sys


def select_profile():
    folder = c.corpus()
    docs = c.read_docs(folder)
    actual = {
        k: hashlib.sha256(d.text.encode("utf-8")).hexdigest() for k, d in docs.items()
    }
    choices = [c.HERE / "stage03" / "pymupdf23", c.HERE / "stage03"]
    for version in choices:
        expected = json.loads((version / "texts.json").read_text(encoding="utf-8"))
        if actual == expected:
            c.ANN = version
            print(
                "Профиль разметки", version.name, "| все 10 текстов совпали", flush=True
            )
            return
    print("Текст не совпал с двумя проверенными вариантами. Оценка остановлена.")
    for k, d in docs.items():
        print(k, len(d.text), len(d.paragraphs), len(d.formulas), actual[k][:12])
    sys.exit(1)


if __name__ == "__main__":
    select_profile()
    c.main()
