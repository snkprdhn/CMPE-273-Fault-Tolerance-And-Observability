# Checkout and Payment Observability

Checkout calls Payment for each simulated order. Both services log the request ID, status, and latency, and expose success and failure counts at `/metrics`.

## Architecture

```mermaid
flowchart LR
    Client -->|POST /checkout| Checkout["Checkout · localhost:8080"]
    Checkout -->|POST /pay with X-Request-ID| Payment["Payment · localhost:8081"]
```

Checkout generates the request ID, forwards it to Payment, and returns it to the client. Each service reports its latest request latency and cumulative error rate.

## Run the lab

From the repository root, run with Python 3.10 or newer. The demo starts both services on ports 8080 and 8081 and stops them when it exits.

```sh
python3 demo.py
```

Use `python3 demo.py --pause` to advance through the three phases with Return.

1. Send a checkout with the Payment delay off. Check for HTTP 200, the same request ID in both logs, and the baseline latency.
2. Set the Payment delay to 2 seconds and send another checkout. Check for HTTP 504 after the 500 ms timeout, match the request ID across both services, and query their metrics to confirm they still respond.
3. Remove the delay and send three more checkouts. Check for HTTP 200, lower latency and error rate, and the same service PIDs.

### Run the services separately

Run each command in its own terminal from the repository root.

```sh
python3 app.py payment --delay-file /tmp/checkout-lab.delay
python3 app.py checkout
```

From a third terminal, send a checkout and read both sets of metrics.

```sh
curl -i -X POST http://127.0.0.1:8080/checkout
curl -s http://127.0.0.1:8080/metrics
curl -s http://127.0.0.1:8081/metrics
```

Create the delay flag with `touch /tmp/checkout-lab.delay` and repeat the request to trigger the timeout. Remove the flag with `rm /tmp/checkout-lab.delay` and repeat the request to see recovery. Stop both servers with Ctrl+C.

## Terminal evidence

### 1. Successful checkout

`POST /checkout` returned HTTP 200. Both services logged HTTP 200 under request ID `7811752affe3`. Checkout took 9 ms, Payment took 0.1 ms, and both reported zero failures.

![Successful checkout with matching request IDs and metrics in macOS Terminal](evidence/01-success.png)

### 2. Payment timeout

Payment logged a delay of 2 seconds for request `5cb9052984a2`, longer than Checkout's 500 ms timeout. Checkout logged HTTP 504 for that ID at 501.2 ms. Checkout recorded one failure in two requests, and both services still answered their metrics endpoints.

![Payment timeout traced across both services in macOS Terminal](evidence/02-timeout.png)

### 3. Recovery

With the delay removed, all three new checkouts returned HTTP 200. The cumulative checkout error rate fell from 50% to 20% (one failure in five requests), and the latest checkout took 0.8 ms. Both service PIDs matched the timeout screenshot.

![Checkout recovery with lower error rate and latency in macOS Terminal](evidence/03-recovery.png)

## Reflection

The checkout log showed when the request timed out, and the Payment log showed that Payment had received it and was delayed. The shared request ID let me link those two events to the same checkout. The metrics showed how far latency rose during the test and how quickly it dropped after recovery. Looking at the three together made it easier to explain the failure and verify the fix.

<!-- AI use acknowledgment: AI assistance was used to write, test, and document this lab. -->
