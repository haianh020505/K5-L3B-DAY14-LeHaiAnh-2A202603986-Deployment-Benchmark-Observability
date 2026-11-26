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

v2 khởi động lại với từng giá trị `MOCK_SLOW_RATE` (kiểm tra biến trong `/proc/<pid>/environ`), `--requests 300 --concurrency 20`, report `reports/tail_slow_<rate>.json`.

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

_(đang làm, Bước 2)_

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

_(đang làm, Bước 2)_

---

## 6. Kết luận

_(viết sau Bước 2)_
