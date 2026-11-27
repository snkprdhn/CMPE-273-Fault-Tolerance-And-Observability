import json
import socket
import subprocess
import sys
from contextlib import ExitStack
from getpass import getuser
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def call(port, path, method="GET"):
    request = Request(f"http://127.0.0.1:{port}{path}", method=method)
    try:
        response = urlopen(request, timeout=3)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response), response.headers.get("X-Request-ID")


def wait_for_service(port, process):
    deadline = monotonic() + 5
    while monotonic() < deadline and process.poll() is None:
        try:
            if call(port, "/metrics")[0] == 200:
                return
        except URLError:
            sleep(0.05)
    raise RuntimeError(f"Service on port {port} did not start")


def stop(process):
    if process.poll() is None:
        process.terminate()
        process.wait()


def checkout(expected_status, expected_result):
    status, body, header_id = call(8080, "/checkout", "POST")
    assert (status, body["result"]) == (expected_status, expected_result), (status, body)
    assert header_id and body["request_id"] == header_id
    print(f"POST /checkout -> HTTP {status} {body['result']}  request_id={header_id}")
    return header_id


def show_logs(request_id, logs, *expected):
    for path, fields in zip(logs, expected):
        lines = [line for line in path.read_text().splitlines() if f"request_id={request_id} " in line]
        for field in fields:
            assert any(field in line for line in lines), (path, field, lines)
        print("\n".join(lines))


def show_metrics(port, role, success, failure):
    status, metrics, _ = call(port, "/metrics")
    assert (status, metrics["success"], metrics["failure"]) == (200, success, failure), metrics
    print(
        f"{role:8} /metrics  success={success}  failure={failure}  "
        f"error_rate={metrics['error_rate_pct']:g}%  last_latency={metrics['last_latency_ms']:g} ms"
    )
    return metrics


def heading(title):
    print(f"{getuser()}@{socket.gethostname()}  |  {title}\n")


def demo():
    with ExitStack() as stack:
        directory = Path(stack.enter_context(TemporaryDirectory()))
        delay_file = directory / "payment-delay"
        app = Path(__file__).with_name("app.py")
        logs = []
        services = []
        for role, port in (("payment", 8081), ("checkout", 8080)):
            log = directory / f"{role}.log"
            with log.open("w") as output:
                process = subprocess.Popen(
                    [sys.executable, str(app), role, "--delay-file", str(delay_file)],
                    stdout=output,
                    stderr=subprocess.STDOUT,
                )
            stack.callback(stop, process)
            wait_for_service(port, process)
            services.append(process)
            logs.append(log)

        heading("1. Successful checkout")
        print("Payment delay: off  |  Checkout timeout: 500 ms")
        request_id = checkout(200, "checkout_complete")
        show_logs(request_id, logs, ("delay_s=0", "status=200"), ("status=200",))
        baseline = show_metrics(8080, "checkout", 1, 0)
        show_metrics(8081, "payment", 1, 0)
        pause()

        heading("2. Payment timeout")
        print("Payment delay: 2000 ms  |  Checkout timeout: 500 ms")
        delay_file.touch()
        request_id = checkout(504, "payment_timeout")
        show_logs(request_id, logs, ("delay_s=2",), ("status=504", "payment_timeout"))
        failure = show_metrics(8080, "checkout", 1, 1)
        assert failure["last_latency_ms"] >= 450, failure
        assert all(process.poll() is None for process in services)
        assert call(8081, "/metrics")[0] == 200
        print(f"Both services responding | Checkout PID {services[1].pid} | Payment PID {services[0].pid}")
        pause()

        heading("3. Recovery")
        delay_file.unlink()
        print("Payment delay: removed  |  Checkout timeout: 500 ms")
        for _ in range(3):
            request_id = checkout(200, "checkout_complete")
        show_logs(request_id, logs, ("delay_s=0", "status=200"), ("status=200",))
        recovery = show_metrics(8080, "checkout", 4, 1)
        assert recovery["error_rate_pct"] < failure["error_rate_pct"], recovery
        assert recovery["last_latency_ms"] < 100 and baseline["last_latency_ms"] < 100, recovery
        assert all(process.poll() is None for process in services)
        print(f"Both services responding | Checkout PID {services[1].pid} | Payment PID {services[0].pid}")
        print("Checks passed.")
        if "--pause" in sys.argv:
            input("Press Return to finish. ")


def pause():
    if "--pause" in sys.argv:
        input("Press Return for the next phase. ")
        print("\033[2J\033[H", end="", flush=True)
    else:
        print()


if __name__ == "__main__":
    demo()
