"""Подготовка исходных статей и проверка базовых модулей."""
import csv
import json
import re
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

STUDENT, MY_MODULE, SURNAME = 'student-08', 'm08', 'karpov'
ROOT = Path(__file__).resolve().parents[2]
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass
sys.path.insert(0, str(ROOT))
try:
    import pymupdf
    from mathkg import base, pipeline, registry
    from mathkg.check import check_module
except ImportError as exc:
    raise SystemExit(f'Проверь, что используешь Python из .venv. {exc}') from exc

WORK = ROOT / 'work' / 'karpov08_arxiv'
PDF = WORK / 'pdf'
TOOL = 'extract_references'
PAPERS = [
    ('1106.3116v1', 'Special framed Morse functions on surfaces'),
    ('1412.2947v1', 'Об одном признаке свитчинговой разделимости графов по модулю q'),
    ('2004.08691v4', 'Ускоренный метаалгоритм для задач выпуклой оптимизации'),
    ('1108.1102v1', 'On globally sparse Ramsey graphs'),
    ('1509.05530v1', 'Ramsey number of a connected triangle matching'),
    ('1510.05190v4', 'Monochromatic tree covers and Ramsey numbers for set-coloured graphs'),
    ('1203.2538v3', 'Spanning trees and the complexity of flood-filling games'),
    ('1403.5806v3', 'Antiparallel d-stable Traces and a Stronger Version of Ore Problem'),
    ('2505.04613v4', 'Kernel Embeddings and the Separation of Measure Phenomenon'),
    ('2005.13771v4', 'Sparse SVM for Sufficient Data Reduction'),
]

def validate(path, version):
    with path.open('rb') as stream:
        if stream.read(5) != b'%PDF-':
            raise ValueError('Вместо PDF пришла веб-страница')
    with pymupdf.open(str(path), filetype='pdf') as pdf:
        if not len(pdf) or pdf.needs_pass:
            raise ValueError('Нечитаемый PDF')
        label = re.sub(r'\s+', '', pdf[0].get_text())
        if 'arXiv:' + version not in label:
            raise ValueError(f'На титульной странице нет номера arXiv:{version}')


def acquire():
    PDF.mkdir(parents=True, exist_ok=True)
    rows, missing = [], []
    last = 0.0
    for i, (version, title) in enumerate(PAPERS, 1):
        aid = version.split('v')[0]
        dest = PDF / (version + '.pdf')
        print(f'[{i}/10] {version}', flush=True)
        if dest.exists():
            try:
                validate(dest, version)
            except Exception as exc:
                raise RuntimeError(f'Проверь файл {dest}. {exc}. Существующий файл оставлен без изменений.') from exc
        else:
            for attempt, suffix in enumerate((version, aid, version + '.pdf')):
                url = 'https://arxiv.org/pdf/' + suffix
                time.sleep(max(0, last + (3.2, 6, 12)[attempt] - time.monotonic()))
                tmp = None
                try:
                    req = urllib.request.Request(url, headers={'User-Agent':'Karpov08-Academic-PDF/1.0'})
                    with urllib.request.urlopen(req, timeout=40) as response:
                        if not response.geturl().startswith('https://arxiv.org/'):
                            raise ValueError('Неожиданный адрес ответа')
                        with NamedTemporaryFile(dir=PDF, suffix='.pdf', delete=False) as f:
                            tmp = Path(f.name)
                            for block in iter(lambda: response.read(65536), b''):
                                f.write(block)
                                if f.tell() > 25_000_000:
                                    raise ValueError('Слишком большой файл')
                    validate(tmp, version)
                    tmp.rename(dest)
                    break
                except Exception as exc:
                    print('  Не удалось скачать', url, exc, flush=True)
                    if getattr(exc, 'code', None) == 429:
                        raise RuntimeError('arXiv временно ограничил загрузку. Повтори команду позже.') from exc
                finally:
                    last = time.monotonic()
                    if tmp is not None:
                        tmp.unlink(missing_ok=True)
        if dest.exists():
            rows.append((f'K08_{i:02d}', dest.name, version, title))
        else:
            missing.append(version)
    if missing:
        raise RuntimeError('Не удалось получить ' + ', '.join(missing) + '. Повтори команду. Готовые PDF сохранятся.')
    table(WORK / 'index.csv', ['doc_id','file','arxiv','title'], rows)
    return rows


def table(path, columns, rows, excel=False):
    with path.open('w', encoding='utf-8-sig' if excel else 'utf-8', newline='') as f:
        writer = csv.writer(f, delimiter=';' if excel else ',')
        writer.writerow(columns)
        writer.writerows(rows)


def process(rows):
    # Отдельная папка каждого запуска сохраняет предыдущие результаты.
    from tempfile import mkdtemp
    run = Path(mkdtemp(prefix=time.strftime('run_%Y%m%d_%H%M%S_'), dir=WORK))
    b, facts = run / 'base', run / 'facts'
    print('Проверяю текст PDF. Результаты будут в', run, flush=True)
    start = time.perf_counter()
    stats = base.build_corpus(str(WORK/'index.csv'), str(PDF), str(b), log_every=1)
    elapsed = time.perf_counter() - start
    docs = [json.loads(s) for s in (b/'docs.jsonl').read_text(encoding='utf-8').splitlines()]
    if stats.get('ok') != len(rows):
        raise RuntimeError(f'Проверку прошли не все статьи. Статусы {stats}. См. {b / "docs.jsonl"}')
    pipeline.setup()
    order = registry.extraction_order()
    print('Запускаю базовые модули', len(order), flush=True)
    modules = pipeline.run_corpus(str(b), str(facts), log_every=1)
    if len(order) != 10 or any(s.get('errors') or s.get('docs') != len(rows) for s in modules.values()):
        raise RuntimeError(f'Неполный прогон модулей. {modules}')
    ont = sorted((ROOT/'ontology').glob('*.ttl'))
    if len(ont) < 2:
        raise RuntimeError('Проверь наличие обоих файлов .ttl в ontology.')
    check = check_module(TOOL, str(b), str(facts), [str(f) for f in ont])
    info = dict(rows=rows, docs=docs, modules=modules, check=check, seconds=elapsed,
                python=sys.version.split()[0], pymupdf=pymupdf.__version__)
    (run/'summary.json').write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
    return run, info


def summarize(run, info):
    targets, predicates, sample = Counter(), Counter(), {}
    links, relations, articles = [], [], []
    docs = {x['doc_id']: x for x in info['docs']}
    for doc_id, _, version, title in info['rows']:
        doc = base.read_doc(str(run/'base'), doc_id)
        def get(name):
            return pipeline.load_facts(str(run/'facts'), name, doc_id)
        rel = get(TOOL).relations
        proofs = get('extract_proofs')
        proves = {r.subj:r.obj for r in proofs.relations if r.pred == 'moc:proves'}
        uses = [r for r in rel if r.pred.startswith('moc:uses')]
        same = [r for r in uses if proves.get(r.subj) == r.obj]
        for link in doc.links:
            kind = link.target.split('.')[0] or 'unknown'
            targets[kind] += 1
            sample.setdefault(kind, link.target)
            links.append([doc_id, link.page, kind, link.target, link.target_page,
                          link.start, link.end])
        for r in rel:
            predicates[r.pred] += 1
            context = ' '.join(doc.text[max(0, r.start-54):r.end+48].split())
            # При импорте в Excel фрагменты PDF должны оставаться текстом.
            if context.startswith(('=', '+', '-', '@')):
                context = "'" + context
            relations.append([doc_id, doc.page_of(r.start), r.subj, r.pred, r.obj,
                              r.start, r.end, int(r in same), context])
        articles.append(dict(id=doc_id, version=version, title=title, lang=doc.lang,
                             pages=docs[doc_id]['n_pages'], links=len(doc.links),
                             count=len(rel), uses=len(uses), same=len(same),
                             seconds=docs[doc_id]['sec']))
    table(run/'articles.csv', articles[0].keys(), [a.values() for a in articles], True)
    table(run/'links.csv', ['doc_id','page','kind','target','target_page','start','end'], links, True)
    table(run/'review.csv', ['doc_id','page','subj','pred','obj','start','end','possible_self_reference','context'],
          relations, True)
    n = len(articles)
    linked = sum(a['links'] > 0 for a in articles)
    uses = sum(a['uses'] for a in articles)
    same = sum(a['same'] for a in articles)
    pages = sum(a['pages'] for a in articles)
    check = info['check']
    result = 'пройдена' if check['passed'] else 'есть ошибки, см. summary.json'
    primary = ['cite','equation','theorem','lemma','section','figure','table','Item']
    ordered = primary + sorted(set(targets)-set(primary))
    lines = [
        '# Этап 1. Внутренние ссылки в математических статьях',
        '', 'Карпов Олег Денисович · Вариант 08 · extract_references',
        '', '## Задача и данные', '',
        'Цель работы — выяснить, в каких статьях можно использовать внутренние гиперссылки PDF, '
        'и проверить базовый поиск зависимостей между доказательствами и утверждениями.',
        '', f'Пробная выборка arXiv включает {n} статей, всего {pages} страниц. '
        'Она подобрана для отладки. Официальный тестовый набор и основной корпус из 1000 статей '
        'в этом эксперименте не использовались.',
        '', '## Результаты обработки', '',
        f'Проверку текстового слоя прошли {n} из {n} статей. Обработка через build_corpus заняла '
        f'{info["seconds"]:.2f} с без скачивания и запуска модулей. '
        f'Использованы Python {info["python"]} и PyMuPDF {info["pymupdf"]}.',
        '', f'Внутренние гиперссылки обнаружены в {linked} из {n} PDF ({100*linked/n:.0f} %). '
        f'Всего в Doc.links записано {len(links)} переходов. '
        'Выборка мала, поэтому переносить эту долю на весь корпус нельзя.',
        '', '| Статья | Язык | Страниц | Переходов PDF | Связей m08 | Из них зависимостей |',
        '|---|---|---:|---:|---:|---:|']
    for a in articles:
        lines.append(f'| [{a["version"]}](https://arxiv.org/abs/{a["version"]}) | {a["lang"]} | '
                     f'{a["pages"]} | {a["links"]} | {a["count"]} | {a["uses"]} |')
    lines += ['', '## Куда ведут гиперссылки', '',
              'Тип определён по части имени цели до первой точки. В некоторых PDF теоремы и леммы '
              'имеют общий префикс. Префикс сам по себе не доказывает вид утверждения.',
              '', '| Префикс цели | Переходов | Пример |','|---|---:|---|']
    for k in ordered:
        lines.append(f'| {k} | {targets[k]} | `{sample.get(k, "—")}` |')
    lines += ['', '## Работа базового модуля', '',
              f'Запущены все {len(info["modules"])} базовых модулей. '
              f'Модуль m08 выдал {len(relations)} связей, включая {uses} предполагаемых зависимостей '
              f'в доказательствах. Из них {predicates["moc:usesLemma"]} указывают на леммы.',
              '', 'Модуль ищет в тексте обозначения и номера, а затем проверяет, существует ли '
              'подходящий объект в статье. Гиперссылка может повысить уверенность. Число переходов '
              'в PDF и число связей различаются. Например, повторная ссылка в одном доказательстве '
              'может дать ту же связь, а некоторые ссылки в тексте вообще не кликабельны.',
              '', '| Тип связи | Количество |','|---|---:|']
    lines += [f'| `{key}` | {count} |' for key, count in predicates.most_common()]
    lines += ['', '## Проверка на примере', '',
              'В [статье Е. А. Кудрявцевой, с. 7](https://arxiv.org/pdf/1106.3116v1#page=7) '
              'автор начинает доказательство теоремы 2 словами «По теореме 1 и лемме 2». '
              'Ожидаются зависимости от теоремы 1 и леммы 2. Заголовок указывает, что именно доказывается.',
              '', f'Для {same} связей во всей выборке цель совпала с результатом, '
              'который доказывается по данным модуля 7. Такие случаи нужно проверить по PDF. '
              'Первое возможное улучшение — исключить название доказываемого результата в заголовке '
              'из поиска использованных утверждений.',
              '', f'Техническая проверка check_module для m08 {result}. Среднее время на статью '
              f'{check["ms_per_doc"]} мс. Точность и F1 пока не оценены. Для них требуется '
              'независимая ручная разметка на назначенных статьях.']
    (run/'REPORT.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    print(f'PDF: {n}/{len(PAPERS)} OK. Гиперссылок: {len(links)}. Связей m08: {len(relations)}.')
    print(f'Зависимостей: {uses}. Из них ссылок на леммы: {predicates["moc:usesLemma"]}.')
    print('Проверка m08:', result)
    print('Отчёт:', run/'REPORT.md', flush=True)
    if not check['passed']:
        raise RuntimeError(str(check['errors'][:3]))
    return articles, targets, predicates


if __name__ == '__main__':
    try:
        summarize(*process(acquire()))
        print('ГОТОВО')
    except KeyboardInterrupt:
        sys.exit('Остановлено. Загруженные статьи сохранены.')
    except Exception as error:
        sys.exit(f'ОШИБКА. {error}')
