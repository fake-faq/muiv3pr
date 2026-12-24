"""Проверки на графе текущего запуска. Нейросеть и сеть здесь не нужны."""

import unittest
from query_tools import q08_dependencies as h

GRAPH = None


class SearchCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if GRAPH is None:
            from run910 import choose_graph

            cls.g = h.graph_data(choose_graph())
        else:
            cls.g = GRAPH

    def test_graph(self):
        self.assertEqual(len({x["doc"] for x in self.g["items"].values()}), 10)
        self.assertTrue(self.g["flags"])

    def test_only_texts(self):
        for k in h.corpus(self.g):
            self.assertTrue(self.g["items"][k]["text"].strip())
            self.assertIn(k.split("/")[1].split("-")[0], ["p", "st", "def", "prf"])

    def test_paragraphs(self):
        for k in h.corpus(self.g):
            if self.g["items"][k]["kind"] == "Paragraph":
                self.assertTrue(self.g["refs"][k])

    def test_targets(self):
        for a, lst in self.g["refs"].items():
            for r, b in lst:
                self.assertEqual(self.g["items"][a]["doc"], self.g["items"][b]["doc"])

    def test_lemma(self):
        c = h.card(self.g, "K08_01/st-0003")
        lemma = next(x for x in c["root"]["proofs"][0]["uses"] if x["rel"] == "usesLemma")
        self.assertEqual(lemma["label"], "Лемма 2")
        self.assertEqual(lemma["proofs"][0]["page"], 7)
        next_level = lemma["proofs"][0]["uses"][0]
        self.assertEqual(next_level["label"], "Теорема 1")
        self.assertFalse(next_level.get("proofs"))

    def test_proof(self):
        self.assertEqual(h.card(self.g, "K08_01/prf-0004")["root"]["label"], "Теорема 2")

    def test_review(self):
        for key, row in self.g["flags"].items():
            if row["flag"] == "ok":
                continue
            pid, target = key.split("|")
            node = h.card(self.g, pid)["root"]
            for p in node["proofs"]:
                for dep in p["uses"]:
                    if p["key"] == pid and dep["key"] == target:
                        self.assertFalse(dep.get("proofs"))

    def test_cycle(self):
        k = "K08_01/st-0003"
        p = "K08_01/prf-0004"
        g = dict(self.g, refs={p: [("usesLemma", k)]}, flags={p + "|" + k: {"flag": "ok"}})
        self.assertTrue(h.card(g, k)["root"]["proofs"][0]["uses"][0]["cycle"])

    def test_ranked(self):
        class Index:
            ntotal = 3

            def search(self, *args):
                return [[0.9, 0.8, 0.7]], [[0, 1, 2]]

        rows = [
            {"key": k, "start": 0, "end": 2} for k in ["K08_01/st-0003"] * 2 + ["K08_01/prf-0004"]
        ]
        self.assertEqual(len(h.ranked(rows, Index(), None, self.g)[0]), 2)
        self.assertEqual(
            h.ranked(rows, Index(), None, self.g, 1, "refs")[0][0]["key"], "K08_01/prf-0004"
        )
        self.assertFalse(h.ranked(rows, Index(), None, self.g, 1, "all", "K08_03")[0])

    def test_control(self):
        from run910 import controls

        local, group = controls()
        self.assertEqual(len(local), 5)
        self.assertEqual(len(group), 5)
        for q in local:
            self.assertIn(q["quote"], self.g["items"][q["key"]]["text"])
