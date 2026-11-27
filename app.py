import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from time import perf_counter, sleep
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4


CHECKOUT_TIMEOUT = 0.5
PAYMENT_URL = "http://127.0.0.1:8081/pay"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, status, body, request_id=None):
        data = json.dumps(body).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            if request_id:
                self.send_header("X-Request-ID", request_id)
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            # Checkout may have already closed the connection after a timeout.
            pass

    def do_GET(self):
        if self.path != "/metrics":
            self.send_json(404, {"error": "not found"})
            return
        with self.server.metrics_lock:
            metrics = self.server.metrics.copy()
        total = metrics["success"] + metrics["failure"]
        metrics["error_rate_pct"] = round(100 * metrics["failure"] / total, 1) if total else 0
        self.send_json(200, metrics)

    def do_POST(self):
        role = self.server.role
        if self.path != ("/checkout" if role == "checkout" else "/pay"):
            self.send_json(404, {"error": "not found"})
            return

        start = perf_counter()
        # Checkout starts the trace and Payment reuses its request ID.
        request_id = self.headers.get("X-Request-ID") if role == "payment" else None
        request_id = request_id or uuid4().hex[:12]
        status = 200
        if role == "payment":
            delay = 2 if self.server.delay_file and self.server.delay_file.exists() else 0
            print(f"payment  request_id={request_id} received delay_s={delay}", flush=True)
            sleep(delay)
            result = "payment_processed"
        else:
            request = Request(PAYMENT_URL, method="POST", headers={"X-Request-ID": request_id})
            try:
                with urlopen(request, timeout=CHECKOUT_TIMEOUT) as response:
                    response.read()
                result = "checkout_complete"
            except TimeoutError:
                status, result = 504, "payment_timeout"
            except URLError as error:
                if isinstance(error.reason, TimeoutError):
                    status, result = 504, "payment_timeout"
                else:
                    status, result = 502, "payment_unavailable"

        latency = round((perf_counter() - start) * 1000, 1)
        with self.server.metrics_lock:
            key = "success" if status == 200 else "failure"
            self.server.metrics[key] += 1
            self.server.metrics["last_latency_ms"] = latency
        print(
            f"{role:8} request_id={request_id} status={status} "
            f"latency_ms={latency} result={result}",
            flush=True,
        )
        self.send_json(status, {"request_id": request_id, "result": result}, request_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=["checkout", "payment"])
    parser.add_argument("--delay-file", type=Path)
    args = parser.parse_args()

    port = 8080 if args.role == "checkout" else 8081
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.role = args.role
        server.delay_file = args.delay_file
        # ponytail: metrics reset on restart. Export them if history is needed.
        server.metrics = {"success": 0, "failure": 0, "last_latency_ms": None}
        server.metrics_lock = Lock()
        print(f"{args.role} listening on http://127.0.0.1:{port}", flush=True)
        server.serve_forever()
