"""Искусственные тесты логики m08. Ответы нейросети подставляются только в этих тестах."""

import os, sys, unittest
from unittest.mock import patch
import check_local as c
from test_rules import extract_sample


class TestStage04(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, MATHKG_M08="model", MATHKG_M08_THR="0.8"):
            c.pipeline.setup(student_modules=str(c.ROOT / "modules"))
        self.m = sys.modules["student_m08_references"]

    def tearDown(self):
        with patch.dict(os.environ, MATHKG_M08="rules"):
            c.pipeline.setup(student_modules=str(c.ROOT / "modules"))

    def get(self, label, score, body):
        def fake(rows, variant):
            return [dict(row, label=label, score=score) for row in rows]

        with patch.object(self.m, "classify", fake):
            return extract_sample(body)

    def test_compare(self):
        self.assertEqual(
            self.get("compare", 0.9, "Proof. Compare with Lemma 3."), [("refersToStatement", "l3")]
        )

    def test_mention(self):
        self.assertEqual(
            self.get("mention", 0.8, "Proof. Definition 5 is discussed later."),
            [("refersToDefinition", "d")],
        )

    def test_uncertain(self):
        self.assertEqual(self.get("compare", 0.55, "Proof. By Lemma 1."), [("usesLemma", "l1")])

    def test_generalizes(self):
        self.assertEqual(
            self.get("generalize", 0.9, "Proof. This result generalizes Lemma 2."),
            [("generalizes", "l2")],
        )

    def test_special_case(self):
        self.assertEqual(
            self.get("generalize", 0.9, "Proof. This is a special case of Lemma 2."),
            [("usesLemma", "l2")],
        )

    def test_no_generalizing_definition(self):
        self.assertEqual(
            self.get("generalize", 0.9, "Proof. This generalizes Definition 5."),
            [("usesDefinition", "d")],
        )

    def test_not_proof(self):
        self.assertEqual(self.get("use", 0.91, "See Theorem 4.1."), [("refersToTheorem", "t")])

    def test_method_and_source(self):
        from mathkg.model import Facts

        facts = Facts("extract_references", "demo")
        facts.add("proof", "moc:usesLemma", "lemma", start=1, end=10)
        row = dict(
            index=0,
            subj="proof",
            pred="moc:usesLemma",
            obj="lemma",
            source="theorem",
            label="generalize",
            score=0.94,
        )
        out = self.m.apply_predictions(facts, [row], 0.8).relations[0]
        self.assertEqual(
            (out.subj, out.obj, out.method, out.confidence, out.start),
            ("theorem", "lemma", "model", 0.94, 1),
        )
        self.assertEqual(facts.relations[0].method, "rule")


if __name__ == "__main__":
    unittest.main()
