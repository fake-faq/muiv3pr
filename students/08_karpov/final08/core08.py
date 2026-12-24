"""Локальный агент варианта 08. В ответ попадают только данные инструментов."""

import sys, os, re, json, tempfile, hashlib
from pathlib import Path
from functools import lru_cache

HERE = Path(__file__).resolve().parent
STUDENT = HERE.parent
ROOT = STUDENT.parents[1]
sys.path[:0] = [str(ROOT), str(STUDENT)]
os.environ.update(
    HF_HUB_OFFLINE="1",
    TRANSFORMERS_OFFLINE="1",
    HF_HUB_DISABLE_TELEMETRY="1",
    MATHKG_M01="rules",
    MATHKG_M08_STAGE="5",
    MATHKG_M08="rules",
    TOKENIZERS_PARALLELISM="false",
)
import check_local as c
from mathkg import base, registry, pipeline, to_rdf
from query_tools import q08_dependencies as h

WORK = h.WORK
save, get = h.save, h.get
EXAMPLES = [
    "На какие результаты опирается доказательство теоремы 2 в K08_01?",
    "Какие леммы в K08_08 не используются в доказательствах?",
    "Где используется формула (9) в K08_01?",
    "Какие утверждения в K08_01 ссылаются на работу [1]?",
    "Какая теорема в K08_08 является частным случаем другой?",
    "Какая теорема обобщает более раннюю теорему?",
    "Найди упоминание определителя Фредгольма и Карлемана в K08_09.",
]
OFFICIAL = [
    "На какие утверждения опирается доказательство основной теоремы статьи S0007?",
    "Какие леммы статьи S0001 нигде не используются?",
    "Где в статье S0004 используется формула (2.3)?",
    "Какие утверждения статьи S0002 ссылаются на работу Tanaka и Sugeno?",
    "Какая теорема статьи обобщает результат, доказанный в ней же раньше?",
]
ACTIONS = ["dependencies", "unused", "formula", "citation", "relations", "search"]
LABELS = [
    "зависимости доказательства",
    "леммы без использования",
    "формулы",
    "цитирование",
    "связи утверждений",
    "поиск по смыслу",
]


def short(s):
    return s.rsplit("/", 1)[-1]


def normal(s):
    return " ".join(s.casefold().replace("ё", "е").split())


def ids(q):
    return list(
        dict.fromkeys(
            x.upper() for x in re.findall(r"(?<!\w)(?:[KК]08[_-]\d+|S\d{3,})(?!\w)", q, re.I)
        )
    )


def rule(q):
    for i, pat in [
        (1, r"не (?:использ|примен|упомина)|нигде|неиспольз|unused|без (?:входящ|ссыл)|не ссыла"),
        (2, r"формул|equation|неравенств.*\(\d"),
        (3, r"\[\d+\]|работ[уыае]|цитир|библиограф|литератур|cited|reference\s+\d"),
        (4, r"обобщ|частн\w* случа|следстви\w* из|generaliz|special case"),
        (
            0,
            r"опира|завис|использ|нужн\w* лемм|основан|выводит|depend|доказательств|доказан|доказать|proof of",
        ),
        (5, r"найди|поиск|поищи|search|найт[иь]"),
    ]:
        if re.search(pat, normal(q)):
            return i
    return None


class Agent:
    def __init__(self):
        self.idx = h.latest()
        if not self.idx:
            raise FileNotFoundError("Нужны завершённые этапы 9–10.")
        self.s = get(self.idx / "done.json")
        self.source = WORK / self.s["source"]
        if h.digest(self.source / "graph.nt") != self.s["graph_sha256"]:
            raise ValueError("Граф не соответствует индексу.")
        self.g = get(self.idx / "catalog.json")
        self.items = self.g["items"]
        self.docs = sorted({x["doc"] for x in self.items.values()})
        self.base = c.corpus()
        self.facts = self.source / "facts"
        os.environ.update(KG_GRAPH_PATH=str(self.source / "graph.nt"), M08_BASE_DIR=str(self.base))
        pipeline.setup(str(ROOT / "modules"), str(ROOT / "query_tools"))
        self.q = sys.modules["qt_q08_dependencies"]
        self.tools = {x["function"]["name"]: x for x in registry.agent_tools(self.doc)}
        self.nn = None
        self.error = ""
        self.cache = {}
        self.log = []

    def call(self, name, **kwargs):
        self.log.append(name)
        return self.tools[name]["callable"](**kwargs)

    def validate(self, d):
        if d not in self.docs:
            raise ValueError("Нет такой статьи в локальном корпусе.")

    @lru_cache(maxsize=10)
    def doc(self, d):
        self.validate(d)
        return base.read_doc(str(self.base), d)

    @lru_cache(maxsize=10)
    def rels(self, d):
        self.validate(d)
        return get(self.facts / "extract_references" / (d + ".json"))["relations"]

    def route(self, questions):
        if self.nn is False:
            return [None] * len(questions)
        try:
            import torch

            # На этапе 6 скачана конкретная ревизия. В кэше может не быть refs/main.
            if not os.getenv("M08_QWEN_PATH"):
                from huggingface_hub import hf_hub_download

                try:
                    weights = hf_hub_download(
                        "Qwen/Qwen2.5-1.5B-Instruct",
                        "model.safetensors",
                        revision="989aa7980e4cf806f80c7fef2b1adb7bc71aa306",
                        local_files_only=True,
                        token=False,
                    )
                    os.environ["M08_QWEN_PATH"] = str(Path(weights).parent)
                except FileNotFoundError:
                    pass
            tok, model = sys.modules["student_m08_references"].get_qwen()
            inst = """Classify a Russian question. Choose ONE letter.
A statements or lemmas used to prove a result, proof dependencies
B lemmas which are not used in proofs
C uses of a numbered formula or equation
D references to an author or bibliography item [N]
E generalization, special case or corollary
F find passages on a topic, other
Question: """
            prompts = [
                tok.apply_chat_template(
                    [dict(role="user", content=inst + q)],
                    tokenize=False,
                    add_generation_prompt=True,
                )
                + "Answer:"
                for q in questions
            ]
            keys = [tok.encode(x, add_special_tokens=False)[0] for x in "ABCDEF"]
            choices = []
            for i in range(0, len(prompts), 4):
                data = tok(prompts[i : i + 4], padding=True, return_tensors="pt").to(model.device)
                with torch.inference_mode():
                    logits = (
                        model(**data, logits_to_keep=1, use_cache=False).logits[:, -1, keys].float()
                    )
                    choices.extend(logits.argmax(-1).cpu().tolist())
            self.nn = True
            return choices
        except (ImportError, RuntimeError, ValueError, OSError) as exc:
            self.nn = False
            self.error = type(exc).__name__
            return [None] * len(questions)

    def quote(self, d, start, end, method, module="m08", label="", tag=""):
        doc = self.doc(d)
        if not 0 <= start < end <= len(doc.text):
            raise ValueError("Некорректные границы основания")
        a = max(0, start - 61)
        b = min(len(doc.text), end + 80)
        return dict(
            doc=d,
            page=doc.page_of(start),
            quote=doc.text[start:end],
            left=doc.text[a:start],
            right=doc.text[end:b],
            start=start,
            end=end,
            method=method,
            module=module,
            label=label,
            tag=tag,
            arxiv=next(x["arxiv"] for x in self.items.values() if x["doc"] == d),
        )

    def fact(self, d, r, label, tag=""):
        return self.quote(d, r["start"], r["end"], r["method"], label=label, tag=tag or r["pred"])

    def dependencies(self, d):
        rows = self.call("statement_dependency_graph", doc_id=d)
        keys = {
            (short(x["proof"]), short(x["x"]), short(x["y"]), "moc:" + x["rel"].split("#")[-1])
            for x in rows
        }
        return keys

    def answer(self, question, choice="auto", memory=""):
        q = question.strip()
        if len(q) > 600 or not q:
            raise ValueError("Введите вопрос длиной от 1 до 600 символов.")
        self.log = []
        ds = [x.replace("К", "K").replace("-", "_") for x in ids(q)]
        d = ds[0] if ds else memory
        a = dict(question=q, doc=d, tools=[], sources=[], plan="", mode="", status="ok", text="")

        def done(text, status="ok"):
            a.update(text=text, status=status, tools=list(dict.fromkeys(self.log)))
            return a

        if len(ds) > 1:
            return done("Укажи одну статью для проверки.", "clarify")
        if d and d not in self.docs:
            return done(
                "Статьи "
                + d
                + " нет среди 10 локальных PDF. Для проверки нужен соответствующий исходный документ.",
                "missing",
            )
        if choice == "auto":
            choice = self.cache[q] if q in self.cache else self.route([q])[0]
        intent = rule(q)
        if intent is None:
            intent = choice if choice is not None and (d or choice == 4) else 5
        a["plan"] = ACTIONS[intent]
        a["mode"] = "Qwen → " + LABELS[choice] if choice is not None else "Правила"
        if choice is not None and choice != intent:
            a["mode"] += " · уточнено по тексту"
        if intent in (0, 1, 2, 3) and not d:
            return done(
                "Укажи код статьи, например K08_01. Номера в разных статьях совпадают.", "clarify"
            )
        t = normal(q)
        ev = a["sources"]
        if intent == 0:
            keys = self.dependencies(d)
            pattern = r"(теорем\w*|лемм\w*|theorem|lemma|предложени\w*|proposition|следстви\w*|corollary|утверждени\w*)\s*№?\s*([a-z]\.\d+|\d+(?:\.\d+)*[a-z]?)\b"
            m = re.search(pattern, t)
            focus = None
            if m:
                typ = next(
                    (
                        v
                        for k, v in [
                            ("теор", "Theorem"),
                            ("theo", "Theorem"),
                            ("лем", "Lemma"),
                            ("lem", "Lemma"),
                            ("пред", "Proposition"),
                            ("prop", "Proposition"),
                            ("след", "Corollary"),
                            ("coro", "Corollary"),
                        ]
                        if m[1].startswith(k)
                    ),
                    None,
                )
                cand = [
                    x
                    for x in self.items.values()
                    if x["doc"] == d
                    and x["fid"].startswith("st-")
                    and (not typ or x["kind"] == typ)
                    and re.search(r"(?:^|\s)" + re.escape(m[2]) + r"$", normal(x["label"]))
                ]
                if len(cand) != 1:
                    return done(
                        "Не удалось однозначно определить утверждение по типу и номеру в "
                        + d
                        + ".",
                        "clarify",
                    )
                focus = cand[0]["fid"]
            elif "основн" in t or "main theorem" in t:
                return done(
                    "В графе нет явной пометки основной теоремы. Уточни номер теоремы.", "clarify"
                )
            lines = []
            for r in self.rels(d):
                if not r["pred"].startswith("moc:uses"):
                    continue
                pid, b = r["subj"], r["obj"]
                origin = self.g["owner"].get(d + "/" + pid, "")
                if not origin or (focus and short(origin) != focus):
                    continue
                if (pid, short(origin), b, r["pred"]) not in keys:
                    continue
                obj = d + "/" + b
                flag = self.g["flags"].get(d + "/" + pid + "|" + obj, {}).get("flag")
                link = self.items[origin]["label"] + " → " + self.items[obj]["label"]
                if flag != "ok" or obj == origin:
                    link = "Проверить по PDF · " + link
                lines.append(link)
                ev.append(self.fact(d, r, link, "m07 proves · " + r["pred"]))
            if not lines:
                return done(
                    "Для этого запроса граф не содержит распознанных зависимостей. Это не доказывает их отсутствие.",
                    "empty",
                )
            return done(
                "\n".join(dict.fromkeys(lines)),
                "review" if any(x.startswith("Проверить") for x in lines) else "ok",
            )
        if intent == 1:
            self.dependencies(d)
            self.log.append("SPARQL · FILTER NOT EXISTS usesLemma")
            rows = self.q.select(
                self.q.queries(get(self.source / "summary.json")["props"])["unused"]
            )
            labels = []
            fragments = {
                v["id"]: v
                for v in get(self.facts / "extract_statements" / (d + ".json"))["fragments"]
            }
            for row in rows:
                if short(row["doc"]) != d:
                    continue
                f = fragments[short(row["lemma"])]
                labels.append(f["label"])
                ev.append(
                    self.quote(
                        d,
                        f["start"],
                        min(f["end"], f["start"] + 75),
                        f["method"],
                        "m03",
                        f["label"],
                        "нет входящей usesLemma",
                    )
                )
            return done(
                "В распознанных доказательствах нет ссылок usesLemma на следующие леммы — "
                + ", ".join(labels)
                + ". В тексте могут быть пропущенные упоминания."
                if labels
                else "Лемм без входящей связи usesLemma не найдено.",
                "ok" if labels else "empty",
            )
        if intent in (2, 3, 4):
            pred = {
                2: ["refersToFormula"],
                3: ["citesBibliographicReference"],
                4: ["specializes"]
                if re.search("частн|special case", t)
                else ["hasConsequence"]
                if "следств" in t
                else ["generalizes"],
            }[intent]
            term = re.search(
                r"\(\s*([a-z]?\.?\d+(?:\.\d+)*[a-z]?)\s*\)|(?:формул\w*|equation)\s*№?\s*([a-z]?\.?\d+(?:\.\d+)*[a-z]?)",
                t,
            )
            if intent == 2 and not term:
                return done("Укажи номер формулы в скобках, например (9).", "clarify")
            num = re.search(r"\[(\d+)\]", t)
            authors = (
                re.findall(
                    r"[A-ZА-ЯЁ][A-Za-zА-Яа-яЁё-]{2,}",
                    re.split(r"работ\w*\s+|автор\w*\s+|стать[юи]\s+", q, flags=re.I)[-1],
                )
                if not num
                else []
            )
            if intent == 3 and not (num or authors):
                return done(
                    "Укажи номер работы в квадратных скобках или фамилию автора после слова «работу».",
                    "clarify",
                )
            self.log.append("SPARQL · moc:" + pred[0])
            rows = self.q.select(self.q.query("?a moc:" + pred[0] + " ?b .", "?a ?b"))
            found = {
                ("/".join(x["a"].split("/")[-2:]), "/".join(x["b"].split("/")[-2:])) for x in rows
            }
            lines = []
            for doc in [d] if d else self.docs:
                for r in self.rels(doc):
                    if r["pred"] != "moc:" + pred[0]:
                        continue
                    src = doc + "/" + r["subj"]
                    dst = doc + "/" + r["obj"]
                    if (src, dst) not in found:
                        continue
                    target = self.items[dst]
                    if intent == 2 and normal(target["label"]).split()[-1] != (term[1] or term[2]):
                        continue
                    if intent == 3:
                        if num and not re.fullmatch("ref-0*" + num[1], r["obj"]):
                            continue
                        if authors and not all(
                            normal(x) in normal(target["text"]) for x in authors
                        ):
                            continue
                    owner = self.g["owner"].get(src, src)
                    label = self.items[owner]["label"]
                    if (
                        intent == 3
                        and re.search("утверждени|теорем|лемм", t)
                        and not short(owner).startswith("st-")
                    ):
                        continue
                    if src != owner:
                        label = "Доказательство · " + label
                    if label == "Абзац":
                        label += " " + r["subj"] + " (связь с утверждением не установлена)"
                    connector = {
                        "specializes": " — частный случай ",
                        "generalizes": " обобщает ",
                        "hasConsequence": " → следствие ",
                    }.get(pred[0], " → ")
                    line = doc + " · " + label + connector + target["label"]
                    if intent == 3:
                        line += " · " + target["text"][:92]
                    ev.append(self.fact(doc, r, line))
                    lines.append(line + " · с. " + str(ev[-1]["page"]))
            if not lines:
                return done(
                    "В проверенном графе нет подходящих связей moc:"
                    + pred[0]
                    + "."
                    + (
                        " Связь specializes означает частный случай. Она не засчитана как явное обобщение."
                        if pred == ["generalizes"]
                        else ""
                    ),
                    "empty",
                )
            return done("\n".join(dict.fromkeys(lines)))
        hits = self.call("search_m08", query=q, limit=3, scope="refs", doc_id=d)
        for hit in hits:
            doc = hit["doc"]
            key = hit["key"]
            # Проверка цитаты по исходному тексту с учётом переносов.
            text = self.doc(doc).text
            pattern = r"\s+".join(re.escape(x) for x in hit["passage"][:135].split())
            # Та же строка в другом разделе сама по себе не подтверждает источник.
            item = self.items[key]
            if item["kind"] == "Paragraph":
                par = self.doc(doc).paragraphs[int(short(key)[2:]) - 1]
                a0, b0 = par.start, par.end
            else:
                f = next(
                    z
                    for z in get(self.facts / "extract_proofs" / (doc + ".json"))["fragments"]
                    if z["id"] == short(key)
                )
                a0, b0 = f["start"], f["end"]
            match = re.compile(pattern).search(text, a0, b0)
            if match:
                ev.append(
                    self.quote(
                        doc,
                        match.start(),
                        match.end(),
                        "E5 + FAISS",
                        "поиск",
                        key + " · " + str(hit["score"]),
                        "кандидат",
                    )
                )
        return done(
            "Ближайшие фрагменты с распознанными ссылками. Проверь их содержание по цитатам."
            if ev
            else "Не удалось сверить фрагменты с исходным текстом.",
            "candidates" if ev else "empty",
        )
