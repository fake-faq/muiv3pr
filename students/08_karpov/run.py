"""Локальная проверка варианта 08. Справка по командам — python students/08_karpov/run.py -h."""
import argparse
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parent
ROOT = PROJECT.parents[1]
WORK = ROOT / "work" / "karpov08_arxiv"
sys.path[:0] = [str(ROOT), str(PROJECT), str(PROJECT / "final08")]
STEPS = {1:"run01.py", 2:"check_windows.py", 4:"run_stage04.py", 5:"run56.py",
         7:"run78.py", 9:"run910.py", 11:"final08/main08.py"}


def requirements(full=False):
    names = "pymupdf razdel pysbd pymorphy3 pymorphy3_dicts_ru rdflib pyoxigraph".split()
    if full:
        names += "torch transformers sentencepiece huggingface_hub faiss tokenizers".split()
    absent = [x for x in names if importlib.util.find_spec(x) is None]
    if absent:
        file = "requirements-full.txt" if full else "requirements.txt"
        file = PROJECT / file
        raise SystemExit("Отсутствуют пакеты: " + ", ".join(absent) +
                         f'\nВ каталоге проекта выполните: "{sys.executable}" -m pip install -r "{file}"')


def check_pdf(path=None):
    """Проверка всех десяти модулей на отдельном документе, без общего графа."""
    from article08 import process, pipeline, registry
    class LocalTools:
        def call(self, name, **params):
            return registry.REGISTRY[name].func(**params)
    pipeline.setup(str(ROOT / "modules"), str(ROOT / "query_tools"))
    WORK.mkdir(exist_ok=True, parents=True)
    out = Path(tempfile.mkdtemp(prefix="pdf_", dir=WORK))
    os.environ["KG_GRAPH_PATH"] = str(out / "article" / "graph.nt")
    result = process(LocalTools(), path, out)
    print("Документ", result["name"], "| модулей", len(result["layers"]),
          "| связей", result["n_refs"], "| зависимостей", len(result["edges"]))
    for e in result["edges"]:
        print(f'  {e["source"]} → {e["used"]}  (с. {e["page"]}, «{e["quote"]}»)')
    if path is None and not any(e["source"]=="Theorem 2" and e["used"]=="Lemma 1"
                                for e in result["edges"]):
        raise SystemExit("В учебном примере не обнаружена ожидаемая зависимость.")
    print("Результат", out / "article" / "result.json")


def check():
    import test_rules, test_stage04, test_stage56, test78
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromModule(m)
                               for m in (test_rules, test_stage04, test_stage56, test78))
    if not unittest.TextTestRunner().run(suite).wasSuccessful():
        raise SystemExit(1)
    check_pdf()
    print("Проверка завершена. Учебный пример обработан без загрузки моделей.")


def cache_model():
    if os.getenv("M08_LOCAL_MODEL"):
        return
    try:
        import truststore
        truststore.inject_into_ssl()
    except ImportError:
        pass
    from huggingface_hub import hf_hub_download
    model = "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"
    for name in ("config.json", "model.safetensors", "tokenizer_config.json",
                 "spm.model", "tokenizer.json", "special_tokens_map.json", "added_tokens.json"):
        print("mDeBERTa",name, flush=True)
        args = dict(repo_id=model, filename=name, token=False)
        try:
            path = hf_hub_download(**args, local_files_only=True)
        except FileNotFoundError:
            path = hf_hub_download(**args)
    os.environ["M08_LOCAL_MODEL"] = str(Path(path).parent)


def launch(n, *args):
    print(f"\nЭтап {n:02d} · {STEPS[n]}", flush=True)
    if n == 4:
        cache_model()
    if n == 7:
        os.environ["MATHKG_M01"] = "model"
    cmd = [sys.executable, "-B", "-u", str(PROJECT / STEPS[n]), *args]
    proc = subprocess.run(cmd, cwd=ROOT)
    if proc.returncode:
        raise SystemExit(f"Остановка на этапе {n:02d}. Ранее полученные результаты сохранены.")
    if n == 2:
        import json
        report = max(WORK.glob("m08_*/comparison.json"), key=lambda p:p.stat().st_mtime_ns)
        if "gain" not in json.loads(report.read_text(encoding="utf-8")):
            raise SystemExit("Тексты требуют сверки с разметкой. Расчёт остановлен.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action")
    commands.add_parser("check", help="Тесты и учебный PDF без подключения к сети")
    pdf = commands.add_parser("pdf", help="Обработать один новый PDF по правилам")
    pdf.add_argument("path", type=Path)
    commands.add_parser("base", help="Этапы 1–3 на десяти статьях")
    full = commands.add_parser("full", help="Все этапы с моделями, включая проверку агента")
    full.add_argument("--start", type=int, default=1, choices=list(STEPS), help="Продолжить с этапа")
    commands.add_parser("agent", help="Открыть локальный интерфейс после полного запуска")
    ask = commands.add_parser("ask", help="Задать вопрос после полного запуска")
    ask.add_argument("question")
    opts = parser.parse_args()
    action = opts.action or "check"
    if sys.version_info < (3,11):
        raise SystemExit("Требуется Python 3.11 или новее.")
    os.environ.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", MATHKG_M08_STAGE="0",
                      MATHKG_M08="rules", MATHKG_M01="rules", HF_HUB_DISABLE_XET="1",
                      HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
                      HF_HUB_DOWNLOAD_TIMEOUT="180")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if action in ("agent", "ask") and not any(WORK.glob("m08s910_*/done.json")):
        raise SystemExit("Сначала выполните python students/08_karpov/run.py full. Примеры ответов приведены в students/08_karpov/stage11/REPORT.md.")
    requirements(action in ("full","ask","agent"))
    if action=="check":
        check()
    elif action=="pdf":
        check_pdf(opts.path.resolve(strict=True))
    elif action=="base":
        launch(1)
        launch(2)
    elif action=="full":
        for n in STEPS:
            if n>=opts.start:
                launch(n, "--no-open")
        print("Полный расчёт завершён. Интерфейс — python students/08_karpov/run.py agent")
    elif action=="agent":
        launch(11)
    else:
        launch(11,"--ask",opts.question)


if __name__=="__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("Остановлено пользователем.")
