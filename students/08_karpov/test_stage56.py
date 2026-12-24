"""Искусственные примеры. Для тестов загрузка Qwen не требуется."""

import os, sys, unittest
from unittest.mock import patch
import check_local as c
from mathkg.model import Facts, Doc, Span, Context


class Links(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, MATHKG_M08_STAGE="5", MATHKG_M08="rules"):
            c.pipeline.setup(student_modules=str(c.ROOT / "modules"))
        self.m = sys.modules["student_m08_references"]

    def sample(self, line, proof=False):
        paras = ["Theorem 1. First.", "Lemma 2. Second.", line, "Theorem 4. Future."]
        text = "\n\n".join(paras)
        d = Doc("fixture", "en", text, pages=[Span(0, len(text), 1)])
        d.paragraphs = [Span(text.index(t), text.index(t) + len(t), 1) for t in paras]
        up = {k: Facts(k, "fixture") for k in self.m.REQUIRES}
        for i, k, n in [(0, "Theorem", "1"), (1, "Lemma", "2"), (3, "Theorem", "4")]:
            p = d.paragraphs[i]
            up["extract_statements"].add_fragment(
                id="s" + n,
                cls="moc:" + k,
                start=p.start,
                end=p.end,
                number=n,
                label=k + " " + n,
                page=1,
            )
        if proof:
            p = d.paragraphs[2]
            up["extract_proofs"].add_fragment(
                id="proof", cls="moc:Proof", start=p.start, end=p.end, page=1
            )
            up["extract_proofs"].add("proof", "moc:proves", "s1")
        ctx = Context(d, up)
        return d, ctx, self.m.enrich(d, ctx, self.m.extract_rules(d, ctx))

    def edges(self, line):
        d, ctx, f = self.sample(line)
        self.assertFalse(self.m.audit(d, ctx, f)["local_errors"])
        return [(r.subj, r.pred, r.obj) for r in f.relations if r.pred in self.m.PROPS]

    def test_generalizes(self):
        self.assertEqual(
            self.edges("Theorem 1 generalizes Lemma 2."), [("s1", "moc:generalizes", "s2")]
        )

    def test_specializes(self):
        self.assertEqual(
            self.edges("Теорема 1 является частным случаем леммы 2."),
            [("s1", "moc:specializes", "s2")],
        )

    def test_consequence(self):
        self.assertEqual(
            self.edges("Theorem 1 follows from Lemma 2."), [("s2", "moc:hasConsequence", "s1")]
        )

    def test_self(self):
        self.assertFalse(self.edges("Theorem 1 implies Theorem 1."))

    def test_external(self):
        self.assertFalse(self.edges("[18, Theorem 1 implies Lemma 2]."))

    def test_foreign(self):
        d, ctx, f = self.sample("See Lemma 2.")
        f.add("s1", "moc:generalizes", "mp:other/doc")
        self.assertTrue(self.m.audit(d, ctx, f)["local_errors"])

    def test_previous_only(self):
        rows = self.m.implicit(*self.sample("We use this result."))
        self.assertEqual({o["id"] for o in rows[0]["options"].values()}, {"s1", "s2"})

    def test_no_repeat(self):
        d, ctx, f = self.sample("See the previous lemma.")
        self.assertFalse(self.m.implicit(d, ctx, f))

    def test_future(self):
        self.assertFalse(
            self.m.implicit(*self.sample("The next theorem follows. This result is striking."))
        )

    def test_block_self(self):
        r = self.m.implicit(*self.sample("Proof. By this result we get x.", True))[0]
        self.assertEqual([o["id"] for o in r["options"].values()], ["s2"])

    def test_bad_output(self):
        d, ctx, f = self.sample("By this lemma we get x.")
        rows = self.m.implicit(d, ctx, f)
        with patch.object(self.m, "generate", lambda ps: [("A or B", 0.99)]):
            self.assertEqual(self.m.resolve(rows, f)[0]["status"], "invalid")
            self.assertFalse(f.relations)

    def test_abstain(self):
        d, ctx, f = self.sample("By this lemma we get x.")
        with patch.object(self.m, "generate", lambda ps: [("X", 0.9)]):
            self.assertEqual(self.m.resolve(self.m.implicit(d, ctx, f), f)[0]["status"], "abstain")
            self.assertFalse(f.relations)

    def test_limit_cache(self):
        d, ctx, f = self.sample("Proof. " + "This lemma is used. " * 7, True)
        rows = self.m.implicit(d, ctx, f)
        with patch.object(
            self.m, "generate", side_effect=lambda ps: [("A", 0.88)] * len(ps)
        ) as gen:
            r = self.m.resolve(rows, f)
            self.assertEqual(sum(x["status"] == "deferred" for x in r), 2)
            self.assertEqual(len(f.relations), 1)
            self.assertEqual((f.relations[0].method, f.relations[0].pred), ("llm", "moc:usesLemma"))
            self.assertTrue(all(x["cached"] for x in self.m.resolve(rows[:5], f)))
            r = self.m.resolve(rows, f, None)
            self.assertFalse(any(x["status"] == "deferred" for x in r))
            self.assertTrue(all(len(x.args[0]) <= 5 for x in gen.call_args_list))

    def test_query_id(self):
        with self.assertRaises(ValueError):
            self.m.resolve_implicit_refs("../file")
