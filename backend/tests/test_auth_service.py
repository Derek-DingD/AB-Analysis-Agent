import json
from unittest.mock import patch

import requests
from fastapi.testclient import TestClient

from app.agent.client import AIClient
from backend.main import app

PREFIX = "/api/v1/abagent"


def mock_response(status, body, content_type="application/json"):
    response = requests.Response()
    response.status_code = status
    response.headers["Content-Type"] = content_type
    response._content = body
    response._content_consumed = True
    return response


def test_model_validation_has_no_fake_success_or_key_leak(monkeypatch):
    monkeypatch.setenv("AB_AGENT_API_URL", "https://provider.example/v1")
    monkeypatch.setenv("AB_AGENT_MODEL", "example-model")
    monkeypatch.delenv("AB_AGENT_API_KEY", raising=False)
    monkeypatch.setattr(app.state.auth_service, "_last_probe", None)
    http = TestClient(app)
    status = http.get(f"{PREFIX}/api-status").json()
    assert status["state"] == "unconfigured"
    assert status["missing_requirements"] == ["AB_AGENT_API_KEY"]

    monkeypatch.setenv("AB_AGENT_API_KEY", "test-secret")
    with patch("requests.post", return_value=mock_response(401, b'{"error":"test-secret"}')) as post:
        status = http.post(f"{PREFIX}/validate-api").json()
        assert status["state"] == "error"
        assert "401" in status["message"]
        assert "test-secret" not in str(status)
        assert post.call_args.args[0] == "https://provider.example/v1/chat/completions"
        assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer test-secret"

    body = {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}], "usage": {"total_tokens": 10}}
    with patch("requests.post", return_value=mock_response(200, json.dumps(body).encode())):
        assert http.post(f"{PREFIX}/validate-api").json()["state"] == "ok"
        assert http.get(f"{PREFIX}/api-status").json()["ok"]


def test_validation_reports_madmodel_unknown_model_even_with_http_200(monkeypatch):
    monkeypatch.setenv("AB_AGENT_API_URL", "https://madmodel.cs.tsinghua.edu.cn/v1")
    monkeypatch.setenv("AB_AGENT_MODEL", "unavailable-model")
    monkeypatch.setenv("AB_AGENT_API_KEY", "test-secret")
    monkeypatch.setattr(app.state.auth_service, "_last_probe", None)
    body = json.dumps({"success": False, "status": 10001, "message": "模型不存在", "data": None}).encode()
    with patch("requests.post", return_value=mock_response(200, body)):
        status = TestClient(app).post(f"{PREFIX}/validate-api").json()
    assert status["state"] == "error"
    assert "模型不存在" in status["message"]
    assert "AB_AGENT_MODEL" in status["message"]


def test_stream_reads_utf8_and_ignores_empty_choices():
    frames = [
        {"choices": [{"delta": {"content": "实验"}}]},
        {"choices": []},
        {"choices": [{"delta": {"content": "结果"}, "finish_reason": "stop"}]},
    ]
    body = "".join(f"data: {json.dumps(frame, ensure_ascii=False)}\n\n" for frame in frames)
    response = mock_response(200, (body + "data: [DONE]\n\n").encode(), "text/event-stream")
    client = AIClient(model="mock-model", api_url="http://127.0.0.1:9999/v1")
    with patch("requests.post", return_value=response):
        result = client.call_chat(messages=[{"role": "user", "content": "问题"}], stream=True)
        assert "".join(result) == "实验结果"


def test_analysis_and_followup_use_configured_model(tmp_path, monkeypatch):
    from backend.repositories.sqlite_chat_store import SQLiteChatStore
    from backend.services import analysis_service
    from backend.services.chat_service import ChatService

    monkeypatch.setenv("AB_AGENT_API_URL", "https://provider.example/v1")
    monkeypatch.setenv("AB_AGENT_MODEL", "example-model")
    monkeypatch.setenv("AB_AGENT_API_KEY", "test-secret")
    monkeypatch.setattr(analysis_service, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr("app.data.input.reader._get_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("app.agent.agent.save_report_to_archive_and_db", lambda **kwargs: None)
    store = SQLiteChatStore(tmp_path / "sessions.db")
    monkeypatch.setattr(app.state, "analysis_service", analysis_service.AnalysisService(store))
    monkeypatch.setattr(app.state, "chat_service", ChatService(store))
    http = TestClient(app)
    csv_data = "Dimension,Segment,A_users,B_users,A_orders,B_orders\n总计,整体,1000,1000,80,60\n"

    def provider(url, **options):
        assert url == "https://provider.example/v1/chat/completions"
        assert options["json"]["model"] == "example-model"
        assert options["headers"]["Authorization"] == "Bearer test-secret"
        system = options["json"]["messages"][0]["content"]
        if "data extraction expert" in system:
            text = '{"is_irregular": false}'
        elif "深度业务咨询" in system:
            text = "分析时首先核对两组的入组人数和订单数。"
        else:
            assert "A/B" in system
            text = "【实验结论】合成数据实验报告。"
        content = {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}
        return mock_response(200, json.dumps(content).encode())

    with patch("requests.post", side_effect=provider) as post:
        report = http.post(
            f"{PREFIX}/analyze", files={"file": ("synthetic.csv", csv_data.encode(), "text/csv")},
            data={"parsing_policy": "strict", "engine": "graph"},
        )
        assert report.status_code == 200, report.text
        assert "合成数据实验报告" in report.json()["report"]
        assert report.json()["engine_used"] == "graph"
        reply = http.post(
            f"{PREFIX}/chat/message",
            json={"session_id": report.json()["session_id"], "message": "怎么理解结果？", "question_type": "consulting"},
        )
        assert reply.status_code == 200, reply.text
        assert "入组人数和订单数" in reply.json()["answer"]
        assert post.call_count >= 2

    def rejected_provider(*args, **kwargs):
        return mock_response(401, b'{"error":"test-secret"}')

    uploaded = set((tmp_path / "uploads").iterdir())
    with patch("requests.post", side_effect=rejected_provider):
        failed = http.post(
            f"{PREFIX}/analyze", files={"file": ("synthetic.csv", csv_data.encode(), "text/csv")},
            data={"engine": "graph"},
        )
    assert failed.status_code == 502
    assert "test-secret" not in failed.text
    assert set((tmp_path / "uploads").iterdir()) == uploaded
