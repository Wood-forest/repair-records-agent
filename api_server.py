import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from repair_db_skill import (
    init_db,
    save_repair_event,
    get_vehicle_timeline,
    get_vehicle_summary,
)

# ✅ 新增：引入 agent 的入口函数
from agent_service import run_agent

load_dotenv()

app = FastAPI(title="Repair Records API", version="0.1.0")

# ✅ 建议：fail-fast（否则数据库 URL 为空时你会后面才发现）
DATABASE_URL = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL 未设置（检查 .env）")

# 全局 engine（Demo 足够；更严谨可做 lifespan 管理）
ENGINE = init_db(DATABASE_URL)


# --------- Request/Response Models ---------

# ✅ 新增：IngestRequest（你 /ingest 用到了但没定义）
class IngestRequest(BaseModel):
    raw_text: str = Field(..., min_length=1, description="Raw repair text")


class SaveEventRequest(BaseModel):
    # 你从 agent/verifier 得到的结构化结果（原样入库）
    record: Dict[str, Any] = Field(..., description="Verified structured record JSON")
    raw_text: Optional[str] = Field(None, description="Optional original raw text (success case)")
    # 可选：事件时间（如果你未来能抽出来，就传 ISO8601）
    event_time: Optional[datetime] = Field(None, description="Optional event time (ISO8601)")


class SaveEventResponse(BaseModel):
    vehicle_id: str
    event_id: str


class TimelineItem(BaseModel):
    event_id: str
    event_time: Optional[datetime]
    odometer_km: Optional[int]
    work_items: Any
    total_cost_cents: Optional[int]
    created_at: datetime


# --------- Routes ---------
@app.get("/health")
def health():
    return {"ok": True}


@app.post("/ingest")
def ingest(payload: IngestRequest):
    # 1. 跑 Agent
    try:
        final = run_agent(payload.raw_text)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Agent failed: {e}")

    # 2. 失败
    if not final.get("valid"):
        return {
            "ok": False,
            "error": "extract/verify failed",
            "feedback": final.get("feedback"),
            "raw_output": final.get("raw_output"),
            "retry": final.get("retry"),
        }

    # 3. 成功 → 入库
    try:
        out = save_repair_event(
            final["result"],
            engine=ENGINE,
            raw_text=payload.raw_text,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"DB write failed: {e}")

    # 4. 返回给前端
    return {
        "ok": True,
        "vehicle_id": out["vehicle_id"],
        "event_id": out["event_id"],
        "data": final["result"],
    }


@app.get("/timeline", response_model=List[TimelineItem])
def timeline(
    vin: Optional[str] = Query(None, description="VIN (preferred)"),
    plate: Optional[str] = Query(None, description="Plate number (fallback)"),
    limit: int = Query(50, ge=1, le=200),
):
    """
    获取维修时间轴（倒序）。vin/plate 二选一，vin 优先。
    """
    if not vin and not plate:
        raise HTTPException(status_code=400, detail="vin or plate is required")

    try:
        items = get_vehicle_timeline(vin=vin, plate=plate, limit=limit, engine=ENGINE)
        return items
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Query failed: {e}")


@app.get("/summary")
def summary(
    vin: Optional[str] = Query(None, description="VIN (preferred)"),
    plate: Optional[str] = Query(None, description="Plate number (fallback)"),
    days: int = Query(180, ge=1, le=3650),
):
    """
    获取车辆汇总：
    - 最近一次维修
    - 最近 N 天总花费（分）与次数
    """
    if not vin and not plate:
        raise HTTPException(status_code=400, detail="vin or plate is required")

    try:
        data = get_vehicle_summary(vin=vin, plate=plate, days=days, engine=ENGINE)
        if data is None:
            return {"found": False, "data": None}
        return {"found": True, "data": data}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Query failed: {e}")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api_server:app", host="0.0.0.0", port=8000, reload=True)
