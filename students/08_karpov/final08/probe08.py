"""Самопроверка в отдельном процессе. Внешний клиент для запуска не требуется."""

from core08 import *
import subprocess, threading


def check_server():
    p = subprocess.Popen(
        [sys.executable, "-u", str(HERE / "server08.py")],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    timer = threading.Timer(180, p.kill)
    timer.start()
    try:

        def send(i, m, params):
            req = dict(jsonrpc="2.0", method=m, params=params)
            if i:
                req["id"] = i
            p.stdin.write((json.dumps(req) + "\n").encode())
            p.stdin.flush()
            if i:
                line = p.stdout.readline()
                if not line:
                    raise RuntimeError("Нет ответа MCP")
                r = json.loads(line)
                if r.get("id") != i or "result" not in r:
                    raise RuntimeError(str(r))
                return r["result"]

        version = send(
            1,
            "initialize",
            dict(
                protocolVersion="2025-06-18",
                capabilities={},
                clientInfo=dict(name="check08", version="1.0"),
            ),
        )["protocolVersion"]
        send(None, "notifications/initialized", {})
        names = [x["name"] for x in send(2, "tools/list", {})["tools"]]

        def call(i, name, d):
            r = send(i, "tools/call", dict(name=name, arguments=dict(doc_id=d)))
            if r.get("isError"):
                raise RuntimeError(str(r))
            return json.loads(r["content"][0]["text"])

        raw = call(3, "extract_references", "K08_01")
        edges = call(4, "statement_dependency_graph", "K08_01")
        invalid = send(
            5, "tools/call", dict(name="extract_references", arguments=dict(doc_id="../unknown"))
        )
        if (
            not invalid["isError"]
            or not raw["n_relations"]
            or not any(x["xLabel"] == "Теорема 2" and x["yLabel"] == "Лемма 2" for x in edges)
        ):
            raise RuntimeError("Ошибка проверки MCP")
        return dict(
            version=version,
            tools=names,
            doc="K08_01",
            links=raw["n_relations"],
            edges=len(edges),
            rejected=invalid["isError"],
        )
    finally:
        timer.cancel()
        p.stdin.close()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdout.close()


if __name__ == "__main__":
    print(check_server())
