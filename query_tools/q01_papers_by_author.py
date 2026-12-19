"""Инструмент запросов к графу для варианта 1 (m01): статьи автора и его соавторы.

Подключение:
    pipeline.setup(student_modules=KG + '/modules', query_tools=KG + '/query_tools')

Источник графа (проверяется по порядку):
1. Пользовательский бэкенд, переданный через set_sparql_backend(fn);
2. Файл N-Triples из переменной окружения KG_GRAPH_PATH (pyoxigraph, при отсутствии — rdflib);
3. Внешний SPARQL-эндпоинт (например, GraphDB) из KG_SPARQL_ENDPOINT (опц. KG_SPARQL_USER / KG_SPARQL_PASSWORD).
"""
from __future__ import annotations

import base64
import json
import os
import urllib.parse
import urllib.request
from typing import Callable, Dict, List, Optional

from mathkg.registry import query_tool

PAPERS_BY_AUTHOR = """PREFIX scilibreco: <https://scilib.ai/ontology/scilibreco#>
SELECT ?doc ?title ?year (GROUP_CONCAT(DISTINCT ?coName; separator="; ") AS ?coauthors)
WHERE {
  ?author a scilibreco:Author ;
          scilibreco:hasName ?name .
  FILTER(CONTAINS(LCASE(STR(?name)), __QUERY_NAME__))
  ?doc scilibreco:hasAuthor ?author .
  OPTIONAL { ?doc scilibreco:hasTitle ?title }
  OPTIONAL { ?doc scilibreco:hasPublicationYear ?year }
  OPTIONAL { ?doc scilibreco:hasAuthor ?co .
             FILTER(?co != ?author)
             ?co scilibreco:hasName ?coName }
}
GROUP BY ?doc ?title ?year
ORDER BY DESC(?year)
LIMIT __LIMIT__
"""

_BACKEND: Optional[Callable[[str], List[Dict[str, str]]]] = None
_CACHED_GRAPH_PATH: Optional[str] = None
_CACHED_STORE = None
_CACHED_KIND: Optional[str] = None


def set_sparql_backend(fn: Optional[Callable[[str], List[Dict[str, str]]]]) -> None:
    """Подключает внешнюю функцию sparql_select(query) -> list[dict] (например, из блокнота этапа 8)."""
    global _BACKEND
    _BACKEND = fn


def _sparql_literal(value: str) -> str:
    escaped = (
        value.lower()
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", " ")
        .replace("\r", " ")
    )
    return f'"{escaped}"'


def build_papers_by_author_query(name: str, limit: int = 20) -> str:
    """Собирает безопасный read-only SPARQL-запрос для поиска статей по части фамилии."""
    safe_limit = max(1, min(int(limit), 200))
    return (
        PAPERS_BY_AUTHOR
        .replace("__QUERY_NAME__", _sparql_literal(name.strip()))
        .replace("__LIMIT__", str(safe_limit))
    )


def _query_local_file(graph_path: str, query: str) -> List[Dict[str, str]]:
    global _CACHED_GRAPH_PATH, _CACHED_STORE, _CACHED_KIND
    if _CACHED_GRAPH_PATH != graph_path or _CACHED_STORE is None:
        if not os.path.exists(graph_path):
            raise FileNotFoundError(f"Файл графа не найден: {graph_path}")
        try:
            import pyoxigraph

            store = pyoxigraph.Store()
            with open(graph_path, "rb") as fh:
                store.load(fh, pyoxigraph.RdfFormat.N_TRIPLES)
            _CACHED_STORE = store
            _CACHED_KIND = "oxigraph"
        except ImportError:
            import rdflib

            graph = rdflib.Graph()
            graph.parse(graph_path, format="nt")
            _CACHED_STORE = graph
            _CACHED_KIND = "rdflib"
        _CACHED_GRAPH_PATH = graph_path

    if _CACHED_KIND == "oxigraph":
        rows = []
        for sol in _CACHED_STORE.query(query):
            row: Dict[str, str] = {}
            for var in ("doc", "title", "year", "coauthors"):
                val = sol[var]
                row[var] = "" if val is None else str(val.value if hasattr(val, "value") else val)
            rows.append(row)
        return rows

    res = _CACHED_STORE.query(query)
    cols = [str(v) for v in res.vars]
    return [
        {col: ("" if val is None else str(val)) for col, val in zip(cols, r)}
        for r in res
    ]


def _query_endpoint(endpoint: str, query: str) -> List[Dict[str, str]]:
    data = urllib.parse.urlencode({"query": query}).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        headers={
            "Accept": "application/sparql-results+json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    user = os.environ.get("KG_SPARQL_USER")
    pwd = os.environ.get("KG_SPARQL_PASSWORD")
    if user and pwd:
        token = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
        req.add_header("Authorization", f"Basic {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    out: List[Dict[str, str]] = []
    for binding in payload.get("results", {}).get("bindings", []):
        out.append({k: v.get("value", "") for k, v in binding.items()})
    return out


def sparql_select(query: str) -> List[Dict[str, str]]:
    """Выполняет read-only SPARQL SELECT через настроенный бэкенд."""
    if _BACKEND is not None:
        return _BACKEND(query)
    graph_path = os.environ.get("KG_GRAPH_PATH")
    if graph_path:
        return _query_local_file(graph_path, query)
    endpoint = os.environ.get("KG_SPARQL_ENDPOINT")
    if endpoint:
        return _query_endpoint(endpoint, query)
    raise RuntimeError(
        "Не настроен источник графа: вызовите set_sparql_backend(fn) или задайте "
        "переменную окружения KG_GRAPH_PATH / KG_SPARQL_ENDPOINT."
    )


@query_tool(name="papers_by_author", author="Усков К. И.")
def papers_by_author(name: str, limit: int = 20) -> list:
    """Статьи автора набора (поиск по части фамилии): IRI статьи, заголовок, год и список соавторов."""
    if not name or not name.strip():
        return []
    return sparql_select(build_papers_by_author_query(name, limit))
