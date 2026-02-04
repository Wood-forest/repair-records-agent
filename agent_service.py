# agent_service.py (方案A：只抽取+校验+重试，不入库)
import os
import json
import re
from dotenv import load_dotenv

from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import StateGraph, END


def build_extract_prompt(text: str, feedback: str | None = None) -> str:
    fb = ""
    if feedback:
        fb = f"\n【修正意见】{feedback}\n请修正后重新输出。\n"

    return f"""
你是一个信息抽取系统。请从维修文本中抽取字段，并严格输出 JSON（不要解释）。

字段：
- vin: 车辆VIN(字符串，可为 null)
- car_model: 车型（字符串，可为 null)
- plate: 车牌（字符串，可为 null)
- mileage_km: 行驶里程（整数，可为 null)
- work_items: 维修项目数组（字符串列表，不能为空数组就返回空数组）
- total_cost: 总费用（整数，单位“元”，可为 null)

规则：
- 数字不要带单位
- 找不到填 null
- 只输出 JSON（不要 Markdown，不要多余文本）

{fb}

文本：
{text}
"""


def _clean_work_items(items: list) -> list[str]:
    cleaned: list[str] = []
    for x in items:
        if x is None:
            continue
        s = str(x).strip()
        if not s:
            continue
        s = re.sub(r"^\s*\d+\s*[\.\、\)\-]\s*", "", s)
        cleaned.append(s)
    return cleaned


def verify_data(data: dict) -> tuple[bool, str]:
    if not isinstance(data, dict):
        return False, "输出不是 JSON 对象"

    required = ["vin", "car_model", "plate", "mileage_km", "work_items", "total_cost"]
    for k in required:
        if k not in data:
            return False, f"缺少字段: {k}"

    if not data.get("vin") and not data.get("plate"):
        return False, "vin 和 plate 不能同时为 null（至少提供一个用于关联车辆）"

    if data["mileage_km"] is not None:
        if not isinstance(data["mileage_km"], int) or data["mileage_km"] <= 0:
            return False, "mileage_km 必须是正整数"

    if not isinstance(data["work_items"], list):
        return False, "work_items 必须是数组"

    if data["total_cost"] is not None:
        if not isinstance(data["total_cost"], int) or data["total_cost"] <= 0:
            return False, "total_cost 必须是正整数（元）"

    return True, ""


def build_agent():
    llm = ChatOpenAI(
        model=os.environ.get("OPENAI_MODEL", "glm-4.6"),
        temperature=0,
        base_url=os.environ["OPENAI_API_BASE"],
        api_key=os.environ["OPENAI_API_KEY"],
    )

    MAX_RETRY = int(os.environ.get("MAX_RETRY", "3"))

    def extract_node(state: dict) -> dict:
        prompt = build_extract_prompt(state["raw_text"], state.get("feedback"))

        resp = llm.invoke([
            SystemMessage(content="You are a strict JSON generator."),
            HumanMessage(content=prompt),
        ]).content.strip()

        new = dict(state)
        new["raw_output"] = resp

        try:
            data = json.loads(resp)
            if isinstance(data, dict) and isinstance(data.get("work_items"), list):
                data["work_items"] = _clean_work_items(data["work_items"])
            new["result"] = data
            new["parse_error"] = None
        except Exception as e:
            new["result"] = None
            new["parse_error"] = f"JSON 解析失败: {e}"

        return new

    def verify_node(state: dict) -> dict:
        new = dict(state)

        if state.get("parse_error"):
            new["valid"] = False
            new["feedback"] = state["parse_error"]
            return new

        ok, msg = verify_data(state["result"])
        new["valid"] = ok
        new["feedback"] = msg if not ok else None
        return new

    def retry_node(state: dict) -> dict:
        new = dict(state)
        new["retry"] = state.get("retry", 0) + 1
        return new

    def route(state: dict) -> str:
        if state.get("valid"):
            return "end"
        if state.get("retry", 0) >= MAX_RETRY:
            return "end"
        return "retry"

    g = StateGraph(dict)
    g.add_node("extract", extract_node)
    g.add_node("verify", verify_node)
    g.add_node("retry", retry_node)

    g.set_entry_point("extract")
    g.add_edge("extract", "verify")
    g.add_conditional_edges("verify", route, {"retry": "retry", "end": END})
    g.add_edge("retry", "extract")

    return g.compile()


load_dotenv()
for k in ["OPENAI_API_BASE", "OPENAI_API_KEY"]:
    if not os.environ.get(k):
        raise RuntimeError(f"{k} 未设置（检查 .env）")

APP = build_agent()


def run_agent(raw_text: str) -> dict:
    init_state = {
        "raw_text": raw_text,
        "retry": 0,
        "feedback": None,
        "valid": False,
        "result": None,
        "raw_output": None,
        "parse_error": None,
    }
    return APP.invoke(init_state)
