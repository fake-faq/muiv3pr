"""Вариант 08. Внутренние ссылки и зависимости. Карпов Олег Денисович.

Вход — Doc и локальные фрагменты m02/03/04/06/07. Приоритет имеют
согласованные с текстом переходы PDF. Локальные объекты модуль не создаёт.
"""

import hashlib
import os
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import replace

from mathkg import models
from mathkg.model import Doc, Context, Facts, formula_id, paragraph_id
from mathkg.registry import tool

REQUIRES = (
    "extract_structure",
    "extract_statements",
    "extract_definitions",
    "extract_bibliography",
    "extract_proofs",
)
KINDS = {
    "Theorem": r"теорем[а-яё]*|theorems?|thms?\.|теор\.",
    "Lemma": r"лемм[а-яё]*|lemmas?|lem\.|л\.",
    "Proposition": r"предложени[а-яё]*|propositions?|props?\.|предл\.",
    "Corollary": r"следстви[а-яё]*|corollar(?:y|ies)|cor\.",
    "Claim": r"утверждени[а-яё]*|claims?|утв\.",
    "Conjecture": r"гипотез[а-яё]*|conjectures?",
    "Definition": r"определени[а-яё]*|definitions?|defs?\.|опр\.",
    "Section": r"раздел[а-яё]*|разд\.|sections?|sect?\.|§",
    "Figure": r"рисунк[а-яё]*|рисунок|рис\.|figures?|figs?\.",
    "Table": r"таблиц[а-яё]*|табл\.|tables?|tab\.",
}
WORDS = "|".join("(?P<%s>%s)" % item for item in KINDS.items())
NUM = r"(?:[A-ZА-Я]\.)?\d+(?:\.\d+)*[a-z]?(?!\w|\.\d)"
REF = re.compile(r"(?<!\w)(?:" + WORDS + r")[ \t\n]*(?:№\s*)?(" + NUM + ")", re.I)
MORE = re.compile(r"\s*(,\s*(?:and\b|и\b)?|and\b|и\b|или\b|or\b|[–—−-])\s*(" + NUM + ")", re.I)
EQ = re.compile(r"\(\s*(" + NUM + r")\s*\)", re.I)
CITE = re.compile(
    r"\[\s*(?:(?:see|см\.|e\.g\.)\s+)?(?P<first>[1-9]\d{0,3})"
    r"(?P<rest>(?:\s*[,;–—−-]\s*[1-9]\d{0,3})*)"
    r"(?P<loc>\s*[,;:]\s*(?=[a-zа-яё§])[^\[\]\n]{1,110})?\s*\]",
    re.I,
)
CHAIN = re.compile(r"\s*[–—−-]\s*\[\s*([1-9]\d{0,3})\s*\]")
IMPL = re.compile(
    r"(?<!\w)(?:(?:предыдущ\w+|предшествующ\w+|указанн\w+ выше|"
    r"привед[её]нн\w+ выше|above|previous|preceding)\s+"
    r"(?P<before>theorem|lemma|proposition|definition|corollary|лемм\w*|теорем\w*|"
    r"определени\w*|предложени\w*|следстви\w*)|"
    r"(?P<after>theorem|lemma|proposition|definition|corollary|лемм\w*|теорем\w*|"
    r"определени\w*|предложени\w*|следстви\w*)\s+(?:выше|above))\b",
    re.I,
)
NAME = r"[A-ZА-ЯЁ][a-zа-яёÀ-ÿ]+(?:[-’'][A-ZА-ЯЁ]?[a-zа-яёÀ-ÿ]+)*"
AUTHOR = re.compile(
    r"(?<![\w-])("
    + NAME
    + r")(?:(?:\s+(?:and|и|&)\s+("
    + NAME
    + r"))|\s+(?:et al\.|и др\.))?\s*(?:\(\s*|,\s*)((?:18|19|20)\d\d)[a-z]?\)?"
)
END = re.compile(
    r"[□■∎◻▲]|\bQ\.\s*E\.\s*D\.|\n\n(?:(?:\d+(?:\.\d+)*\.?)\s+"
    r"(?:[A-Z][a-z]{2,}|[А-ЯЁ][а-яё]{2,})|References\b|Литература\b|"
    r"Список литературы|Приложение\b|Appendix\b|We (?:now (?:turn|define|present)|"
    r"are now ready|conclude this section|now prove)|Now we are ready|In summary, we |In this section |"
    r"Следующая лемма|В заключени[еи],)"
)
PROOF_HEAD = re.compile(r"^\s*(?:Proof\s+of(?:\s+the)?|Доказательство)\s*$", re.I)
CAPTION = re.compile(r"^\s*(?:рис(?:унок|\.)|fig(?:ure|\.)|табл(?:ица|\.)|table)\s*\d", re.I)
USES = {"Lemma": "usesLemma", "Theorem": "usesTheorem", "Definition": "usesDefinition"}
REFERS = {
    k: "refersTo" + k for k in ("Theorem", "Definition", "Figure", "Table", "Section", "Formula")
}
BIB = "citesBibliographicReference"
LINKTYPE = {
    "cite": "ReferenceEntry",
    "equation": "Formula",
    "eq": "Formula",
    "section": "Section",
    "subsection": "Section",
    "figure": "Figure",
    "table": "Table",
    "lemma": "Lemma",
    "lem": "Lemma",
    "lmm": "Lemma",
    "thm": "Theorem",
    "theorem": "Theorem",
    "thrm": "Theorem",
    "definition": "Definition",
    "def": "Definition",
    "prpstn": "Proposition",
    "proposition": "Proposition",
    "corollary": "Corollary",
    "crllr": "Corollary",
}
STAT = set(KINDS) - {"Figure", "Table", "Section"}


def expand(a, b):
    """Только целые диапазоны внутри одного раздела, без неограниченного разворачивания."""
    x, y = a.rpartition("."), b.rpartition(".")
    if x[:2] == y[:2] and x[2].isdigit() and y[2].isdigit() and max(len(x[2]), len(y[2])) <= 5:
        lo, hi = int(x[2]), int(y[2])
        if 0 < hi - lo <= 100:
            return [x[0] + x[1] + str(v) for v in range(lo + 1, hi + 1)]
    return [b]


def kind_of(m):
    return next(k for k in KINDS if m.group(k))


def extract_rules(doc: Doc, ctx: Context) -> Facts:
    """Ссылки на объекты статьи и зависимости доказательств, с опорой на переходы PDF."""
    out = Facts("extract_references", doc.doc_id)
    text = doc.text
    structure, statements, definitions, bibliography, proofs = map(ctx.facts, REQUIRES)
    objects = defaultdict(list)
    for f in statements.fragments + definitions.fragments:
        tag = f.cls.split(":")[-1]
        if tag in STAT and f.number:
            objects[tag, str(f.number)].append(f)
    for f in structure.fragments:
        tag = f.cls.split(":")[-1]
        if tag == "Caption":
            m = REF.match(text, f.start)
            if m and kind_of(m) in ("Figure", "Table"):
                objects[kind_of(m), m.group(m.re.groups)].append(f)
        elif f.number:
            objects[tag if tag in ("Figure", "Table") else "Section", str(f.number)].insert(0, f)
    for f in doc.formulas:
        if f.number:
            objects["Formula", str(f.number)].append(f)
    labels = defaultdict(list)
    for r in bibliography.relations:
        if r.pred == "moc:hasLabel":
            labels[r.subj].append(str(r.obj))
    entries = bibliography.find("moc:ReferenceEntry")
    authors = defaultdict(list)
    for f in entries:
        if f.number:
            objects["ReferenceEntry", str(f.number)].append(f)
        src = text[f.start : f.end][:380]
        explicit = [f.label or "", f.attrs.get("moc:hasLabel", ""), *labels[f.id]]
        for value in [*explicit, src]:
            if not value or not isinstance(value, str):
                continue
            year = re.search(r"(?<!\d)(?:18|19|20)\d\d(?!\d)", value)
            names = re.findall(
                NAME, value[: year.start()] if year else "", re.I if value in explicit else 0
            )
            if year and names:
                authors[names[0].casefold(), year.group()].append((f, value.casefold()))
    bibspans = [(s.start, s.end) for s in bibliography.find("moc:Bibliography")]
    # После библиографии могут идти приложения. Отдельно ограничиваем слишком длинные доказательства.
    boundaries = []
    for f in proofs.find("moc:Proof"):
        stop = END.search(text, f.start, f.end)
        boundaries.append((f.start, stop.start() if stop else f.end, f))
    bounds = sorted(boundaries, key=lambda v: v[0])
    # Заголовок имеет приоритет над предположением m07 о ближайшем утверждении.
    proved = {r.subj: r.obj for r in proofs.relations if r.pred == "moc:proves"}
    named = {}
    for start, _, proof in bounds:
        m = REF.search(text, start, min(start + 90, proof.end))
        if m and PROOF_HEAD.match(text[start : m.start()]):
            named[proof.id] = (kind_of(m), m[m.re.groups])
    heads = [v[0] for v in bounds]

    def proof_at(pos):
        i = bisect_right(heads, pos) - 1
        return bounds[i][2] if i >= 0 and pos < bounds[i][1] else None

    pars = [p.start for p in doc.paragraphs]

    def para(pos):
        i = bisect_right(pars, pos) - 1
        return i if i >= 0 and pos < doc.paragraphs[i].end else None

    def ignore(pos):
        return any(a <= pos < b for a, b in bibspans)

    links = defaultdict(list)
    for l in doc.links:
        if 0 <= l.start < l.end <= len(text):
            k = LINKTYPE.get(l.target.partition(".")[0].lower())
            if k:
                links[l.page].append((l, k))

    def anchor(a, b, kind, num):
        hits = []
        for l, k in links[doc.page_of(a)]:
            if l.start >= b or a >= l.end:
                continue
            if k != kind and not (k in STAT and kind in STAT):
                continue
            # Имена hyperref могут использовать общий счётчик для разных типов.
            if l.end - l.start > 18 and not re.search(
                r"(?<!\d)" + re.escape(num) + r"(?!\d)", l.target
            ):
                continue
            hits.append(l)
        return min(hits, key=lambda l: l.end - l.start, default=None)

    seen = set()

    def emit(kind, f, a, b, confidence):
        if not f or ignore(a) or not 0 <= a < b <= len(text):
            return
        i = para(a)
        proof = proof_at(a)
        if proof and kind in STAT:
            if proof.id in named:
                if named[proof.id] == (kind, str(f.number)):
                    return
            elif proved.get(proof.id) == f.id:
                return
            if PROOF_HEAD.match(text[proof.start : a]):
                return
            # Подпись рисунка может оказаться посередине разорванного доказательства.
            if i is not None and CAPTION.match(text[pars[i] : a]):
                proof = None
        if not proof and i is None:
            return
        source = proof.id if proof else paragraph_id(i)
        target = formula_id(f.i) if kind == "Formula" else f.id
        if kind == "ReferenceEntry":
            pred = BIB
        elif kind in STAT and proof:
            pred = USES.get(kind, "usesResult")
        else:
            pred = REFERS.get(kind, "refersToStatement")
        key = (source, "moc:" + pred, target)
        if key not in seen and source != target:
            seen.add(key)
            out.add(*key, start=a, end=b, confidence=confidence)

    def resolve(kind, num, a, b, link=None, score=0.8):
        if not num or ignore(a):
            return
        link = link or anchor(a, b, kind, num)
        candidates = objects.get((kind, num), [])
        if kind == "Formula":
            page = doc.page_of(a)
            if any(f.start <= a < f.end and f.number == num for f in doc.formulas):
                return
            if link is None:
                candidates = [f for f in candidates if f.page == page]
                if (
                    re.match(r"\s*(?:[A-Za-zА-Яа-я]|$)", text[b : b + 8])
                    and not text[text.rfind("\n", 0, a) + 1 : a].strip()
                ):
                    return
            elif link.target_page > 0:
                candidates = [f for f in candidates if f.page == link.target_page or not f.page]
        elif kind in STAT or kind in ("Figure", "Table"):
            candidates = [f for f in candidates if not f.start <= a < f.end]
        if not candidates:
            return
        if kind in ("Figure", "Table") and any(c.cls == "moc:" + kind for c in candidates):
            candidates = [c for c in candidates if c.cls == "moc:" + kind]
        if link and link.target_page:
            candidates = sorted(candidates, key=lambda f: f.page != link.target_page)
        f = candidates[0]
        if kind in STAT and re.fullmatch(
            r"(?i)\s*(?:\d+(?:\.\d+)*\.?\s+)?(?:proof of|доказательство)\s*",
            text[text.rfind("\n", 0, a) + 1 : a],
        ):
            return
        emit(kind, f, a, b, 1.0 if link else score)

    # Сначала внешние ссылки. Указатель места в другой работе не создаёт местную теорему.
    protected = []
    for m in CITE.finditer(text):
        a, b = m.span()
        if ignore(a):
            continue
        protected.append((a, b))
        if (a and text[a - 1] in "∥|_∈∉") or text[max(0, a - 3) : a].rstrip().endswith(("∈", "∉")):
            continue
        first = m["first"]
        prev = first
        nums = [first]
        for sep, n in re.findall(r"([,;–—−-])\s*(\d+)", m["rest"]):
            nums.extend([n] if sep in ",;" else expand(prev, n))
            prev = n
        tail = CHAIN.match(text, b)
        if tail and not m["rest"] and not m["loc"]:
            nums.extend(expand(first, tail[1]))
            b = tail.end()
        for n in nums:
            resolve("ReferenceEntry", n, a, b)

    def external(pos):
        return any(a <= pos < b for a, b in protected)

    for m in AUTHOR.finditer(text):
        if external(m.start()) or ignore(m.start()):
            continue
        group = authors[m[1].casefold(), m[3]]
        found = {f.id: f for f, value in group if not m[2] or m[2].casefold() in value}
        if len(found) == 1:
            emit("ReferenceEntry", next(iter(found.values())), *m.span(), 0.87)

    # Сначала интерпретируем явный текст у якоря. Класс берём из слова,
    # номер из текста, страницу для разрешения совпадений из PDF.
    covered = []
    for m in REF.finditer(text):
        a, b = m.span()
        if external(a) or ignore(a):
            continue
        kind = kind_of(m)
        number = m[m.re.groups]
        covered.append((a, b))
        seq = [(number, a, b)]
        plural = re.search(
            r"(?i)(?:s\.?|ies|лемм(?:ы|ам|ах|ами)?|теорем(?:ы|ам|ах|ами)?|следстви(?:я|й|ях|ям)|предложени(?:я|й|ях|ям)|определени(?:я|й|ях|ям)|рис\.|табл\.|§)$",
            m[kind],
        )
        if plural or re.match(r"\s*[–—−-]", text[b : b + 3]):
            for _ in range(32):
                more = MORE.match(text, b)
                if not more or "\n\n" in more[0]:
                    break
                values = expand(number, more[2]) if more[1] in "–—−-" else [more[2]]
                for n in values:
                    # Для промежуточного номера основание — весь диапазон.
                    seq.append((n, more.start(2) if n == more[2] else a, more.end(2)))
                number, b = more[2], more.end()
                covered.append(more.span())
        if re.match(r"(?i)\s+(?:of|in|из)\s+\[", text[b : b + 24]):
            continue
        for num, start, end in seq:
            resolve(kind, num, start, end)
    for m in EQ.finditer(text):
        if not external(m.start()):
            resolve("Formula", m[1], *m.span(), score=0.73)
    for m in IMPL.finditer(text):
        if external(m.start()) or ignore(m.start()):
            continue
        word = m["before"] or m["after"]
        kind = next((k for k, rx in KINDS.items() if re.fullmatch(rx, word, re.I)), None)
        prior = [
            f for (k, _), group in objects.items() if k == kind for f in group if f.end <= m.start()
        ]
        if prior:
            emit(kind, max(prior, key=lambda f: f.start), *m.span(), 0.72)

    # Кликабельные номера без подписи, в том числе нестандартные сокращения.
    for page in links.values():
        for l, kind in page:
            a, b = l.start, l.end
            if ignore(a) or external(a) or any(x < b and a < y for x, y in covered):
                continue
            raw = text[a:b].strip(" \r\n\t.,:;()[]")
            if not re.fullmatch(NUM, raw, re.I):
                continue
            if kind in STAT:
                keys = [k for k in STAT if (k, raw) in objects]
                if len(keys) == 1:
                    kind = keys[0]
                elif kind not in keys or len(keys) > 1 and kind in ("Theorem", "Definition"):
                    continue
            resolve(kind, raw, a, b, link=l)
    return out

# Роль упоминания в доказательстве, этап 4

MODEL_ID = "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"
LABELS = ("use", "generalize", "compare", "mention")
PROMPTS = {
    "A": {
        "ru": (
            "В этом предложении используется указанный результат.",
            "Указанный результат обобщается.",
            "Указанный результат сравнивается.",
            "Указанный результат только упоминается.",
        ),
        "en": (
            "This sentence uses the cited result.",
            "The cited result is generalized.",
            "The cited result is compared with another result.",
            "The cited result is only mentioned.",
        ),
    },
    "B": {
        "ru": (
            "Автор применяет {ref} для доказательства.",
            "Автор получает более общий результат, чем {ref}.",
            "Автор сравнивает свой результат с {ref}.",
            "Автор упоминает {ref} без применения в доказательстве.",
        ),
        "en": (
            "The proof relies on {ref}.",
            "The author proves a generalization of {ref}.",
            "The author makes a comparison with {ref}.",
            "The author mentions {ref} without using it.",
        ),
    },
}
# Проверочные метки не поступают на вход модели.
USE = re.compile(r"(?i)\b(?:по\s+лемме|в\s+силу|by\s+lemma|using\s+theorem)\b")
GEN = re.compile(r"(?i)\b(?:обобщает|generalizes?|частн\w*\s+случа\w*)\b")
SPECIFIC = re.compile(r"(?i)\b(?:частн\w*\s+случа\w*|special case)\b")
FORWARD = re.compile(r"(?i)\b(?:generalizes?|обобщает|generalization of|обобщением)\b")
SEMANTIC_REFERS = {
    "moc:usesTheorem": "moc:refersToTheorem",
    "moc:usesDefinition": "moc:refersToDefinition",
    "moc:usesLemma": "moc:refersToStatement",
    "moc:usesResult": "moc:refersToStatement",
}


def get_model():
    pipe = models.get_pipeline("zero-shot-classification", os.getenv("M08_LOCAL_MODEL") or MODEL_ID)
    if pipe.device.type == "cpu" and str(pipe.model.dtype) == "torch.float16":
        pipe.model.float()
    return pipe


def candidates(doc, ctx, facts):
    statements = {f.id for f in ctx.facts("extract_statements").fragments}
    proves = {
        r.subj: r.obj for r in ctx.facts("extract_proofs").relations if r.pred == "moc:proves"
    }
    rows = []
    for i, r in enumerate(facts.relations):
        if r.pred not in SEMANTIC_REFERS or not 0 <= r.start < r.end <= len(doc.text):
            continue
        s = next((s for s in doc.sentences if s.start <= r.start and r.end <= s.end), None)
        lo, hi = (s.start, s.end) if s else (0, len(doc.text))
        a, b = max(r.start - 245, lo), min(r.end + 245, hi)
        clean = lambda x: " ".join(x.split())
        sentence = clean(doc.text[a:b])
        ref = clean(doc.text[r.start : r.end])
        if not ref:
            continue
        use, gen = bool(USE.search(sentence)), bool(GEN.search(sentence))
        silver = ("use" if use else "generalize") if use != gen else ""
        proved = proves.get(r.subj)
        # Не строим обобщение между доказательством и утверждением.
        # Нужны оба утверждения, определённое направление и явный маркер.
        source = None
        before = clean(doc.text[a : r.start])[-85:]
        if (
            proved in statements
            and r.obj in statements
            and proved != r.obj
            and FORWARD.search(before)
            and not SPECIFIC.search(sentence)
        ):
            source = proved
        rows.append(
            dict(
                index=i,
                doc_id=doc.doc_id,
                page=doc.page_of(r.start),
                subj=r.subj,
                obj=r.obj,
                pred=r.pred,
                start=r.start,
                end=r.end,
                sentence=sentence,
                ref=ref,
                language="ru" if doc.lang == "ru" else "en",
                silver=silver,
                source=source,
            )
        )
    return rows


def classify(rows, variant):
    """Батчи NLI. Как в zero-shot с multi_label=False, softmax по четырём логитам entailment."""
    if not rows:
        return []
    import torch

    pipe = get_model()
    idx = pipe.model.config.label2id["entailment"]
    pairs = [
        (row["sentence"], h.format(ref=row["ref"]))
        for row in rows
        for h in PROMPTS[variant][row["language"]]
    ]
    values = []
    with torch.inference_mode():
        for i in range(0, len(pairs), 16):
            p, h = zip(*pairs[i : i + 16])
            data = pipe.tokenizer(
                list(p),
                list(h),
                padding=True,
                truncation="only_first",
                max_length=512,
                return_tensors="pt",
            )
            logits = pipe.model(**data.to(pipe.device)).logits[:, idx].float().reshape(-1, 4)
            scores = logits.softmax(dim=1)
            if not torch.isfinite(scores).all().item():
                raise ValueError("Некорректные оценки NLI")
            values.extend(scores.cpu().tolist())
    out = []
    for row, v in zip(rows, values, strict=True):
        j = max(range(4), key=v.__getitem__)
        out.append(dict(row, label=LABELS[j], score=v[j], scores=dict(zip(LABELS, v))))
    return out


def decide(row, threshold):
    """Низкая уверенность оставляет связь этапа 3."""
    original = (row["subj"], row["pred"], row["obj"])
    if row["score"] < threshold:
        return original, False
    if row["label"] == "generalize":
        if row["source"]:
            return (row["source"], "moc:generalizes", row["obj"]), True
        return original, False
    if row["label"] in ("compare", "mention"):
        return (row["subj"], SEMANTIC_REFERS[row["pred"]], row["obj"]), True
    return original, True


def apply_predictions(facts, rows, threshold):
    changes = {r["index"]: r for r in rows}
    unique = {}
    for i, r in enumerate(facts.relations):
        if i in changes:
            row = changes[i]
            (s, p, o), ok = decide(row, threshold)
            if ok:
                r = replace(r, subj=s, pred=p, obj=o, method="model", confidence=row["score"])
        key = (r.subj, r.pred, r.obj)
        if key not in unique or unique[key].confidence < r.confidence:
            unique[key] = r
    return replace(facts, relations=list(unique.values()))


model_observer = None

# Зависимости и неявные ссылки, этапы 5 и 6

MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
PROPS = ("moc:generalizes", "moc:specializes", "moc:hasConsequence")
STATEMENT_KINDS = {
    "Theorem",
    "Lemma",
    "Claim",
    "Corollary",
    "Proposition",
    "Conjecture",
    "Axiom",
    "Hypothesis",
    "MathematicalStatement",
}
link_observer = None
cache = {}


def kind(s):
    return s.cls.split(":")[-1]


def statements(ctx):
    return sorted(
        (s for s in ctx.facts("extract_statements").fragments if kind(s) in STATEMENT_KINDS),
        key=lambda s: s.start,
    )


def index(ctx):
    idx = defaultdict(list)
    for s in statements(ctx):
        if s.number:
            idx[kind(s), str(s.number)].append(s)
    return idx


def lookup(m, idx):
    items = idx.get((kind_of(m), m[m.re.groups]), [])
    if len(items) == 1:
        return items[0]
    prior = [s for s in items if s.start <= m.start()]
    return prior[0] if len(prior) == 1 else None


def proof_targets(doc, ctx):
    """Если заголовок расходится с m07, показываем это в отдельной диагностике."""
    f = ctx.facts("extract_proofs")
    raw = {x.subj: x.obj for x in f.relations if x.pred == "moc:proves"}
    fixed = dict(raw)
    issues = []
    idx = index(ctx)
    for p in f.find("moc:Proof"):
        m = REF.search(doc.text, p.start, min(p.end, p.start + 95))
        if not m or not PROOF_HEAD.fullmatch(doc.text[p.start : m.start()]):
            continue
        s = lookup(m, idx)
        if not s or raw.get(p.id) != s.id:
            issues.append(
                dict(
                    doc_id=doc.doc_id,
                    proof=p.id,
                    header=m[0],
                    m07=raw.get(p.id),
                    suggested=s.id if s else None,
                )
            )
            fixed[p.id] = s.id if s else None
    return raw, fixed, issues


def conn(gap, tail):
    if re.fullmatch(
        r"(?:directly |strictly )?(?:generalizes|generalises|обобщает|is a generaliz[ae]tion of|является обобщением)",
        gap,
    ):
        return 0, False
    if re.fullmatch(
        r"(?:is (?:a )?(?:special case|speciali[sz]ation) of|является частным случаем|— частный случай)",
        gap,
    ):
        return 1, False
    if gap == "is" and re.match(r"\s+for\s+[a-zA-Z]\s*=\s*\d", tail):
        return 1, False
    if re.fullmatch(
        r"(?:follows (?:directly |immediately )?from|is (?:a )?(?:consequence|corollary) of|(?:непосредственно )?следует из|является следствием)",
        gap,
    ):
        return 2, True
    if gap in ("implies", "yields", "влечёт", "влечет", "даёт", "дает"):
        return 2, False


def clean(t):
    return " ".join(t.split())


def enrich(doc, ctx, facts):
    """Два однозначно распознанных утверждения и явное выражение между ними."""
    idx = index(ctx)
    seen = {(r.subj, r.pred, r.obj) for r in facts.relations}
    refs = list(REF.finditer(doc.text))
    for a, b in zip(refs, refs[1:]):
        if b.start() - a.end() > 70:
            continue
        left, right = lookup(a, idx), lookup(b, idx)
        if not left or not right or left.id == right.id:
            continue
        lead = doc.text[max(a.start() - 75, 0) : a.start()]
        if re.search(
            r"(?i)(?:\[[^\]]*|(?:в |из |к )?доказательство\s*|proof of\s*|выражение в\s*)$", lead
        ):
            continue
        tail = doc.text[b.end() : b.end() + 45]
        if re.match(r"(?i)\s+(?:of|in|из)\s+\[", tail):
            continue
        link = conn(clean(doc.text[a.end() : b.start()]).casefold(), tail)
        if not link:
            continue
        j, reverse = link
        if reverse:
            left, right = right, left
        triple = (left.id, PROPS[j], right.id)
        if triple in seen:
            continue
        bound = b.end()
        if j == 1 and clean(doc.text[a.end() : b.start()]).casefold() == "is":
            condition = re.match(r"\s+for\s+[a-zA-Z]\s*=\s*\d+", tail)
            if condition:
                bound += condition.end()
        facts.add(*triple, start=a.start(), end=bound, confidence=0.9)
        seen.add(triple)
    # "Proof of Theorem n. The proof follows immediately from Lemma m and Lemma k."
    for j, a in enumerate(refs[:-1]):
        if not re.search(r"(?i)\bproof of\s*$", doc.text[max(0, a.start() - 18) : a.start()]):
            continue
        outcome = lookup(a, idx)
        if not outcome:
            continue
        prev = a
        for b in refs[j + 1 : j + 5]:
            gap = clean(doc.text[prev.end() : b.start()])
            pattern = (
                r"[.:] The proof follows (?:immediately |directly )?from"
                if prev is a
                else r"(?:,|(?:, )?and)"
            )
            if not re.fullmatch(pattern, gap, re.I):
                break
            if re.match(r"(?i)\s+(?:of|in)\s+\[", doc.text[b.end() : b.end() + 20]):
                break
            reason = lookup(b, idx)
            if reason and reason.id != outcome.id:
                triple = (reason.id, PROPS[2], outcome.id)
                if triple not in seen:
                    facts.add(*triple, start=a.start(), end=b.end(), confidence=0.9)
                    seen.add(triple)
            prev = b
    return facts


def audit(doc, ctx, facts):
    raw, fixed, issues = proof_targets(doc, ctx)
    local = {paragraph_id(i) for i in range(len(doc.paragraphs))} | {
        formula_id(f.i) for f in doc.formulas
    }
    local.update(f.id for u in ctx.upstream.values() for f in u.fragments)
    st = {s.id: s.label or s.id for s in statements(ctx)}
    defs = {s.id: s.label or s.id for s in ctx.facts("extract_definitions").fragments}
    proof = {s.id: s for s in ctx.facts("extract_proofs").find("moc:Proof")}
    refs = defaultdict(list)
    dependencies = []
    invalid = []
    work = {
        r.subj: r.obj
        for r in ctx.facts("extract_bibliography").relations
        if r.pred == "moc:mentions" and not r.literal
    }
    bib = 0
    semantic = []
    for r in facts.relations:
        if r.literal or any(v not in local or ":" in v or "/" in v for v in (r.subj, r.obj)):
            invalid.append([r.subj, r.pred, r.obj])
        if r.pred in PROPS:
            if r.subj not in st or r.obj not in st or r.subj == r.obj:
                invalid.append([r.subj, r.pred, r.obj])
            semantic.append(
                [st.get(r.subj), r.pred, st.get(r.obj), clean(doc.text[r.start : r.end])]
            )
        if r.subj in proof:
            refs[r.subj].append(r.pred)
        if r.pred == "moc:citesBibliographicReference" and r.obj in work:
            bib += 1
        if not r.pred.startswith("moc:uses"):
            continue
        if r.subj not in proof or r.obj not in (defs if r.pred == "moc:usesDefinition" else st):
            invalid.append([r.subj, r.pred, r.obj])
        s = fixed.get(r.subj)
        dependencies.append(
            dict(
                doc_id=doc.doc_id,
                proof=r.subj,
                source=s,
                label=st.get(s),
                pred=r.pred,
                target=r.obj,
                used=st.get(r.obj, defs.get(r.obj)),
                m07=raw.get(r.subj),
                m07_self=raw.get(r.subj) == r.obj,
                self_link=s == r.obj,
                method=r.method,
                page=doc.page_of(r.start),
                quote=clean(doc.text[r.start : r.end]),
            )
        )
    used = {r["proof"] for r in dependencies}
    missing = [
        dict(doc_id=doc.doc_id, proof=k, page=proof[k].page, kinds=sorted(set(v)))
        for k, v in refs.items()
        if k not in used
    ]
    return dict(
        doc_id=doc.doc_id,
        local_errors=invalid,
        proofs=len(proof),
        with_refs=len(refs),
        with_uses=len(used),
        missing=missing,
        issues=issues,
        dependencies=dependencies,
        by_pred=dict(Counter(r.pred for r in facts.relations)),
        bridges=bib,
        semantic=semantic,
    )


IMPLICIT = re.compile(r"""(?ix)(?<!\w)(?:
    (?:this|that|the\s+(?:latter|former|above|preceding|previous)|(?:our|the)\s+main)\s+
    (?:result|statement|theorem|lemma|proposition|claim|corollary)
    |(?:эт(?:от|а|о|ой|ого|у|ому|им|ом)|данн(?:ый|ое|ая|ого|ой|ым)|основн(?:ой|ая|ую|ого|ом)|
    главн(?:ая|ой|ую|ый|ого)|(?:доказанн|полученн)\w*\s+выше)\s+
    (?:результат(?:а|ом|е)?|утверждени(?:е|я|и|ем)|лемм(?:а|ы|у|е|ой)|теорем(?:а|у|ы|е|ой)|следстви(?:я|е|и|ем))
    )\b(?!\s+(?:[a-z]\.)?\d)""")


def type_hint(phrase):
    for k in ("Theorem", "Lemma", "Corollary", "Proposition", "Claim"):
        if re.search(r"(?i)\b(?:" + KINDS[k] + r")$", phrase):
            return k
    return None


def implicit(doc, ctx, facts):
    all_st = statements(ctx)
    proofs = ctx.facts("extract_proofs").find("moc:Proof")
    bib = ctx.facts("extract_bibliography").find("moc:Bibliography")
    raw, fixed, _ = proof_targets(doc, ctx)
    out = []
    for m in IMPLICIT.finditer(doc.text):
        a, b = m.span()
        if any(s.start <= a < s.end for s in bib):
            continue
        if any(
            r.start < b
            and r.end > a
            and (r.pred.startswith("moc:uses") or r.pred.startswith("moc:refersTo"))
            for r in facts.relations
        ):
            continue
        if re.search(
            r"(?i)(?:чтобы сформулировать|we (?:will )?(?:state|formulate))\s*$",
            doc.text[max(0, a - 40) : a],
        ):
            continue
        p = next(
            (
                x
                for x in reversed(proofs)
                if x.start <= a < x.end and not END.search(doc.text, x.start, a)
            ),
            None,
        )
        i = next((j for j, y in enumerate(doc.paragraphs) if y.start <= a < y.end), None)
        if not p and i is None:
            continue
        paragraph = doc.text[doc.paragraphs[i].start : a] if i is not None else ""
        if re.search(
            r"(?i)\b(?:the |in the )?(?:next|following) (?:lemma|theorem|proposition)\b|следующ\w+ (?:теорем|лемм)",
            paragraph[-380:],
        ):
            continue
        if (
            p
            and i is not None
            and re.search(
                r"(?i)^(?:we now generali[sz]e|together with .{0,80}this proves)", clean(paragraph)
            )
        ):
            p = None
        subject = p.id if p else paragraph_id(i)
        hint = type_hint(m[0])
        earlier = [
            s
            for s in all_st
            if s.end <= a
            and (not hint or kind(s) == hint)
            and s.id not in (raw.get(subject), fixed.get(subject))
            and s.label
        ]
        if not earlier:
            continue
        if p and re.search(r"(?i)\b(?:доказательств\w*|proof of|we prove|докажем)\s*$", paragraph):
            continue
        opts = earlier[-6:][::-1]
        if re.search("(?i)main|основн|главн", m[0]) and len(earlier) > 6:
            opts = earlier[:2] + opts[:4]
        # Сокращаем список по явно названной цели того же типа в начале абзаца.
        anchored = set()
        if hint:
            matches = [
                m for m in REF.finditer(paragraph[-450:]) if kind_of(m) == hint
            ]
            if matches:
                nearest = matches[-1]
                close = [o for o in earlier if o.number == nearest[nearest.re.groups]]
                if len(close) == 1:
                    opts = close
                    anchored.add(close[0].id)
        if not hint and len(earlier) > 6:
            # В заключении ссылка может возвращаться к первой теореме статьи.
            first = next((o for o in earlier if kind(o) == "Theorem"), None)
            if first and first not in opts:
                opts[-1] = first
        s = next((s for s in doc.sentences if s.start <= a and s.end >= b), None)
        lo = max(0, a - 118, s.start if s else 0)
        hi = min(len(doc.text), b + 95, s.end if s else len(doc.text))
        near = clean(doc.text[max(0, a - 350) : a]).casefold()
        support = anchored | {o.id for o in opts if o.label.casefold() in near or a - o.end <= 1200}
        if re.search(r"(?i)generali[sz]e\s*$|обобщим\s*$", paragraph):
            # Выбор далёкой цели для "обобщим этот результат" требует сверки.
            support.intersection_update({earlier[-1].id})
        out.append(
            dict(
                doc_id=doc.doc_id,
                start=a,
                end=b,
                page=doc.page_of(a),
                ref=m[0],
                subj=subject,
                support=sorted(support),
                in_proof=bool(p),
                sentence=clean(doc.text[lo:hi]),
                context=clean(doc.text[max(0, lo - 90) : lo]),
                options={
                    chr(65 + j): dict(id=o.id, label=clean(o.label)[:80], kind=kind(o), page=o.page)
                    for j, o in enumerate(opts)
                },
            )
        )
    return out


def prompt(row):
    opt = "\n".join(f"{letter}: {o['label']} p.{o['page']}" for letter, o in row["options"].items())
    return (
        "Which earlier statement does '"
        + row["ref"]
        + "' refer to? Pick a letter or X for unknown.\n"
        + row["context"]
        + "\n"
        + row["sentence"]
        + "\n"
        + opt
    )


def get_qwen():
    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM

    folder = os.getenv("M08_QWEN_PATH") or MODEL
    gpu = torch.cuda.is_available()
    key = ("llm", folder, "m08", gpu)
    if key not in models._CACHE:
        tok = AutoTokenizer.from_pretrained(folder, padding_side="left", local_files_only=True)
        dtype = torch.float16 if gpu else torch.bfloat16
        model = AutoModelForCausalLM.from_pretrained(
            folder,
            local_files_only=True,
            use_safetensors=True,
            dtype=dtype,
            trust_remote_code=False,
        )
        model.to("cuda" if gpu else "cpu").eval()
        models._CACHE[key] = (tok, model)
    return models._CACHE[key]


def generate(prompts):
    import torch

    tok, model = get_qwen()
    texts = [
        tok.apply_chat_template(
            [{"role": "user", "content": p}], tokenize=False, add_generation_prompt=True
        )
        + "Answer:"
        for p in prompts
    ]
    inputs = tok(texts, padding=True, return_tensors="pt").to(model.device)
    with torch.inference_mode():
        # После фиксированного префикса нужен ровно один токен, пробелы убираются.
        logits = model(**inputs, logits_to_keep=1, use_cache=False).logits[:, -1, :].float()
        probs, ids = logits.softmax(-1).max(dim=-1)
    return [
        (v.strip(), p)
        for v, p in zip(
            tok.batch_decode(ids[:, None], skip_special_tokens=True),
            probs.cpu().tolist(),
            strict=True,
        )
    ]


def resolve(rows, facts, limit=5):
    seen = {(r.subj, r.pred, r.obj) for r in facts.relations}
    selected = rows[:limit]
    keys = [hashlib.sha256((MODEL + "\n" + prompt(r)).encode()).hexdigest() for r in selected]
    new = {k: prompt(r) for k, r in zip(keys, selected) if k not in cache}
    items = list(new.items())
    for i in range(0, len(items), 5):
        part = items[i : i + 5]
        for (k, _), ans in zip(part, generate([p for _, p in part]), strict=True):
            cache[k] = ans
    result = []
    for row, k in zip(selected, keys):
        answer, prob = cache[k]
        chosen = row["options"].get(answer)
        record = dict(row, answer=answer, first_token_p=round(prob, 6), cached=k not in new)
        if not chosen:
            record["status"] = "abstain" if answer == "X" else "invalid"
        elif chosen["id"] not in row["support"] and not re.search(
            r"(?i)main|основн|главн", row["ref"]
        ):
            record.update(status="review", label=chosen["label"], target=chosen["id"])
        else:
            cls = chosen["kind"]
            pred = "moc:" + (
                USES.get(cls, "usesResult")
                if row["in_proof"]
                else REFERS.get(cls, "refersToStatement")
            )
            edge = (row["subj"], pred, chosen["id"])
            record.update(pred=pred, target=chosen["id"], label=chosen["label"])
            if edge in seen:
                record["status"] = "duplicate"
            else:
                record["status"] = "added"
                facts.add(*edge, start=row["start"], end=row["end"], method="llm", confidence=prob)
                seen.add(edge)
        result.append(record)
    result.extend(dict(r, status="deferred") for r in rows[len(selected) :])
    return result


def resolve_implicit_refs(doc_id):
    """Разобрать неявные ссылки одной статьи без лимита, вернуть журнал без записи в граф."""
    from mathkg import base, registry

    if not re.fullmatch(r"[a-zA-Z0-9_-]+", doc_id):
        raise ValueError("Недопустимый doc_id")
    path = os.getenv("M08_BASE_DIR")
    if not path:
        raise RuntimeError("Укажи M08_BASE_DIR с файлами base")
    doc = base.read_doc(path, doc_id)
    if doc.doc_id != doc_id:
        raise ValueError("Несовпадение doc_id")

    upstream = registry.run_on_doc(doc, list(REQUIRES))
    ctx = Context(doc, {k: upstream[k] for k in REQUIRES})
    facts = enrich(doc, ctx, extract_rules(doc, ctx))
    return resolve(implicit(doc, ctx, facts), facts, None)

# Единая точка входа для mathkg

MODE = os.getenv("MATHKG_M08", "rules")
DEFAULT_STAGE = {"rules": "5", "model": "4", "llm": "6"}.get(MODE, "5")
STAGE = int(os.getenv("MATHKG_M08_STAGE", DEFAULT_STAGE))
if MODE == "model":
    PROMPT_ID = os.getenv("MATHKG_M08_PROMPT", "A")
    SCORE_THRESHOLD = float(os.getenv("MATHKG_M08_THR", "0.95"))
    if PROMPT_ID not in PROMPTS or not 0 <= SCORE_THRESHOLD <= 1:
        raise ValueError("Недопустимый вариант гипотез или порог m08.")
PREDICATES = tuple(dict.fromkeys(
    ["moc:" + name for name in (*USES.values(), *REFERS.values(), BIB, "usesResult", "refersToStatement")]
    + list(PROPS)
))


@tool(name="extract_references", module="m08", author="Карпов О. Д.",
      requires=REQUIRES, produces=PREDICATES)
def extract_references(doc: Doc, ctx: Context) -> Facts:
    """Ссылки на объекты статьи и зависимости доказательств. По умолчанию работают правила."""
    facts = extract_rules(doc, ctx)
    if MODE == "model":
        rows = classify(candidates(doc, ctx, facts), PROMPT_ID)
        if model_observer is not None:
            model_observer(doc, rows)
        facts = apply_predictions(facts, rows, SCORE_THRESHOLD)
    if STAGE in (5, 6):
        facts = enrich(doc, ctx, facts)
        decisions = resolve(implicit(doc, ctx, facts), facts) if STAGE == 6 else []
        if link_observer is not None:
            link_observer(doc.doc_id, decisions)
    return facts
