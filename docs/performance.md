# Performance test (D4)

Script: [`tests/performance/locustfile.py`](../tests/performance/locustfile.py) (Locust 2.48)

Scenario: a class opens GradeMate at the same time after grades are returned. Each virtual user
loads the app page, starts Google sign-in, checks the health endpoint and sends a forged OAuth
callback (which must be rejected with 400), waiting 1-3 s between requests. Load grows by 10
users every 30 s up to 50 users (150 s in total).

Run on 14 December 2026 against `develop` (commit 2b29c74): Streamlit on 8501 and the OAuth
server on 8502 on a 2-vCPU Linux machine, Locust on the same machine.

```
pip install locust
locust -f tests/performance/locustfile.py --headless --csv results/perf --csv-full-history --html results/perf.html
```

## Results

| Request | Requests | Failures | Avg (ms) | Median (ms) | 95% (ms) | Max (ms) | Req/s |
|---|---|---|---|---|---|---|---|
| GET / (app page) | 990 | 0 | 4 | 4 | 6 | 30 | 6.59 |
| GET /login (start Google sign-in) | 642 | 0 | 4 | 4 | 6 | 14 | 4.27 |
| GET /_stcore/health | 296 | 0 | 3 | 3 | 4 | 10 | 1.97 |
| GET /callback (forged, expect 400) | 339 | 0 | 3 | 3 | 5 | 16 | 2.26 |
| **All requests** | **2267** | **0** | **4** | **4** | **6** | **30** | **15.09** |

| Concurrent users | 10 | 20 | 30 | 40 | 50 |
|---|---|---|---|---|---|
| Average response time (ms) | 3.9 | 3.3 | 4.0 | 4.1 | 3.6 |
| 95th percentile, worst 10 s window (ms) | 5 | 10 | 11 | 12 | 9 |
| Throughput (req/s) | 5.1 | 10.1 | 14.8 | 20.0 | 25.0 |
| Errors | 0 | 0 | 0 | 0 | 0 |

Success criteria (average < 500 ms, 95th percentile < 1000 ms, 0% errors at every step): **met**.

The response time vs. users chart is in the D4 report (Team5_D4_TPI.pdf, section 5.2).

The test measures GradeMate's own servers on the same machine, so network time is not included.
To measure through the Cloudflare tunnel, set `GRADEMATE_APP_URL` and `GRADEMATE_AUTH_URL` to
the tunnel address before running Locust.
