# Repair Records Agent + FastAPI + Postgres (Demo)

一个最小可用的 Demo：  
输入一段“维修文本” → 通过 LLM 抽取结构化 JSON → 校验 → 写入本地 Postgres → 提供 timeline/summary 查询 API。

# 汽车维修记录 Agent · FastAPI · Postgres（Demo）

这是一个 **最小可用的 AI Agent 后端 Demo**：

> 输入一段「汽车维修文本」 →  
> 通过 **线上 LLM** 抽取结构化 JSON →  
> 进行规则校验（verifier） →  
> 写入 **本地 Postgres** →  
> 提供维修时间轴（timeline）与统计汇总（summary）接口。

该项目用于验证 **Agent + 后端服务 + 数据存储** 的完整工程链路。

---

## 功能概览（Features）

- **POST /ingest**
  - 输入原始维修文本（raw_text）
  - Agent 调用 LLM 抽取结构化字段
  - 进行 schema / 业务规则校验
  - 仅在校验通过时写入数据库

- **GET /timeline**
  - 按时间倒序返回某辆车的维修记录列表
  - 支持 vin / plate 查询

- **GET /summary**
  - 返回：
    - 最近一次维修
    - 最近 N 天维修次数
    - 最近 N 天总花费（分）

- **架构特点**
  - 本地 Postgres（稳定、低延迟）
  - 线上 LLM（不占本地算力）
  - Agent 与 DB 解耦（方案 A：API 入库）

---

## 项目结构

```text
.
├── api_server.py         # FastAPI 服务：ingest / timeline / summary
├── agent_service.py      # Agent：抽取 + 校验 + 重试（不直接入库）
└── repair_db_skill.py    # DB Skill：建表 / 入库 / 查询（SQLAlchemy）


---
## 创建.env文件

# 本地 Postgres
DATABASE_URL=postgresql+psycopg2://repair:repair_pw@127.0.0.1:5432/repair_db

# 线上 LLM（OpenAI 兼容）
OPENAI_API_BASE=https://api.openai.com/v1
OPENAI_API_KEY=YOUR_API_KEY
OPENAI_MODEL=glm-4.6

# 防止请求长时间卡住
OPENAI_TIMEOUT=30

# Agent 最大重试次数
MAX_RETRY=3

##检查
curl http://127.0.0.1:8000/health

##写入维修记录（/ingest）
curl -X POST http://127.0.0.1:8000/ingest \
  -H 'Content-Type: application/json' \
  -d '{
    "raw_text": "2025.1.12 到店\nVIN:LDC613P23A1234567\n车型:本田CRV 2019款\n车牌:粤B·A23X9\n里程:48213km\n维修项目：\n1. 更换机油+机滤\n2. 更换火花塞4支\n3. 清洗节气门\n合计:￥745"
  }'

##查询维修时间轴（/timeline）
curl "http://127.0.0.1:8000/timeline?vin=LDC613P23A1234567&limit=20"

##查询维修汇总（/summary）
curl "http://127.0.0.1:8000/summary?vin=LDC613P23A1234567&days=180"


