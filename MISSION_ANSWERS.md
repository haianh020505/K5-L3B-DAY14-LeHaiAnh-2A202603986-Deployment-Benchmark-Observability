# Day 14 Lab - Mission Answers

## Part 1: Localhost vs Production

_(đang làm)_

## Part 2: Docker

_(đang làm)_

## Part 3: Cloud Deployment

_(đang làm)_

## Part 4: API Security

_(đang làm)_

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
