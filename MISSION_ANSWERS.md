# Day 14 Lab - Mission Answers

## Part 1: Localhost vs Production

_(đang làm)_

## Part 2: Docker

_(đang làm)_

## Part 3: Cloud Deployment

### Exercise 3.1: Railway deployment

- URL: https://agent-production-fe244e81.up.railway.app (deploy thẳng agent Part 6 trong `06-lab-complete/`, kèm Redis của Railway)
- Chi tiết lệnh deploy, biến môi trường, kết quả test: [DEPLOYMENT.md](DEPLOYMENT.md)
- Screenshot: [dashboard](screenshots/dashboard.png), [running](screenshots/running.png), [test](screenshots/test.png)

```text
/health -> 200
/ready -> 200
/ask không key -> 401
/ask có key -> 200
python check_production_ready.py --public-url https://agent-production-fe244e81.up.railway.app
  → ✅ Public URL: GET .../health → 200 · Result: 12/12 tiêu chí đạt · 44/44 checks passed
```

### Exercise 3.2: So sánh `railway.toml` với `render.yaml`

| | `06-lab-complete/railway.toml` | `06-lab-complete/render.yaml` |
|---|---|---|
| Phạm vi | Cấu hình **1 service** (cách build + deploy) | Blueprint **cả hạ tầng**: web service + Redis (Key Value) |
| Build | `builder = "DOCKERFILE"` | `runtime: docker`, `rootDir: 06-lab-complete` |
| Health check | `healthcheckPath = "/health"`, timeout 100s | `healthCheckPath: /health` |
| Restart | `restartPolicyType = "ON_FAILURE"`, tối đa 3 lần | Render tự restart, không cấu hình trong file |
| Redis | Tạo riêng (`railway add --database redis`), nối bằng biến `${{Redis.REDIS_URL}}` | Khai báo luôn service `keyvalue`, `REDIS_URL` lấy bằng `fromService ... connectionString` |
| Secret | Không ghi trong file, đặt bằng `railway variables` | `AGENT_API_KEY: generateValue: true` (Render tự sinh), không ghi giá trị |
| PORT | Railway inject `PORT`, app đọc qua `${PORT:-8000}` | Render cũng inject `PORT`, cùng Dockerfile chạy được |

Tóm lại: Railway tách cấu hình build/deploy (file) khỏi hạ tầng và biến (CLI/dashboard); Render gom cả hạ tầng, liên kết giữa các service và secret vào một file IaC, nên dựng lại môi trường bằng một lần "New Blueprint".

### Exercise 3.3: Pipeline Cloud Run (chỉ đọc, không deploy)

- `cloudbuild.yaml` là pipeline CI/CD 4 bước chạy khi push lên `main`: **test** (pytest trong `python:3.11-slim`) → **build** image gắn tag `$COMMIT_SHA` và `latest`, dùng `--cache-from` để tái dùng layer → **push** lên Container Registry → **deploy** lên Cloud Run (`asia-southeast1`).
- Mỗi bước có `waitFor` bước trước, nên test fail thì không build và không deploy. Deploy bằng tag `$COMMIT_SHA` nên rollback được về đúng commit.
- Lúc deploy đặt min 1 instance (tránh cold start), max 10, 512Mi/1 CPU, timeout 60s; secret lấy từ **Secret Manager** (`--set-secrets`), không hardcode.
- `service.yaml` mô tả cùng service đó dưới dạng Knative IaC: `containerConcurrency: 80`, resource requests/limits, `livenessProbe` → `/health`, `startupProbe` → `/ready`, `AGENT_API_KEY` và `OPENAI_API_KEY` qua `secretKeyRef`.

## Part 4: API Security

### Exercise 4.1: API key (`04-api-gateway/develop`, chạy với `AGENT_API_KEY=secret-key-123`)

- **Key được check ở đâu?** Trong dependency `verify_api_key()`, đọc header `X-API-Key` bằng `APIKeyHeader`, gắn vào `/ask` qua `Depends(verify_api_key)`.
- **Sai key thì sao?** Thiếu key → **401**; có key nhưng sai → **403** `Invalid API key.` (bản Part 6 của tôi trả 401 cho cả hai trường hợp theo yêu cầu đề).
- **Rotate key thế nào?** Key đọc từ biến môi trường `AGENT_API_KEY`: đặt giá trị mới trên platform rồi restart/redeploy, không cần sửa code. Muốn rotate không downtime thì cho phép tạm thời cả key cũ và key mới (vd biến chứa danh sách key), sau đó gỡ key cũ.

```text
===== không có key
HTTP/1.1 401 Unauthorized
content-type: application/json

{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}
===== sai key
HTTP/1.1 403 Forbidden

{"detail":"Invalid API key."}
===== có key
HTTP/1.1 200 OK

{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

### Exercise 4.2: JWT (`04-api-gateway/production`)

JWT flow: `POST /auth/token` với username/password → server ký token HS256 chứa `sub`, `role`, `exp` (60 phút) bằng `JWT_SECRET` → client gửi `Authorization: Bearer <token>` → `verify_token()` kiểm chữ ký và hạn, không cần tra database mỗi request.

```text
===== lấy token (student/demo123)
{"access_token":"<TOKEN-ĐÃ-CHE>","token_type":"bearer","expires_in_minutes":60,...}
===== gọi /ask bằng token
HTTP/1.1 200 OK
x-content-type-options: nosniff
x-frame-options: DENY

{"question":"Explain JWT","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé.","usage":{"requests_remaining":9,...}}
===== token sai
HTTP/1.1 403 Forbidden

{"detail":"Invalid token."}
```

### Exercise 4.3: Rate limiting

- **Algorithm:** sliding window log — mỗi user một `deque` timestamp, bỏ các timestamp cũ hơn 60s rồi đếm.
- **Limit:** user thường 10 req/phút (`rate_limiter_user`), admin 100 req/phút (`rate_limiter_admin`).
- **Bypass cho admin:** không bypass hẳn mà chọn limiter theo `role` trong JWT: `role == "admin"` → dùng limiter 100 req/phút.

Vòng lặp 20 request bằng token của `student`:

```text
request 1 -> 200
...
request 9 -> 200
request 10 -> 429
--- response đầy đủ của request bị chặn:
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
retry-after: 59

{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
```

(Request đầu tiên ở 4.2 cũng tính vào cửa sổ 60s, nên request thứ 10 của vòng lặp là request thứ 11 → bị chặn.)

### Exercise 4.4: Cost guard

Bản mẫu (`cost_guard.py`): mỗi user $1/ngày, toàn hệ thống $10/ngày; trước khi gọi LLM `check_budget()` trả **402** nếu user hết budget, **503** nếu hết budget toàn cục; cảnh báo khi dùng 80%. Nhược điểm: state nằm trong RAM nên mất khi restart và không chia sẻ được giữa nhiều instance.

Cách tôi làm trong Part 6 (`06-lab-complete/app/cost_guard.py`):

- Ước lượng token (~4 ký tự/token), tính tiền theo giá input/output per 1K token.
- Cộng dồn bằng `INCRBYFLOAT` vào key Redis theo tháng `cost:YYYY-MM`, đặt `EXPIRE` 32 ngày → tự reset đầu tháng, mọi instance dùng chung, restart không mất.
- `check_budget()` gọi **trước** LLM: tổng đã tiêu ≥ `MONTHLY_BUDGET_USD` (mặc định $10) → **402 Payment Required**. `record_cost()` gọi **sau** LLM với số token thực tế.
- Rate limit chặn **tốc độ** (một client spam), cost guard chặn **tổng tiền** (nhiều client hợp lệ cộng lại vẫn có thể đốt hết ngân sách) — cần cả hai.

## Part 5: Scaling & Reliability

_(đang làm)_

## Part 6: Final Project

`python check_production_ready.py` (bản đầy đủ, chạy trong WSL2 Ubuntu + Docker Desktop):

```text
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
```

Chi tiết đo được: image 238 MB, `docker stop` thoát exit code 0 sau 0.9s.

## AI log

| # | Hỏi / giao việc | AI làm gì | Tôi kiểm tra thế nào |
|---|---|---|---|
| 1 | Cài môi trường (WSL2, Docker Desktop, Python) | Claude Code (Claude Opus) hướng dẫn từng bước, chẩn đoán lỗi Docker do ổ C: hết dung lượng | Chạy `docker run hello-world`, `python --version` trong WSL |
| 2 | Part 6: điền các TODO trong `06-lab-complete/` | Claude Code viết `app/*.py`, `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `railway.toml`, `render.yaml` | Chạy `python check_production_ready.py` bản đầy đủ → `PASS 12/12`; đọc lại từng file để giải thích được |
