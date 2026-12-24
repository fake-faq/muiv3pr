"""Локальный MCP tools server поверх stdio. stdout содержит только JSON-RPC."""

import sys, json, contextlib
from core08 import Agent

VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


def serve():
    out = sys.stdout.buffer
    sys.stdout = sys.stderr
    a = Agent()
    tools = {}
    for name in ["extract_references", "statement_dependency_graph", "search_m08"]:
        spec = a.tools[name]["function"]
        tools[name] = dict(
            name=name,
            description=spec["description"],
            inputSchema={**spec["parameters"], "additionalProperties": False},
        )
    tools["extract_references"]["description"] = (
        "Повторное извлечение явных ссылок и связей по правилам этапа 5. Первые 40 связей и полное число."
    )
    tools["ask_m08"] = dict(
        name="ask_m08",
        description="Вопрос по локальным статьям с цитатами и страницами.",
        inputSchema={
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
            "additionalProperties": False,
        },
    )

    def invoke(p):
        key = p.get("name")
        args = p.get("arguments", {})
        if key not in tools or not isinstance(args, dict):
            raise ValueError("Неизвестный инструмент или неверные аргументы")
        s = tools[key]["inputSchema"]
        if set(s["required"]) - args.keys() or args.keys() - s["properties"].keys():
            raise ValueError("Неверные поля")
        for k, v in args.items():
            typ = s["properties"][k]["type"]
            if typ == "integer":
                if type(v) != int or not 1 <= v <= 10:
                    raise ValueError("limit от 1 до 10")
            elif not isinstance(v, str) or len(v) > 1500:
                raise ValueError("Нужна строка")
        if "doc_id" in args and (args["doc_id"] or key != "search_m08"):
            a.validate(args["doc_id"])
        if key == "ask_m08":
            return a.answer(**args)
        return a.call(key, **args)

    def emit(msg):
        out.write(
            (
                json.dumps(msg, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
            ).encode()
        )
        out.flush()

    ready = False
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
        except (ValueError, UnicodeError):
            emit(dict(jsonrpc="2.0", id=None, error=dict(code=-32700, message="Parse error")))
            continue
        if (
            not isinstance(req, dict)
            or req.get("jsonrpc") != "2.0"
            or not isinstance(req.get("method"), str)
        ):
            emit(dict(jsonrpc="2.0", id=None, error=dict(code=-32600, message="Invalid request")))
            continue
        if "id" not in req:
            continue
        response = {"jsonrpc": "2.0", "id": req["id"]}
        name = req["method"]
        p = req.get("params", {})
        if not isinstance(p, dict):
            response["error"] = dict(code=-32602, message="Invalid params")
        elif name == "initialize":
            v = p.get("protocolVersion")
            response["result"] = dict(
                protocolVersion=v if v in VERSIONS else VERSIONS[-1],
                capabilities=dict(tools={"listChanged": False}),
                serverInfo=dict(name="karpov08-local", version="1.0.0"),
            )
            ready = True
        elif name == "ping":
            response["result"] = {}
        elif not ready:
            response["error"] = dict(code=-32002, message="Initialize first")
        elif name == "tools/list":
            response["result"] = dict(tools=list(tools.values()))
        elif name == "tools/call":
            try:
                value = json.dumps(invoke(p), ensure_ascii=False, allow_nan=False)
                response["result"] = dict(content=[dict(type="text", text=value)], isError=False)
            except Exception as e:
                response["result"] = dict(
                    content=[dict(type="text", text=str(e)[:360])], isError=True
                )
        else:
            response["error"] = dict(code=-32601, message="Method not found")
        emit(response)


if __name__ == "__main__":
    serve()
