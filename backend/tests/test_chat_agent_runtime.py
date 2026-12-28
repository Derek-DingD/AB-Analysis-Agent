from unittest.mock import Mock

from backend.services.chat_agent_runtime import ChatAgentRuntime


def test_route_question_type_respects_provider_reply():
    client = Mock()
    client.call_ai.side_effect = ["consulting", "freeform"]
    runtime = ChatAgentRuntime(llm_client=client)
    assert runtime.route_question_type("为什么这次转化率上升了？") == "consulting"
    assert runtime.route_question_type("帮我查一下对照组的样本量") == "freeform"


def test_quality_gate_consulting_allows_short_reply():
    result = ChatAgentRuntime._quality_gate("这是一个短回答。", "consulting", "stop")
    assert result["passed"] is True
    assert "answer_too_short" not in result["fail_reasons"]


def _saved_stats():
    lead = """📊 实验分组对比: A (实验组) vs B (对照组)
📊 【实验指标分析】iPhone 购买人数率 (A vs B)
--- 总体效果 (ATE) ---
| 总计 | iPhone 购买人数率 | 1.5098% (619/41000) | 1.0973% (443/40370) | 0.4124pp | 37.58% | 0.000000 | ✅ 显著 |
--- 维度: 在网时长 ---
| 3年以上 | iPhone 购买人数率 | 1.3696% (475/34681) | 0.9693% (331/34148) | 0.4003pp | 41.30% | 0.000001 | ✅ 显著 |
"""
    end = """
--- 维度: 持机时长 ---
| 3年以上 | iPhone 购买人数率 | 0.8459% (19/2246) | 1.2664% (28/2211) | -0.4204pp | -33.20% | 0.169464 | ❌ 不显著 |
📊 【实验指标分析】实际外呼率 (A vs B)
--- 总体效果 (ATE) ---
| 总计 | 实际外呼率 | 76.0293% (31172/41000) | 73.8370% (29808/40370) | 2.1923pp | 2.97% | 0.000000 | ✅ 显著 |
"""
    return {"stats_output": lead, "full_stats_output": lead + ("\n" * 30001) + end}


def test_lookup_uses_requested_dimension_and_full_saved_rows_without_model():
    model = Mock()
    runtime = ChatAgentRuntime(llm_client=model)
    context = _saved_stats()
    result = runtime.run(
        context=context, user_message="请查持机时长3年以上人群的购买转化率、样本量和显著性", question_type="auto"
    )
    assert result["question_type"] == "stat_lookup"
    assert "0.8459% (19/2246)" in result["answer"]
    assert "1.2664% (28/2211)" in result["answer"]
    assert "p = 0.169464，差异不显著" in result["answer"]
    assert "475/34681" not in result["answer"]
    assert not model.mock_calls

    result = runtime.run(context=context, user_message="请查3年以上人群的购买转化率", question_type="auto")
    assert "持机时长 / 3年以上" in result["answer"]
    assert "在网时长 / 3年以上" in result["answer"]
    assert "请确认" in result["answer"]
    assert not model.mock_calls


def test_insight_buttons_render_saved_evidence_without_classifier():
    model = Mock()
    runtime = ChatAgentRuntime(llm_client=model)
    context = _saved_stats()
    context["report"] = (
        "## 实验结论\n\n**分组设置**　A 组展示「智慧推荐」，B 组按普通流程。\n\n"
        "**业务结论**　A 组 SO 转化率更高。\n\n## 数据结果\n"
    )
    overall = runtime.run(context=context, user_message="整体", question_type="audience_overall")
    segmented = runtime.run(context=context, user_message="细分", question_type="segmented_analysis")
    assert "智慧推荐" in overall["answer"] and "SO 转化率" in overall["answer"]
    assert "p < 0.000001" in overall["answer"]
    assert "组间效果差异检验" in segmented["answer"]
    assert "持机时长 / 3年以上" in segmented["answer"]
    assert not model.mock_calls


def test_attribution_survives_provider_error_and_shows_generation_status():
    model = Mock()
    model.call_chat.return_value = {
        "error": "模型服务返回 HTTP 503。", "status_code": 503,
        "error_type": "http_error", "provider": "openai_compatible",
    }
    runtime = ChatAgentRuntime(llm_client=model)
    result = runtime.run(
        context=_saved_stats(), user_message="A 组外呼率和购买率都更高，外呼差异解释了多少购买提升？", question_type="auto",
    )
    assert result["question_type"] == "risk_attribution"
    model.call_ai.assert_not_called()
    assert "HTTP 503" in result["answer"]
    assert "1.5098%" in result["answer"] and "76.0293%" in result["answer"]
    assert "用户级外呼及购买记录" in result["answer"]
    errors = result["quality_meta"]["model_errors"]
    assert [(error["stage"], error["http_status"]) for error in errors] == [("generation", 503)] * 2


def test_experiment_design_requires_one_changed_variable():
    import json

    model = Mock()
    proposed = dict(
        variable="触达方式", a_level="展现推荐", b_level="沿用普通流程", hypothesis="检验推荐展示能否提升转化",
        primary_metric="购买人数 / 分组样本量", guardrail="投诉率", sample_size_inputs="基线转化率和最小可检测效果",
    )
    rejected = dict(proposed, a_level="展示推荐并增加优惠券")
    model.call_chat.side_effect = [
        {"text": json.dumps(design), "finish_reason": "stop"} for design in (rejected, proposed)
    ]
    runtime = ChatAgentRuntime(llm_client=model)
    result = runtime.run(
        context=_saved_stats(), user_message="基于 3194 的结果，设计下一轮实验。触达方式和优惠只能改一个。", question_type="auto"
    )
    assert result["quality_meta"]["passed"]
    assert result["quality_meta"]["retry_count"] == 1
    assert "两组优惠保持一致" in result["answer"]
    assert "增加优惠券" not in result["answer"]
    model.call_ai.assert_not_called()


def test_chat_api_records_http_status_and_reports_evidence_after_provider_failure(monkeypatch, tmp_path):
    import json
    import sqlite3

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.api.routers.chat import router
    from backend.repositories.sqlite_chat_store import SQLiteChatStore
    from backend.services.chat_service import ChatService

    monkeypatch.setenv("AB_AGENT_API_URL", "https://model.example/v1")
    monkeypatch.setenv("AB_AGENT_MODEL", "test-model")
    monkeypatch.setenv("AB_AGENT_API_KEY", "test-key")
    provider_response = Mock(status_code=503)
    send = Mock(return_value=provider_response)
    monkeypatch.setattr("app.agent.client.client.requests.post", send)

    db_path = tmp_path / "chat.db"
    store = SQLiteChatStore(db_path)
    session_id = store.create_session(
        file="test.csv", report="测试报告", stats_output=_saved_stats()["full_stats_output"]
    )
    app = FastAPI()
    app.state.chat_service = ChatService(store)
    app.include_router(router)
    http = TestClient(app)

    response = http.post("/chat/message", json={
        "session_id": session_id, "message": "A组外呼率和购买率都更高，如何归因？",
    })
    payload = response.json()
    assert response.status_code == 200
    assert payload["quality_meta"]["passed"] is False
    assert payload["quality_meta"]["model_errors"][0]["http_status"] == 503
    assert "1.5098%" in payload["answer"]
    assert "HTTP 503" in payload["answer"]
    assert send.call_count == 2

    with sqlite3.connect(db_path) as connection:
        record = connection.execute("SELECT model_errors_json FROM chat_runs").fetchone()
    assert json.loads(record[0]) == payload["quality_meta"]["model_errors"]


def test_experiment_design_returns_business_draft_after_empty_then_invalid_response():
    model = Mock()
    model.call_chat.side_effect = [
        {
            "error": "模型未返回正文。", "error_type": "empty_response", "reasoning_only": True,
            "usage": {"completion_tokens": 2000},
        },
        {"text": '{"variable":"优惠","a_level":"沿用现有规则"}', "finish_reason": "stop"},
    ]
    runtime = ChatAgentRuntime(llm_client=model)
    context = _saved_stats()
    context["report"] = "**分组设置**　A 组到厅后展示「智慧推荐」，B 组按普通流程办理。"
    result = runtime.run(
        context=context,
        user_message="基于 3194 的结果，设计下一轮实验。触达方式和优惠只能改一个，请写明 A/B 组设置和主指标。",
        question_type="auto",
    )
    assert result["fallback_used"]
    assert "**B 组 · 对照组**　沿用基准优惠规则。" in result["answer"]
    assert "**A 组 · 实验组**　沿用同一基准规则，只额外提供一档固定金额的购机优惠。" in result["answer"]
    assert "两组均在到厅后按同一流程展示「智慧推荐」" in result["answer"]
    assert "**主指标**　iPhone 购买人数率" in result["answer"]
    assert "1.5098%" in result["answer"]
    assert result["usage_meta"]["completion_tokens"] == 2000
    assert [(error["stage"], error["type"]) for error in result["quality_meta"]["model_errors"]] == [
        ("generation", "empty_response"), ("validation", "invalid_design"),
    ]
    assert "四个必填字段" in model.call_chat.call_args.kwargs["messages"][0]["content"]


def test_experiment_draft_respects_explicit_touch_only_request():
    model = Mock()
    model.call_chat.return_value = {"error": "模型服务返回 HTTP 503。", "status_code": 503}
    result = ChatAgentRuntime(llm_client=model).run(
        context=_saved_stats(), user_message="下一轮实验只能改触达方式。", question_type="auto",
    )
    assert "**唯一调整的变量**　触达方式" in result["answer"]
    assert "两组优惠" in result["answer"]
    assert "固定金额的购机优惠" not in result["answer"]


def test_experiment_design_accepts_four_required_fields():
    model = Mock()
    model.call_chat.return_value = {
        "text": '{"variable":"优惠力度","a_level":"固定金额优惠","b_level":"基准优惠","primary_metric":"SO 转化率"}',
        "finish_reason": "stop",
    }
    result = ChatAgentRuntime(llm_client=model).run(
        context=_saved_stats(), user_message="下一轮实验只改优惠。", question_type="auto",
    )
    assert result["quality_meta"]["passed"]
    assert "两组触达方式保持一致" in result["answer"]
    assert "**主指标**　SO 转化率" in result["answer"]
    assert model.call_chat.call_count == 1


def test_model_response_with_reasoning_only_records_output_limit(monkeypatch):
    import json

    from requests import Response

    from app.agent.client.client import AIClient

    provider_response = Response()
    provider_response.status_code = 200
    provider_response._content = json.dumps({
        "choices": [{"message": {"reasoning_content": "内部推理"}, "finish_reason": "length"}],
        "usage": {"completion_tokens": 2200},
    }).encode()
    monkeypatch.setattr("app.agent.client.client.requests.post", Mock(return_value=provider_response))
    client = AIClient(model="test", api_url="https://model.example/v1", api_key="fake")
    result = client.call_chat(messages=[{"role": "user", "content": "测试"}])
    assert result["error_type"] == "output_limit"
    assert result["finish_reason"] == "length"
    assert result["reasoning_only"]
    assert result["usage"]["completion_tokens"] == 2200
    assert "内部推理" not in str(result)
