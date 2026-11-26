# Deployment Information

## Public URL
https://agent-production-fe244e81.up.railway.app

## Platform
Railway: project `day14-agent`, service `agent` build từ `06-lab-complete/Dockerfile` (theo `06-lab-complete/railway.toml`), cùng project có service `Redis` (template Redis của Railway).

Deploy bằng Railway CLI từ thư mục `06-lab-complete/`:

```bash
railway init --name day14-agent
railway add --database redis
railway add --service agent -v "AGENT_API_KEY=<random 32 ký tự>" -v 'REDIS_URL=${{Redis.REDIS_URL}}' \
  -v ENVIRONMENT=production -v RATE_LIMIT_PER_MINUTE=10 -v MONTHLY_BUDGET_USD=10
railway up --detach --service agent
railway domain --service agent
```

## Test Commands

```bash
BASE=https://agent-production-fe244e81.up.railway.app
```

### Health Check
```bash
curl $BASE/health
# Expected: {"status":"ok"}
curl $BASE/ready
# Expected: 200 (Redis kết nối được)
```

### API Test (with authentication)
```bash
# Không có key → 401
curl -X POST $BASE/ask -H "Content-Type: application/json" -d '{"question": "Hello"}'

# Có key → 200
curl -X POST $BASE/ask \
  -H "X-API-Key: YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"question": "Hello"}'
```

Kết quả thật (2026-11-26):

```text
/health -> 200
/ready -> 200
/ask không key -> 401
/ask có key -> 200
{"question":"Hello","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
```

`python check_production_ready.py --public-url https://agent-production-fe244e81.up.railway.app`:

```text
     ✅ Public URL: GET https://agent-production-fe244e81.up.railway.app/health → 200
  Result: 12/12 tiêu chí đạt · 44/44 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
```

## Environment Variables Set
- `PORT`: Railway tự cấp, app đọc qua `${PORT:-8000}` trong `CMD`
- `REDIS_URL`: tham chiếu `${{Redis.REDIS_URL}}` (mạng nội bộ `redis.railway.internal`)
- `AGENT_API_KEY`: chuỗi ngẫu nhiên, chỉ lưu trên Railway, không có trong repo
- `ENVIRONMENT=production`
- `RATE_LIMIT_PER_MINUTE=10`
- `MONTHLY_BUDGET_USD=10`

## Screenshots
- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)
