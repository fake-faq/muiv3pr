"""Локальные тесты RDF на маленьком искусственном графе."""

import os, sys, unittest, tempfile
from pathlib import Path
from unittest.mock import patch
import check_local as c
from mathkg import pipeline, registry
from mathkg.to_rdf import NS
from mathkg.common import MP


class GraphCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pipeline.setup(
            student_modules=str(c.ROOT / "modules"), query_tools=str(c.ROOT / "query_tools")
        )
        cls.q = sys.modules["qt_q08_dependencies"]
        cls.path = tempfile.TemporaryDirectory()
        path = Path(cls.path.name) / "sample.nt"
        cls.env = patch.dict(os.environ, KG_GRAPH_PATH=str(path))
        cls.env.start()
        moc = NS["moc"]
        lines = []
        for name in ["A", "B"]:
            doc = MP + "doc/" + name
            for key, prop, obj in [
                ("p", NS["rdf"] + "type", moc + "Proof"),
                ("p", moc + "segmentOf", doc),
                ("p", moc + "proves", doc + "/x"),
                ("y", NS["rdf"] + "type", moc + "Lemma"),
                ("y", moc + "segmentOf", doc),
            ]:
                lines.append(f"<{doc}/{key}> <{prop}> <{obj}> .")
            if name == "A":
                lines.extend([f"<{doc}/p> <{moc}usesLemma> <{doc}/y> ."] * 2)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.path.cleanup()

    def test_registered(self):
        self.assertEqual(registry.REGISTRY["statement_dependency_graph"].kind, "query")

    def test_no_cross_doc(self):
        self.assertEqual(self.q.statement_dependency_graph("B"), [])

    def test_unknown(self):
        self.assertEqual(self.q.statement_dependency_graph("C"), [])

    def test_distinct(self):
        rows = self.q.statement_dependency_graph("A")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["y"], MP + "doc/A/y")
        self.assertEqual(rows[0]["xLabel"], "")

    def test_unsafe_id(self):
        for v in ["", "A B", "../A", "doc#1", "<A>", None]:
            with self.assertRaises(ValueError):
                self.q.statement_dependency_graph(v)

    def test_unused(self):
        rows = self.q.select(self.q.queries({"moc:usesLemma"})["unused"])
        self.assertEqual([r["doc"] for r in rows], [MP + "doc/B"])

    def test_counts(self):
        rows = self.q.select(self.q.queries({"moc:usesLemma"})["proofs"])
        self.assertEqual([(r["total"], r["used"]) for r in rows], [("1", "1"), ("1", "0")])

    def test_source(self):
        self.assertIn(self.q.GRAPH, self.q.dependency_query("K08_01"))


if __name__ == "__main__":
    unittest.main()
