"""Искусственные примеры для правил. В статистику статей они не входят."""

from pathlib import Path
import unittest
from mathkg import pipeline, registry
from mathkg.model import Doc, Span, Facts, Context, Link, Formula

MODULES = Path(__file__).resolve().parents[2] / "modules"


def extract_sample(body, anchors=(), eq_page=1, author=False):
    """Фрагменты и ссылки-образцы задаются явно. Модули 2–7 не тестируются здесь."""
    start = "Lemma 1. A.\n\nLemma 2. B.\n\nLemma 3. C.\n\nLemma 4. D.\n\nTheorem 4.1. E.\n\nDefinition 5. F.\n\nSection 2.\n\nFigure 1. Trees.\n\nTable 1. Nodes.\n\nX = 0 (3)\n\n"
    end = "\n\nReferences\n\n" + "\n\n".join(f"[{i}] Ref {i}." for i in range(1, 9))
    text = start + body + end
    d = Doc("fixture", "en", text, pages=[Span(0, len(text), 1)])
    k = 0
    for part in text.split("\n\n"):
        d.paragraphs.append(Span(k, k + len(part), 1))
        k += len(part) + 2
    for needle, target, page in anchors:
        a = text.index(needle, len(start))
        d.links.append(Link(a, a + len(needle), 1, target, page))
    spec = registry.REGISTRY["extract_references"]
    up = {name: Facts(name, d.doc_id) for name in spec.requires}

    def add(tool, id, cls, num, txt):
        a = text.index(txt)
        up["extract_" + tool].add_fragment(
            id=id, cls="moc:" + cls, number=num, start=a, end=a + len(txt), page=1
        )

    for i in range(1, 5):
        add("statements", f"l{i}", "Lemma", str(i), f"Lemma {i}.")
    add("statements", "t", "Theorem", "4.1", "Theorem 4.1.")
    add("definitions", "d", "Definition", "5", "Definition 5.")
    add("structure", "sec", "Section", "2", "Section 2.")
    add("structure", "fig", "Caption", None, "Figure 1. Trees.")
    add("structure", "tab", "Table", "1", "Table 1. Nodes.")
    for i in range(1, 9):
        add("bibliography", f"b{i}", "ReferenceEntry", str(i), f"Ref {i}.")
    if author:
        up["extract_bibliography"].add(
            "b2", "moc:hasLabel", "Tanaka and Sugeno (1992)", literal=True
        )
    add("bibliography", "bib", "Bibliography", None, end)
    if body.startswith(("Proof", "Доказательство")):
        add("proofs", "proof", "Proof", None, body)
        up["extract_proofs"].add("proof", "moc:proves", "t")
    a = text.index("X = 0")
    d.formulas.append(Formula(0, a, a + 9, eq_page, [0, 0, 20, 20], "X = 0 (3)", "3"))
    result = spec.func(d, Context(d, up))
    assert not result.fragments
    assert all(0 <= r.start < r.end <= len(text) for r in result.relations)
    return [(r.pred[4:], r.obj) for r in result.relations if r.start >= len(start)]


class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pipeline.setup(student_modules=str(MODULES))
        assert registry.REGISTRY["extract_references"].author.startswith("Карпов")

    def test_self(self):
        self.assertEqual(
            extract_sample("Proof of Theorem 4.1. By Lemma 3 we get Theorem 4.1."),
            [("usesLemma", "l3")],
        )

    def test_lists(self):
        self.assertCountEqual(
            extract_sample("Доказательство. По леммам 1, 2 и 4."),
            [("usesLemma", "l" + k) for k in "124"],
        )

    def test_range(self):
        self.assertCountEqual(
            extract_sample("Proof. Lemmas 2–4."), [("usesLemma", "l" + k) for k in "234"]
        )

    def test_external(self):
        self.assertEqual(
            extract_sample("See [3, Theorem 4.1]."), [("citesBibliographicReference", "b3")]
        )

    def test_crossrefs(self):
        self.assertCountEqual(
            extract_sample("See [3, 5–7] and [1]–[3]."),
            [("citesBibliographicReference", "b" + k) for k in "123567"],
        )

    def test_implicit(self):
        for phrase in ("the previous lemma", "the above lemma", "предыдущей леммы", "леммы выше"):
            self.assertEqual(extract_sample("Proof. " + phrase + "."), [("usesLemma", "l4")])

    def test_year(self):
        self.assertEqual(
            extract_sample("By Tanaka and Sugeno (1992).", author=True),
            [("citesBibliographicReference", "b2")],
        )

    def test_visual(self):
        self.assertCountEqual(
            extract_sample("См. рис. 1 и табл. 1, §2."),
            [("refersToFigure", "fig"), ("refersToTable", "tab"), ("refersToSection", "sec")],
        )

    def test_equation(self):
        self.assertEqual(extract_sample("See (3)."), [("refersToFormula", "f-0001")])
        self.assertEqual(extract_sample("See (3).", eq_page=2), [])
        self.assertEqual(extract_sample("(3) Third item."), [])
        self.assertEqual(
            extract_sample("See (3).", [("(3)", "equation.3", 2)], 2),
            [("refersToFormula", "f-0001")],
        )

    def test_anchor(self):
        self.assertEqual(
            extract_sample("Proof. See 3 here.", [("3", "lemma.3", 1)]), [("usesLemma", "l3")]
        )

    def test_foreign_range(self):
        self.assertEqual(
            extract_sample("По леммам 2–4 из [5]."), [("citesBibliographicReference", "b5")]
        )

    def test_duplicates(self):
        self.assertEqual(
            extract_sample("Proof. By Lemma 1 and again Lemma 1."), [("usesLemma", "l1")]
        )

    def test_end(self):
        self.assertCountEqual(
            extract_sample("Proof. By Lemma 2. □\n\nSee Theorem 4.1."),
            [("usesLemma", "l2"), ("refersToTheorem", "t")],
        )

    def test_unknown(self):
        self.assertFalse(extract_sample("By Lemma 404, see [99]."))

    def test_definition(self):
        self.assertEqual(
            extract_sample("Доказательство. В силу определения 5."), [("usesDefinition", "d")]
        )

    def test_no_citation(self):
        self.assertFalse(extract_sample("Let k ∈ [1, 2]."))


if __name__ == "__main__":
    unittest.main()
