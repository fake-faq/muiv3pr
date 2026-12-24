"""Живой интерфейс доступен только на этом компьютере до нажатия «Завершить»."""

from core08 import *
from http.server import HTTPServer, BaseHTTPRequestHandler
import secrets, webbrowser


def render(payload, live=False):
    data = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    return (
        (HERE / "agent.html.in")
        .read_text(encoding="utf8")
        .replace("/*LIVE*/", json.dumps(live))
        .replace("/*PAYLOAD*/", data)
    )


def host(agent, payload):
    route = "/" + secrets.token_urlsafe(24) + "/"
    page = render(payload, True).encode()

    class HTTP(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(8)

        def reply(self, obj, code=200):
            raw = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header(
                "Content-Type",
                ("text/html" if isinstance(obj, bytes) else "application/json") + "; charset=utf-8",
            )
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            )
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.headers.get("Host") != addr or self.path != route:
                return self.reply({}, 404)
            self.reply(page)

        def do_POST(self):
            if (
                self.path not in [route + "ask", route + "stop"]
                or self.headers.get("Host") != addr
                or self.headers.get("Origin") != "http://" + addr
                or self.headers.get_content_type() != "application/json"
            ):
                return self.reply({}, 403)
            if self.path == route + "stop":
                self.server.finished = True
                return self.reply(dict(ok=True))
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= 8192:
                    raise ValueError("Слишком длинный запрос")
                obj = json.loads(self.rfile.read(n))
                d = obj.get("doc", "")
                if d:
                    agent.validate(d)
                result = agent.answer(obj["q"], memory=d)
            except Exception as e:
                return self.reply(
                    dict(error="Проверь запрос и исходные данные. " + str(e)[:190]), 400
                )
            self.reply(result)

    with HTTPServer(("127.0.0.1", 0), HTTP) as srv:
        srv.finished = False
        addr = "127.0.0.1:" + str(srv.server_port)
        url = "http://" + addr + route
        print("Открой в браузере", url, flush=True)
        print(
            "Оставь терминал открытым. Для остановки нажми «Завершить» на странице или Ctrl+C.",
            flush=True,
        )
        if os.name == "nt":
            webbrowser.open(url)
        try:
            while not srv.finished:
                srv.handle_request()
        except KeyboardInterrupt:
            pass
    print("Локальный интерфейс остановлен.")
