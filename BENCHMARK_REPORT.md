# Benchmark & Observability Report — Day 14

**Họ tên:** Lê Hải Anh
**Ngày chạy:** 2026-11-26
**Môi trường:** Laptop Intel Core i5-8250U (4 nhân / 8 luồng), Windows 10, WSL2 Ubuntu (8 vCPU, 3.7 GB RAM), Docker Engine 29.9.3 (Docker Desktop). Load generator và agent chạy **cùng một máy**.

Số liệu Bước 1 lấy từ các file trong [`reports/`](reports/) (output của `load_test.py --out` và `run_eval.py --out`). Mỗi cấu hình chạy 1 lần như đề bài, riêng c=50 và c=100 có thêm 2 lần lặp (không lưu JSON) để xem độ dao động.

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < 500 ms | Mock LLM mất 120–180 ms/call; 500 ms cho dư ~2.5 lần cho retrieval + mạng, vẫn đủ nhanh với chat. Đặt ở p95 (không phải avg) để phản ánh trải nghiệm của phần lớn người dùng. Cùng ngưỡng mặc định của `load_test.py`. |
| Error rate `/ask` | < 2 % | Mock upstream có ~1% lỗi 503 (`MOCK_ERROR_RATE=0.01`); 2% cho dư gấp đôi mức nền, vượt ngưỡng nghĩa là có sự cố thật chứ không phải nhiễu. |
| Accuracy trên golden dataset | ≥ 80 % | Ngưỡng quality gate của `run_eval.py`; kèm điều kiện **không regression** câu nào so với baseline. |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

`python load_test.py --url http://localhost:8002 --requests 300 --concurrency N --out reports/load_v2_cN.json`

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 4.08 | 191.0 | 222.8 | 1711.0 | 0.67% (2× 503) | ✅ PASS |
| 10 | 42.41 | 192.1 | 222.4 | 1671.9 | 0.33% (1× 503) | ✅ PASS |
| 50 | 110.12 | 198.4 | 265.0 | 1685.2 | 0.67% (2× 503) | ✅ PASS |
| 100 | 56.79 | 413.9 | 3667.5 | 3949.1 | 1.33% (4× 503) | ❌ FAIL (p95) |

Lặp lại (không lưu JSON): c=50 → 111.89 và 104.87 req/s; c=100 → 71.48 và 52.7 req/s (p95 3479.5 và 3542.6 ms). Dải 3 lần: **c=50: 104.9–111.9 req/s**, **c=100: 52.7–71.5 req/s**.

**Nhận xét:** RPS tăng **tuyến tính** từ 1 → 10 (4.08 → 42.41, ×10.4), đúng định luật Little: RPS ≈ concurrency / latency = 10 / 0.217 s ≈ 46. Từ 10 → 50 chỉ tăng ×2.6 thay vì ×5, và ở 100 còn **giảm** xuống ~57.

Tôi đo nút thắt thay vì đoán: trong lúc chạy c=100, `top` cho thấy **`load_test.py` dùng 100% một core**, còn agent (uvicorn, 1 process) chỉ dùng **7.5% CPU**. Agent hoàn toàn async (`asyncio.sleep` mô phỏng LLM), lý thuyết chịu được ~100 / 0.2 s = 500 req/s; thứ bão hoà là **load generator** (1 process Python tạo request, parse response, đo thời gian). Request phải xếp hàng phía client nên p50 tăng lên ~400 ms và p95 lên 3.5 s. Vì vậy hàng c=100 đo **giới hạn của máy tạo tải**, không phải của agent. Muốn đo agent đúng ở mức này cần chạy load generator nhiều process hoặc trên máy khác (vd Locust distributed). Ở c=50, RPS 110 cũng thấp hơn mức Little dự đoán (~217) nên có lẽ client đã gần bão hoà (suy luận, chưa đo CPU ở c=50).

### 2.2 Tail latency

v2 khởi động lại với từng giá trị `MOCK_SLOW_RATE` (kiểm tra biến trong `/proc/<pid>/environ`), `--requests 300 --concurrency 20`, report `reports/load_v2_slow_<rate>.json`.

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 189.3 | 217.0 | 228.9 |
| 0.03 (mặc định) | 239.0 | 232.2 | 1689.9 |
| 0.1 | 329.3 | 1684.5 | 1710.6 |

**Nhận xét:** Request "slow" cộng thêm 1500 ms (`MOCK_SLOW_MS`). Với 3% request chậm, **p99 nhảy từ 229 → 1690 ms (×7.4)** trong khi avg chỉ tăng 189 → 239 ms (+26%) và p95 gần như không đổi (vì 3% < 5%). Với 10%, tỉ lệ chậm vượt 5% nên **p95 cũng nhảy lên 1685 ms**, avg mới 329 ms. Percentile nhạy nhất là percentile có "đuôi" nhỏ hơn tỉ lệ request chậm (p99 với 3%, p95 với 10%).

SLO không nên đặt theo average vì avg pha loãng đuôi: ở 0.1, avg 329 ms trông vẫn "đạt 500 ms", nhưng cứ 10 người thì 1 người chờ ~1.7 s. Người dùng cảm nhận từng request, không cảm nhận trung bình.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3% (1/23) | 91.3% (21/23) | 100.0% (23/23) |
| Avg tokens / câu | 57.4 | 108.7 | 116.2 |
| Tổng cost (USD) | 0.000409 | 0.000756 | 0.000812 |
| Cost / câu đúng (USD) | 0.00040875 | 0.00003599 | 0.00003531 |
| Quality gate | ❌ FAIL (exit 1) | ✅ PASS (exit 0) | ✅ PASS với `--min-accuracy 1.0` (exit 0) |

Nguồn: `reports/eval_v1.json`, `reports/eval_v2.json` (baseline v1), `reports/eval_v2_fixed.json` (baseline v2).

**Những câu v2 trả lời sai ban đầu và cách bạn sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `scaling-03` ("Kubernetes HPA scale dựa trên những chỉ số nào?") | `cpu`, `memory`, `custom metrics` | Không có tài liệu nào khớp → agent trả câu generic. Thêm entry KB với keyword `hpa`, `kubernetes`, `autoscal`: "HPA tăng/giảm số pod dựa trên CPU, memory hoặc custom metrics…" |
| `security-02` ("JWT khác gì API key trong xác thực?") | `token`, `hết hạn`, `chữ ký` | Thêm entry KB với keyword `jwt`, `api key`, `xác thực`: JWT là token tự chứa thông tin kèm chữ ký số, có thời gian hết hạn (exp)… |

Chỉ sửa `KNOWLEDGE_BASE` trong `develop/utils/mock_llm.py` (copy y nguyên sang `production/utils/mock_llm.py`), không sửa `golden_dataset.jsonl`. Eval lại với `--baseline reports/eval_v2.json --min-accuracy 1.0`: 2 câu được cải thiện, **0 regression**.

**Quality gate trong CI:** `python eval/run_eval.py --url http://localhost:8001 --baseline reports/eval_v2.json` (v1 so với baseline v2) → accuracy 4.3%, **20 câu regression**, **exit code = 1**. Bước GitHub Actions chặn merge:

```yaml
- name: Quality gate (eval vs baseline)
  working-directory: 06-lab-complete/benchmark-observability/develop
  run: |
    AGENT_VERSION=v2 PORT=8002 python app.py &
    sleep 3
    python eval/run_eval.py --url http://localhost:8002 \
      --baseline reports/eval_v2_fixed.json --min-accuracy 0.8
    # exit code 1 (accuracy < 80% hoặc có câu regression) → job fail → PR không merge được
```

Đặt job này là *required status check* trong branch protection của `main`.

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:** v2 thêm bước retrieval (~20 ms) và đưa context vào prompt nên **tốn gấp ~1.9 lần token và tiền mỗi câu** (108.7 vs 57.4 tokens). Nhưng v2 đúng 21/23 so với 1/23 nên **cost / câu đúng rẻ hơn ~11 lần** (0.000036 vs 0.000409 USD). p95 latency khi eval của v2 thấp hơn (224.5 vs 1514.6 ms), nhưng đó là do request chậm ngẫu nhiên (`MOCK_SLOW_RATE`) rơi vào lần chạy v1, không phải v1 chậm hơn về bản chất (23 câu, 1 lần chạy, quá ít để so p95). Sửa KB làm tokens tăng thêm 7% (116.2) vì 2 câu trước đó trả lời generic ngắn nay có context dài hơn, đổi lại accuracy 100%.

---

## 4. Observability stack (production)

Chạy `docker compose -p k5-day14-observability up -d --build` trong `production/`. `promtool test rules prometheus/alert_rules_test.yml` → `SUCCESS`.

**Lỗi gặp khi dựng stack:** cả 2 container agent restart liên tục với `ModuleNotFoundError: No module named 'uvicorn'`, nginx trả 502. Nguyên nhân: Dockerfile tạo user bằng `useradd -d /app` nên `HOME=/app` và Python tìm package `--user` trong `/app/.local`, trong khi package được copy vào `/home/agent/.local`. Sửa 1 dòng: `ENV PYTHONUSERBASE=/home/agent/.local`. Sau đó cả 2 agent `healthy`, Prometheus thấy 2 target `up`.

### 4.1 Screenshot

- [x] Dashboard Grafana khi đang có tải: [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png). Khung 30 phút chứa cả 2 lần Locust 100 user (~60 req/s, 23:15–23:20) và các thí nghiệm A–E; lúc chụp đang bật A+B nên Error rate 19.26%, p95 1.91 s.
- [x] Trace chậm: [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png). 1.8 s, gần như toàn bộ nằm ở span `chat mock-llm-small`.
- [x] Trace lỗi: [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png). `POST /ask` 503, span `chat mock-llm-small` có `error.type = upstream_unavailable` và event `exception` (`Upstream LLM error: 503 Service Unavailable (mock)`).
- [x] Prometheus Alerts: [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png). **2 alert firing cùng lúc**: `AgentHighErrorRate` (value 0.164) và `AgentHighLatencyP95` (value 1.887 s), bật bằng `MOCK_ERROR_RATE=0.2` + `MOCK_SLOW_RATE=0.3`.

### 4.2 Thí nghiệm "phá hệ thống"

Cách làm (script, không bấm tay): tải nền Locust **10 user** chạy liên tục; đổi biến trong `.env` rồi `docker compose up -d` (agent được tạo lại); poll `GET /api/v1/alerts` mỗi 5 s, ghi lúc alert chuyển `pending` và `firing`. Thời gian tính từ lúc chạy lệnh đổi cấu hình, nên đã gồm ~3 s tạo lại container. Trước mỗi thí nghiệm, script chờ tới khi không còn alert nào active.

Chọn 10 user (không phải 30) có lý do: với model nhỏ, 30 user ≈ 18 req/s `/ask` × ~$0.00004 ≈ **$2.3/giờ**, đã vượt ngưỡng `LLMCostBurnRateHigh` (> $2/giờ) ngay ở cấu hình mặc định, nên thí nghiệm C sẽ không chứng minh được gì. 10 user ≈ $0.75/giờ, dưới mọi ngưỡng. (Thực tế ngay trước thí nghiệm, `LLMCostBurnRateHigh` vẫn đang firing ở $4.37/giờ do cửa sổ `rate[5m]` còn chứa 2 lần Locust 100 user ở mục 5; script chờ alert này tắt rồi mới chạy C.)

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (value 0.199) | pending +34 s → **firing +95 s** | *Error rate* (stat) và *Requests/s theo status code* (đường 503 tăng) |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` (value 1.91 s) | pending +22 s → **firing +144 s** | *Latency /ask — p50/p95/p99* (p95 vượt vạch đỏ 1 s, p50 không đổi) |
| C | `LLM_MODEL=mock-llm-large` | `LLMCostBurnRateHigh` (value $6.46/giờ) | pending +59 s → **firing +175 s** | *Cost burn rate (USD/giờ)* và *LLM latency p95 theo model* (xuất hiện series `mock-llm-large`) |
| D | `docker pause` 1 instance | `AgentInstanceDown` (+ `AgentHighLatencyP95` lên **pending**) | pending +10 s → **firing +41 s** | *Instances up* (2 → 1) và *Requests/s theo instance* |
| E | `AGENT_VERSION=v1` | **Không có** (quan sát 4 phút, `/api/v1/alerts` rỗng) | — | Không panel golden signal nào đổi; chỉ bảng *Phiên bản đang chạy* cho biết đang là v1 |

Thời gian khớp với cấu hình rule: firing ≈ thời gian để biểu thức vượt ngưỡng (phụ thuộc cửa sổ `rate`) + `for`. A: `rate[1m]` với 20% lỗi vượt 5% sau ~30 s, cộng `for: 1m` → 95 s. B: `for: 2m` → 144 s. C chậm nhất vì `rate[5m]` cần nhiều thời gian để trung bình leo qua $2/giờ, cộng `for: 2m` → 175 s. D nhanh nhất vì `up == 0` đúng ngay lần scrape lỗi đầu tiên (scrape 5 s) và `for: 30s` → 41 s.

Ở D, `AgentHighLatencyP95` cũng lên pending. Suy luận (chưa kiểm tra config timeout của nginx): nginx vẫn round-robin request sang instance bị pause, request đó treo tới khi timeout rồi mới chuyển sang instance còn sống, nên p95 tăng.

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

v1 vẫn trả 200, nhanh và **rẻ hơn**, nên mọi metric hạ tầng (error, latency, cost) đều "đẹp". Đây là lỗi **chất lượng**, metric hạ tầng không thấy được. Cách phát hiện:
1. **Chặn trước khi deploy:** quality gate `run_eval.py --baseline` trong CI (mục 3). v1 so với baseline v2 cho exit code 1 với 20 câu regression, nên không thể lên production.
2. **Eval định kỳ trên production (synthetic probe):** cronjob gửi golden dataset vào endpoint thật mỗi 5–15 phút, export accuracy thành metric `agent_eval_accuracy`, alert khi < 80%.
3. **Metric proxy cho chất lượng:** *Retrieval hit ratio* (v1 không retrieval nên tỉ lệ này về 0 hoặc mất dữ liệu), tokens/câu giảm đột ngột (v1: 57 vs v2: 108 tokens). Alert khi lệch mạnh so với tuần trước.
4. **Tín hiệu người dùng:** tỉ lệ thumbs-down, tỉ lệ hỏi lại; và alert khi label `agent_version` đổi mà không có deploy được duyệt.

### 4.3 Debug bằng trace

Trace chậm nhất trong lúc chạy A+B (query Jaeger API v3 với `duration_min=1.5s`, lấy trace dài nhất):

- `trace_id`: `d7940e9c6ac84e98e994066ef52c5a0f`
- Tổng thời gian: 1766.8 ms (`POST /ask`, status 200)
- Span chiếm nhiều thời gian nhất: `chat mock-llm-small` (1693.0 ms, **95.8%**); `agent.retrieve_context` chỉ 20.7 ms. Thủ phạm là request "slow" của upstream LLM (+1500 ms), không phải code agent hay retrieval.
- Dòng log tương ứng (`docker compose logs agent | grep d7940e9c6ac84e98e994066ef52c5a0f`):

```json
{"ts": "2026-11-26T16:43:31.933370+00:00", "level": "INFO", "service": "observable-agent", "instance": "40405383bff2", "event": "llm_call", "trace_id": "d7940e9c6ac84e98e994066ef52c5a0f", "span_id": "c27530057d7c27d3", "request_id": "d6268b30bfb2", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 81, "output_tokens": 46, "cost_usd": 4e-05, "llm_ms": 1691.7}
{"ts": "2026-11-26T16:43:31.934438+00:00", "level": "INFO", "service": "observable-agent", "instance": "40405383bff2", "event": "http_request", "trace_id": "d7940e9c6ac84e98e994066ef52c5a0f", "span_id": "c27530057d7c27d3", "request_id": "d6268b30bfb2", "method": "POST", "route": "/ask", "status": 200, "ms": 1764.9}
```

Trace lỗi trong ảnh (`2ce2f3c4850fa35b0ef95cf0786f9e94`, 123 ms, 503) cũng khớp log:

```json
{"ts": "2026-11-26T16:43:39.030414+00:00", "level": "INFO", "service": "observable-agent", "instance": "40405383bff2", "event": "llm_error", "trace_id": "2ce2f3c4850fa35b0ef95cf0786f9e94", "span_id": "b25a9d902d4e0601", "request_id": "cf1c922be917", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
```

Log ghi giờ UTC; Grafana/Jaeger hiển thị giờ máy (GMT+7), nên 16:43 UTC = 23:43 trên ảnh. Field `instance` trong log (`40405383bff2`) trùng `service.instance.id` trên span, nên từ trace tìm được đúng container.

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

`docker compose -p k5-day14-observability up -d --scale agent=N`, chờ Prometheus thấy đủ N target `up`, rồi
`docker compose run --rm locust -f /mnt/locust/locustfile.py --host http://nginx --headless -u 100 -r 10 -t 2m --csv /mnt/results/scale_N`.
Số liệu lấy từ dòng `Aggregated` của [`benchmark-results/scale_1_stats.csv`](benchmark-results/scale_1_stats.csv) và [`scale_3_stats.csv`](benchmark-results/scale_3_stats.csv) (riêng `/ask`: p50 200 / p95 240 / p99 1700 ms ở cả hai).

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 65.85 | 190 | 230 | 1700 | 66 / 7821 (0.84%), toàn bộ là 503 từ `/ask` |
| 3 | 65.56 | 190 | 230 | 1700 | 62 / 7786 (0.80%), toàn bộ là 503 từ `/ask` |

**Giải thích:** Scale từ 1 lên 3 instance **không thay đổi gì**, và đó là kết quả đúng chứ không phải lỗi đo. Locust là tải **closed-loop**: mỗi user gửi request, chờ response, rồi nghỉ `wait_time = between(0.5, 2)` (trung bình 1.25 s) mới gửi tiếp. Theo định luật Little, throughput tối đa = 100 user / (1.25 s + ~0.22 s response) ≈ **68 req/s**, khớp với 65.8 đo được. Tức là RPS bị chặn bởi thời gian nghỉ của user, không phải bởi agent. Một instance (async, giới hạn 0.5 CPU) đã phục vụ 66 req/s mà latency vẫn bằng mức nền (p50 190 ms, chủ yếu là 120–180 ms của mock LLM), nên chưa bão hoà; thêm instance chỉ chia đều số request đang dư sức xử lý.

Lỗi 0.8% là 503 do `MOCK_ERROR_RATE=0.01` cố ý tiêm vào, không phụ thuộc số instance. p99 = 1700 ms là các request "slow" (`MOCK_SLOW_RATE=0.03`, +1500 ms), cũng không phụ thuộc số instance vì đây là độ chậm của upstream LLM chứ không phải hàng đợi.

Muốn thấy lợi ích của scale-out phải tăng tải tới khi 1 instance bão hoà (nhiều user hơn hoặc `wait_time` nhỏ hơn). Lúc đó p95 của 1 instance tăng do xếp hàng, còn 3 instance giữ được latency. Tôi chưa chạy thí nghiệm này. Ngoài ra, ở Bước 1 tôi đã đo được rằng trên máy này load generator Python bão hoà trước agent, nên muốn đẩy tải cao cần Locust nhiều worker.

---

## 6. Kết luận

- 3 điều tôi học được về benchmark & observability:
  1. **Phải tìm ra cái gì giới hạn con số trước khi tin nó.** Hai kết quả "lạ" trong bài đều không phải do agent: RPS giảm ở c=100 là do `load_test.py` bão hoà 100% một core (agent chỉ 7.5% CPU); scale 1 → 3 instance không tăng RPS là do Locust closed-loop bị chặn bởi `wait_time` (định luật Little dự đoán ~68 req/s, đo được 65.8). Nếu không đo, rất dễ kết luận sai rằng "agent chịu được tối đa 110 req/s" hoặc "scale-out vô dụng".
  2. **Đuôi latency mới là thứ người dùng cảm nhận.** 3% request chậm làm p99 tăng ×7.4 trong khi avg chỉ +26%; SLO phải đặt trên p95/p99, và percentile nhạy với tỉ lệ request chậm (p99 bắt được 3%, p95 bắt được 10%).
  3. **Metric hạ tầng không thấy lỗi chất lượng.** Đổi sang v1 (accuracy 4.3%) không làm alert nào firing vì v1 nhanh và rẻ hơn. Cần eval với golden dataset làm quality gate trong CI và chạy định kỳ trên production. Ngược lại, khi có sự cố hạ tầng, trace + log chung `trace_id` chỉ ra ngay span gây chậm (LLM chiếm 95.8%).
- Nếu đưa agent này lên production thật, tôi sẽ thêm metric / alert:
  - `agent_eval_accuracy` từ eval định kỳ, alert khi < 80% (bắt được kiểu sự cố E).
  - Alert theo **error budget burn rate** nhiều cửa sổ (vd 5m + 1h) thay vì ngưỡng cố định, để vừa nhanh vừa ít báo động giả.
  - Saturation: số request in-flight và thời gian chờ trong event loop mỗi instance, alert khi gần giới hạn, để biết **trước** khi cần scale (mục 5 cho thấy RPS một mình không nói được instance còn dư bao nhiêu).
  - Alert chi phí theo **ngân sách tháng** (dự báo vượt `MONTHLY_BUDGET_USD`), không chỉ burn rate tức thời; và retrieval hit ratio / tokens mỗi câu lệch mạnh so với baseline.
  - Theo dõi lỗi theo từng instance để phát hiện instance "treo nhưng chưa chết" như thí nghiệm D sớm hơn `up == 0`.
