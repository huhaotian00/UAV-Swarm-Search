"""Exercise the real planner process against controlled failure responses."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parent


class Reply(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.server.mode == "timeout":
            time.sleep(2)
            self.close_connection = True
            return
        body = json.dumps({"model": "invalid-fixture", "choices": [{"message": {
            "content": '{"priority_regions":["R3","R3"],"available_drones":["Drone1"],"constraints":{"sweep":"north_first","max_cells_per_drone":24}}'
        }}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def main():
    module = runpy.run_path(str(ROOT / "planner.py"))
    raw = module["read"](ROOT.parent / "baseline" / "search.json")
    base = module["RULES"]["build_plan"](raw)
    strips = {f"R{i}": route for i, route in enumerate(base.values(), 1)}
    intent = {"priority_regions": ["R3"], "available_drones": ["Drone1", "Drone2"],
              "constraints": {"sweep": "south_first", "max_cells_per_drone": 16}}
    routes, assignment = module["local_routes"](intent, strips, list(base))
    assert list(assignment)[0] == "R3" and "Drone3" not in routes
    assert routes[assignment["R3"]][0]["row"] == raw["rows"] - 1
    assert sum(map(len, routes.values())) == 24
    for bad in (
        {**intent, "available_drones": ["Drone4"]},
        {**intent, "priority_regions": ["R9"]},
        {**intent, "constraints": {"sweep": "north_first", "max_cells_per_drone": 8}},
        {**intent, "unknown": True},
    ):
        try:
            module["local_routes"](bad, strips, list(base))
        except ValueError:
            pass
        else:
            raise AssertionError(f"Accepted invalid intent: {bad}")
    try:
        module["parse"]('{"field": 1, "field": 2}')
    except ValueError:
        pass
    else:
        raise AssertionError("Accepted duplicate JSON key")

    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        with ThreadingHTTPServer(("127.0.0.1", 0), Reply) as server:
            port = server.server_port
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            for mode, expected in (("invalid", "duplicate"), ("timeout", "deadline")):
                server.mode = mode
                check_fallback(temp, port, mode, expected, base)
            server.shutdown()
        check_fallback(temp, port, "unavailable", "URLError", base)


def check_fallback(temp, port, mode, expected, base):
    dest = temp / mode
    subprocess.run([
        sys.executable, "-I", str(ROOT / "planner.py"), "--task-file", str(ROOT / "normal.txt"),
        "--output", str(dest), "--endpoint", f"http://127.0.0.1:{port}/v1/chat/completions",
        "--timeout", "5" if mode == "unavailable" else "1",
    ], check=True)
    audit = json.loads((dest / "planning-log.json").read_text(encoding="utf-8"))
    assert audit["source"] == "baseline" and expected in audit["failure"], audit
    assert json.loads((dest / "plan.json").read_text()) == base
    assert not (dest / "validated-sample.json").exists()
    if mode == "invalid":
        assert audit["model_returned"] == "invalid-fixture" and "R3" in audit["raw_output"]
    print(f"PASS {mode}: full baseline coverage retained", flush=True)


if __name__ == "__main__":
    main()

