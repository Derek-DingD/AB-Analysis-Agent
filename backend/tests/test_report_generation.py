import json
from unittest.mock import patch

import pytest
import requests
from fastapi.testclient import TestClient

from app.agent.agent import ABAgent
from app.agent.client import AIClient
from backend.api.deps import get_analysis_service, get_chat_service
from backend.main import app
from backend.repositories.sqlite_chat_store import SQLiteChatStore
from backend.services import analysis_service
from backend.services.chat_service import ChatService


def _response(status, text=None):
    result = requests.Response()
    result.status_code = status
    result._content_consumed = True
    result._content = (
        json.dumps({"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}).encode()
        if text else b""
    )
    return result


def test_short_model_input_and_all_local_table_rows():
    stats = {
        "total": {
            "A": {"users": 2400, "orders": 320, "clicks": 480, "registrations": 240, "leads": 200},
            "B": {"users": 2400, "orders": 240, "clicks": 420, "registrations": 180, "leads": 160},
        },
        "segments": {
            "分群": {
                f"分段{i}": {
                    "A": {"users": 100, "orders": 12, "clicks": 20, "registrations": 9, "leads": 8},
                    "B": {"users": 100, "orders": 10, "clicks": 18, "registrations": 8, "leads": 7},
                }
                for i in range(1, 24)
            }
        },
    }
    agent = ABAgent(client=AIClient(model="test", api_url="http://localhost:9999/v1", timeout_seconds=600))
    raw, rows = agent.collect_statistics(stats)
    assert len(rows) == 96
    with patch("requests.post", return_value=_response(200, "推理草稿</think>简明解读。")) as post:
        report = agent.generate_report(rows)
    body = post.call_args.kwargs["json"]
    messages = "".join(message["content"] for message in body["messages"])
    assert len(messages) < len(raw) / 5
    assert "分段23" not in messages
    assert "320/2400" in messages
    assert post.call_args.kwargs["timeout"] == 300
    assert report.count("| 分群 / 分段") == 92
    assert report.count("| 总计 ") == 4
    assert "| 分群 / 分段23 | 总SO转化率 | 12.0000% (12/100) | 10.0000% (10/100) | 2.0000pp |" in report
    assert "简明解读。" in report
    assert "推理草稿" not in report


@pytest.mark.parametrize("engine", ["legacy", "graph"])
@pytest.mark.parametrize("failure", ["503", "timeout"])
def test_upload_preserves_statistics_on_model_failure(engine, failure, tmp_path, monkeypatch):
    monkeypatch.setenv("AB_AGENT_API_URL", "https://provider.example/v1")
    monkeypatch.setenv("AB_AGENT_MODEL", "test")
    monkeypatch.setenv("AB_AGENT_API_KEY", "test-secret")
    monkeypatch.setenv("AB_AGENT_TIMEOUT_SECONDS", "600")
    monkeypatch.setattr(analysis_service, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr("app.data.input.reader._get_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("app.data.input.reader._generate_schema_with_llm", lambda _: {"is_irregular": False})
    monkeypatch.setattr("app.agent.agent.save_report_to_archive_and_db", lambda **kwargs: None)
    store = SQLiteChatStore(tmp_path / "reports.db")
    analysis = analysis_service.AnalysisService(store)
    chat = ChatService(store)
    monkeypatch.setitem(app.dependency_overrides, get_analysis_service, lambda: analysis)
    monkeypatch.setitem(app.dependency_overrides, get_chat_service, lambda: chat)
    csv = "Dimension,Segment,A_users,B_users,A_orders,B_orders\n总计,整体,200,240,25,18\n平台,移动端,100,120,15,10\n"
    effect = requests.exceptions.ReadTimeout() if failure == "timeout" else None
    with patch("requests.post", return_value=_response(503), side_effect=effect) as provider:
        api = TestClient(app)
        response = api.post(
            "/api/v1/abagent/analyze", files={"file": ("fixture.csv", csv.encode(), "text/csv")},
            data={"engine": engine},
        )
        assert response.status_code == 200, response.text
        assert response.json()["engine_used"] == engine
        report = response.json()["report"]
        assert "模型解读未生成" in report
        assert ("HTTP 503" if failure == "503" else "模型响应超时") in report
        assert "| 总计 | 总SO转化率 | 12.5000% (25/200) | 7.5000% (18/240) |" in report
        assert "| 平台 / 移动端 | 总SO转化率 |" in report
        session_id = response.json()["session_id"]
        detail = api.get(f"/api/v1/abagent/chat/sessions/{session_id}")
        assert detail.status_code == 200
        assert detail.json()["analysis_context"]["report"] == report
        assert provider.call_count == (2 if engine == "graph" else 1)
        assert provider.call_args.kwargs["timeout"] == 300



@pytest.mark.parametrize("quote,expected", [
    ("到店后由门店终端展示推荐方案", "**补充解读**"),
    ("这一句在上传材料中不存在", "模型未返回可核对的业务解读"),
])
def test_pdf_background_is_selected_and_reference_is_checked(quote, expected):
    agent = ABAgent(client=AIClient(model="test", api_url="http://localhost:9999/v1"))
    stats = {"total": {"A": {"users": 100, "orders": 20}, "B": {"users": 100, "orders": 10}}}
    _, rows = agent.collect_statistics(stats)
    pdf_text = ("冗长的封面文字\n" * 240 + "实验设计\n到店后由门店终端展示推荐方案，测试购买率。\n"
                "【实验结论】旧报告声称 B 组提升，但不代表本次结果。")
    reply = f"【统计结论】\nA 组购买率较高。\n【背景依据】\n「{quote}」\n【业务解读】\n观察门店推荐对应的购买率。"
    with patch("requests.post", return_value=_response(200, reply)) as post:
        report = agent.generate_report(rows, pdf_text=pdf_text)
    messages = post.call_args.kwargs["json"]["messages"]
    assert "到店后由门店终端展示推荐方案" in messages[1]["content"]
    assert "冗长的封面" not in messages[1]["content"]
    assert "旧报告声称" not in messages[1]["content"]
    assert "20.0000% (20/100) 对 10.0000% (10/100)" in report
    assert expected in report
    assert ("观察门店推荐对应的购买率。" in report) == ("补充解读" in expected)
    assert "20.0000% (20/100)" in report



@pytest.mark.parametrize("a_orders,b_orders,expected", [
    (20, 10, "显著高于"),
    (16, 15, "差异未达到统计显著"),
])
def test_conclusion_combines_design_strategy_and_planned_metric_when_model_times_out(a_orders, b_orders, expected):
    agent = ABAgent(client=AIClient(model="test", api_url="http://localhost:9999/v1"))
    stats = {"total": {
        "A": {"users": 100, "orders": a_orders, "外呼接通人数": 45},
        "B": {"users": 100, "orders": b_orders, "外呼接通人数": 30},
    }}
    _, rows = agent.collect_statistics(stats)
    pdf = (
        "Sales provide and upload\nDesign Template\n"
        "Primary metrics: Total SO 转化率\n"
        "Hypothesis: 实验设计说明\n"
        "两组使用相同的进店流程。A组用户到店后看到“图书推荐”；B组用户到店后按照普通流程办理。\n"
        "Apple Confidential\n【实验结论】旧报告数据"
    )
    with patch("requests.post", side_effect=requests.exceptions.ReadTimeout):
        report = agent.generate_report(rows, pdf_text=pdf)
    conclusion, tables = report.split("## 数据结果")
    assert conclusion.startswith("## 实验结论\n\n**分组设置**")
    assert "A 组到店后看到“图书推荐”。B 组到店后按照普通流程办理。" in conclusion
    assert "**业务结论**　到店后看到「图书推荐」的 A 组，**SO 转化率**" in conclusion
    assert expected in conclusion
    assert "外呼接通人数率" not in conclusion and "外呼接通人数率" in tables
    assert "旧报告" not in report
    assert "模型响应超时" not in conclusion and "模型响应超时" in tables
