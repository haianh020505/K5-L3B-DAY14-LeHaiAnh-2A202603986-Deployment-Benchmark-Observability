# Day 14 Lab - Mission Answers

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns found (`01-localhost-vs-production/develop/app.py`)

1. **Hardcode secret** (dòng 17–18): `OPENAI_API_KEY = "sk-..."` và `DATABASE_URL` chứa `admin:password123` nằm thẳng trong code → push lên GitHub là lộ, muốn đổi key phải sửa code.
2. **Không có config management** (dòng 21): `DEBUG = True`, `MAX_TOKENS = 500` cố định, không đổi được theo môi trường dev/staging/prod.
3. **Log bằng `print` và log ra secret** (dòng 33–38): không có level, không có cấu trúc để parse; dòng 34 in luôn API key ra stdout (đã thấy thật trong log bên dưới).
4. **Không có health check** (`GET /health` trả 404): platform không biết agent còn sống để restart, load balancer không biết khi nào route traffic.
5. **Bind `localhost`** (dòng 51): trong container, `localhost` chỉ là chính container → bên ngoài không gọi vào được; phải bind `0.0.0.0`.
6. **Port cứng 8000** (dòng 52): Railway/Render cấp port qua biến `PORT`, cứng port thì health check của platform fail.
7. **`reload=True`** (dòng 53): chế độ dev, theo dõi file, tốn tài nguyên, không dành cho production.
8. **Không xử lý graceful shutdown**: không có lifespan/SIGTERM handler, không đóng kết nối khi bị tắt.

### Exercise 1.2: Chạy bản develop

```text
$ python app.py
$ curl -X POST 'http://localhost:8000/ask?question=Hello'
{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
$ curl -i http://localhost:8000/health
HTTP/1.1 404 Not Found

--- stdout của app:
INFO:     Uvicorn running on http://localhost:8000 (Press CTRL+C to quit)
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this      ← secret bị lộ ra log
[DEBUG] Response: Tôi là AI agent được deploy lên cloud. ...
```

Bản production (chạy `PORT=8001 ENVIRONMENT=production AGENT_API_KEY=... python app.py`):

```text
Uvicorn running on http://0.0.0.0:8001                         ← bind 0.0.0.0, port từ env
POST /ask  → {"question":"Hello","answer":"...","model":"gpt-4o-mini"}
GET /health → {"status":"ok","uptime_seconds":0.3,"version":"1.0.0","environment":"production",...}
GET /ready  → {"ready":true}
SIGTERM    → INFO: Shutting down / Waiting for application shutdown / Application shutdown complete.
```

Nhận xét khi chạy thật: log JSON (`agent_request`, `startup`...) của bản production **không xuất hiện**. Lý do: `config.py` gọi `logging.warning("OPENAI_API_KEY not set ...")` lúc import, việc này tự tạo handler cho root logger, nên `logging.basicConfig(...)` trong `app.py` chạy sau thành no-op (root vẫn ở level WARNING). Sửa bằng `basicConfig(..., force=True)` hoặc cấu hình logging trước khi import config. Ở Part 6 tôi tránh lỗi này bằng logger riêng `agent` có handler và formatter JSON riêng.

### Exercise 1.3: Comparison table

| Feature | Develop | Production | Why Important? |
|---------|---------|------------|----------------|
| Config | Hardcode trong code (`DEBUG = True`, key, DB URL) | Đọc từ env var qua `config.py` (`Settings`), `.env.example` làm mẫu | Đổi cấu hình theo môi trường mà không sửa code (12-factor: config in env) |
| Secrets | `OPENAI_API_KEY` viết thẳng, còn `print` ra log | Lấy từ env, `validate()` bắt buộc `AGENT_API_KEY` khi `ENVIRONMENT=production` (fail fast) | Không lộ key lên Git/log; thiếu secret thì crash ngay lúc start thay vì lỗi lúc chạy |
| Logging | `print()` text tự do | JSON có `event`, không log secret (chỉ log `question_length`) | Log aggregator (Loki, Datadog) parse/lọc được; không rò rỉ dữ liệu |
| Health check | Không có (`/health` 404) | `/health` (liveness) + `/ready` (readiness) + `/metrics` | Platform tự restart khi chết, LB chỉ route vào instance đã sẵn sàng |
| Host binding | `localhost` | `0.0.0.0` (env `HOST`) | Trong container phải bind 0.0.0.0 mới nhận được traffic từ ngoài |
| Port | Cứng `8000` | Env `PORT` | Railway/Render/Cloud Run tự cấp port |
| Reload | `reload=True` luôn | `reload=settings.debug` | Reload chỉ dùng khi dev, tốn tài nguyên ở prod |
| Shutdown | Không xử lý | `lifespan` đóng tài nguyên + handler SIGTERM | Không mất request đang xử lý khi redeploy/scale down |
| Input | `question` qua query param | JSON body, trả 422 nếu thiếu `question` | Query string bị ghi vào access log/proxy log; body có validation rõ ràng |
| CORS | Không cấu hình | `ALLOWED_ORIGINS` từ env | Chỉ cho frontend được phép gọi API |

### Câu hỏi thảo luận

1. **Push key hardcode lên GitHub public?** Bot quét GitHub tìm key trong vài phút → bị dùng chùa, mất tiền; xoá commit vẫn còn trong lịch sử/fork nên phải **revoke key ngay**, không chỉ xoá file.
2. **Vì sao stateless quan trọng khi scale?** Nhiều instance sau load balancer, request kế tiếp có thể vào instance khác; state trong RAM sẽ lệch hoặc mất khi restart → phải đưa state ra Redis/DB (Part 5, Part 6).
3. **Dev/prod parity thực tế:** cùng Dockerfile, cùng phiên bản Redis/Python, cùng cách cấu hình bằng env giữa máy dev và production (ở đây: `docker compose` local dùng đúng image deploy lên Railway), để "chạy được trên máy tôi" cũng chạy được trên cloud.

## Part 2: Docker

### Exercise 2.1: Dockerfile questions (`02-docker/develop/Dockerfile`)

1. **Base image:** `python:3.11`, bản Python đầy đủ (có compiler, header, nhiều tool hệ thống) nên rất nặng.
2. **Working directory:** `/app` (`WORKDIR /app`); các lệnh `COPY`/`RUN`/`CMD` sau đó đều chạy tương đối trong `/app`.
3. **Vì sao COPY `requirements.txt` trước?** Docker cache theo từng layer. Copy riêng requirements rồi `pip install` thì khi chỉ sửa `app.py`, layer cài dependency vẫn dùng cache, rebuild chỉ copy lại code (vài giây thay vì cài lại toàn bộ). Nếu copy toàn bộ code trước thì sửa 1 dòng code cũng làm hỏng cache bước `pip install`.
4. **CMD vs ENTRYPOINT:** `ENTRYPOINT` là chương trình luôn chạy; `CMD` là lệnh/tham số mặc định, bị thay khi truyền lệnh vào `docker run <image> <cmd>`. Kết hợp: `ENTRYPOINT ["uvicorn"]` + `CMD ["app:app"]` → `docker run img other:app` chỉ thay tham số. File này chỉ dùng `CMD ["python", "app.py"]` nên có thể override cả lệnh (vd `docker run -it my-agent:develop bash` để debug).

### Exercise 2.2: Build và run (`docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .` từ repo root)

```text
$ curl -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":0.9,"container":true}
$ docker exec p2dev whoami
root                                          ← bản develop chạy bằng root
```

(App develop nhận `question` qua query param; gửi JSON body như ví dụ trong CODE_LAB sẽ trả 422 `Field required` ở `loc: ["query","question"]`.)

### Exercise 2.3: Multi-stage build và so sánh size

- **Stage 1 (`builder`, `python:3.11-slim`):** cài `gcc`, `libpq-dev`, rồi `pip install --user` dependency vào `/root/.local`. Stage này chỉ để build, không deploy.
- **Stage 2 (`runtime`, `python:3.11-slim` mới):** tạo user `appuser`, chỉ `COPY --from=builder /root/.local` (packages đã cài) + `main.py` + `utils/`, chạy bằng `USER appuser`, có `HEALTHCHECK`, `CMD uvicorn ... --workers 2`.
- **Vì sao nhỏ hơn:** image cuối không chứa gcc, apt cache, pip cache, header build; base `slim` thay vì bản full (~1 GB).

Đo bằng `docker image inspect -f '{{.Size}}'`:

| Image | Base | Size |
|---|---|---|
| `my-agent:develop` | `python:3.11` single-stage | **1667.8 MB** (1,667,783,919 B) |
| `my-agent:advanced` | `python:3.11-slim` multi-stage | **239.8 MB** (239,815,269 B) |
| Chênh lệch | | **giảm 85.6%** (advanced = 14.4% của develop) |

```text
$ docker exec p2adv whoami
appuser                                       ← non-root
$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":0.5,"version":"2.0.0","timestamp":"2026-11-26T16:00:47.947017"}
```

### Exercise 2.4: Docker Compose stack (`02-docker/production/docker-compose.yml`)

```text
              client (curl)
                   │  :80 (và :443)
                   ▼
        ┌──────────────────────┐
        │ nginx (nginx:alpine) │  reverse proxy, limit_req 10r/s burst 20 → 429
        └──────────┬───────────┘
                   │ proxy_pass http://agent_backend (agent:8000)
   network "internal" (bridge) │
                   ▼
        ┌──────────────────────┐
        │ agent (FastAPI,      │  build multi-stage target runtime,
        │ uvicorn 2 workers)   │  KHÔNG publish port ra host
        └─────┬──────────┬─────┘
   redis://redis:6379   http://qdrant:6333
              ▼                 ▼
     ┌─────────────────┐  ┌────────────────────┐
     │ redis:7-alpine  │  │ qdrant v1.9.0      │
     │ volume redis_data│ │ volume qdrant_data │
     └─────────────────┘  └────────────────────┘
```

- 4 service được start: `redis` và `qdrant` lên trước, `agent` chờ cả hai `service_healthy` (`depends_on.condition`), `nginx` lên sau `agent`.
- Giao tiếp qua network nội bộ `internal`, gọi nhau bằng tên service (Docker DNS: `redis`, `qdrant`, `agent`). Chỉ nginx publish port ra host.

```text
$ docker compose -p k5-day14-docker up -d --build
k5-day14-docker-agent-1    Up 2 seconds (health: starting)   8000/tcp
k5-day14-docker-nginx-1    Up 2 seconds                      0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
k5-day14-docker-qdrant-1   Up 13 seconds (healthy)           6333-6334/tcp
k5-day14-docker-redis-1    Up 13 seconds (healthy)           6379/tcp
$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx                                  ← đi qua nginx
{"status":"ok","uptime_seconds":1.1,"version":"2.0.0",...}
$ curl -X POST http://localhost/ask -H "Content-Type: application/json" -d '{"question":"Explain microservices"}'
{"answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
--- nginx log:
connect() failed (111: Connection refused) while connecting to upstream ... "GET /health"   ← lần gọi khi agent chưa lên xong
"POST /ask HTTP/1.1" 200 126 "-" "curl/8.18.0"
```

Log nginx cho thấy lần gọi đầu bị `Connection refused` vì `nginx` chỉ `depends_on: agent` (đã start) chứ không chờ agent **healthy**. Có thể sửa bằng `condition: service_healthy` cho nginx.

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

### Exercise 5.1: Health checks (`05-scaling-reliability/develop/app.py`)

- `/health` (liveness): chỉ trả lời "process còn sống", kèm uptime/version/checks; non-200 → platform restart container.
- `/ready` (readiness): trả **503** khi `_is_ready = False` (đang khởi động hoặc đang shutdown); load balancer dựa vào đó để không route traffic vào.

```text
GET /health → {"status":"ok","uptime_seconds":0.6,"version":"1.0.0","environment":"development",...,"checks":{"memory":{"status":"ok","note":"psutil not installed"}}}
GET /ready  → {"ready":true,"in_flight_requests":1}
```

Tách hai endpoint vì Redis/DB chết thì **không nên restart** container (restart không sửa được Redis) mà chỉ nên ngừng nhận traffic: `/health` vẫn 200, `/ready` 503. Part 6 của tôi làm đúng như vậy (grader kiểm tra bằng cách trỏ `REDIS_URL` vào port chết).

### Exercise 5.2: Graceful shutdown

Gửi `/ask` rồi `kill -TERM` app ngay sau 0.05s:

```text
response của request đang bay: {"answer":"Agent đang hoạt động tốt! (mock response) ..."} [HTTP 200, 3.04s]
exit code app: 0
--- log:
INFO:     Shutting down                                   ← nhận SIGTERM, ngừng nhận request mới
INFO:     127.0.0.1:41258 - "POST /ask?question=Long%20task HTTP/1.1" 200 OK   ← request đang chạy vẫn xong
INFO:     Waiting for application shutdown.
INFO 🔄 Graceful shutdown initiated...                     ← lifespan shutdown: chờ in-flight = 0
INFO ✅ Shutdown complete
INFO:     Finished server process [2216]
```

Request đang xử lý **hoàn thành (200)** dù SIGTERM tới giữa chừng. Uvicorn bắt SIGTERM: đóng socket, chờ request đang chạy (tối đa `timeout_graceful_shutdown=30`), chạy phần shutdown của `lifespan`, rồi thoát với exit code 0. Trong Docker, điều kiện là uvicorn phải là PID 1 (`exec` trong `CMD`) để nhận được SIGTERM, nếu không `docker stop` sẽ đợi 10s rồi SIGKILL.

### Exercise 5.3: Stateless design

`05-scaling-reliability/production/app.py` lưu session vào Redis (`SETEX session:<id>` với TTL 3600s) thay vì dict trong RAM. Lý do: chạy 3 instance thì mỗi instance có RAM riêng; dict trong RAM khiến request sau vào instance khác thì mất lịch sử, restart cũng mất. State nằm ở Redis thì instance nào cũng phục vụ được bất kỳ request nào. Part 6 của tôi cũng không giữ state trong process: rate limit (`rate:*` sorted set) và cost (`cost:YYYY-MM`) đều ở Redis.

### Exercise 5.4: Load balancing (`docker compose -p k5-day14-scaling up -d --scale agent=3`)

```text
k5-day14-scaling-agent-1   Up 22 seconds (healthy)
k5-day14-scaling-agent-2   Up 22 seconds (healthy)
k5-day14-scaling-agent-3   Up 22 seconds (healthy)
k5-day14-scaling-nginx-1   Up 22 seconds
k5-day14-scaling-redis-1   Up 33 seconds (healthy)

10 request POST /chat qua nginx (localhost:8080), đếm theo served_by:
      3 instance-4472c6 redis
      4 instance-8d70db redis
      3 instance-9be2f4 redis
```

Nginx `upstream` chia đều round-robin sang 3 agent (agent không expose port, chỉ vào được qua nginx). Tổng số `POST /chat` trong `docker compose logs agent` cả buổi: agent-1: 5, agent-2: 7, agent-3: 8.

### Exercise 5.5: Test stateless

`python test_stateless.py`:

```text
Request 1: [instance-4472c6]  Q: What is Docker?
Request 2: [instance-9be2f4]  Q: Why do we need containers?
Request 3: [instance-8d70db]  Q: What is Kubernetes?
Request 4: [instance-4472c6]  Q: How does load balancing work?
Request 5: [instance-9be2f4]  Q: What is Redis used for?
Total requests: 5
Instances used: {'instance-9be2f4', 'instance-4472c6', 'instance-8d70db'}
✅ All requests served despite different instances!
--- Conversation History ---
Total messages: 10
✅ Session history preserved across all instances via Redis!
```

Script mẫu không tự kill instance, nên tôi kill thủ công: tạo session, `docker stop` 1 agent, rồi gọi tiếp bằng `session_id` cũ:

```text
session: a5d16e81-597b-41b7-bd29-334d898fd18b
đã docker stop /k5-day14-scaling-agent-1
follow-up 1 -> instance-8d70db turn 3
follow-up 2 -> instance-8d70db turn 4
follow-up 3 -> instance-4472c6 turn 5
follow-up 4 -> instance-8d70db turn 6
history: {'messages': 10, 'count': 10}
```

Mất 1 instance thì nginx chuyển traffic sang 2 instance còn lại, `turn` tăng liên tục, history đủ 10 message → conversation không mất vì state nằm ở Redis.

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
| 3 | Part 4: test API key, JWT, rate limit, cost guard | Claude Code viết script curl, chạy và dán output (token đã che) | Đối chiếu status code 401/200/429/402 với code trong `auth.py`, `rate_limiter.py`, `cost_guard.py` |
| 4 | Part 3: deploy Railway | Claude Code chạy Railway CLI (`init`, `add --database redis`, `variables`, `up`, `domain`), viết `DEPLOYMENT.md`, so sánh `railway.toml` vs `render.yaml` | Tôi đăng nhập Railway; curl URL public; grader `--public-url` 44/44. Key thật chỉ nằm trên Railway |
| 5 | Part 1: tìm anti-pattern, chạy develop vs production | Claude Code đọc code, chỉ số dòng, chạy 2 bản và ghi output; tìm ra log JSON bị mất do `basicConfig` bị gọi sau `logging.warning` | Mở file xem đúng số dòng; tự chạy lại `curl /health` |
| 6 | Part 5: health/ready, graceful shutdown, scale 3, stateless | Claude Code viết script gửi request rồi SIGTERM, scale 3 qua nginx, `docker stop` 1 instance giữa hội thoại | Xem request in-flight vẫn trả 200, exit 0; history vẫn đủ 10 message sau khi 1 instance chết |
| 7 | Part 2: Dockerfile, đo size, compose stack | Claude Code build 2 image, đo size bằng `docker image inspect`, vẽ sơ đồ, test qua nginx | Size lấy từ byte thật (1667.8 MB vs 239.8 MB); nhìn header `Server: nginx` |
| 8 | Part 7 Bước 1: load test, tail latency, eval, sửa KB | Claude Code chạy `load_test.py`/`run_eval.py`, phát hiện lỗi script (port chưa nhả khi restart) và chạy lại; đo CPU để giải thích RPS giảm ở c=100; thêm 2 entry KB | Số trong `BENCHMARK_REPORT.md` khớp `reports/*.json`; eval_v2_fixed 23/23, 0 regression; không sửa `golden_dataset.jsonl` |
| 9 | Part 7 Bước 2: stack observability, Locust, alert | Claude Code sửa lỗi Dockerfile production (`PYTHONUSERBASE`), chạy Locust 1 vs 3 instance, thí nghiệm A–E đo thời gian alert, chụp Grafana/Jaeger/Prometheus | Số trong report khớp `benchmark-results/*.csv`; tự mở Prometheus `/alerts` thấy alert firing; dùng định luật Little để kiểm tra RPS |
