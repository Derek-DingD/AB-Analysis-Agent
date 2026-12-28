import json
import sqlite3

import pytest
import requests
from fastapi.testclient import TestClient

from app.agent.agent import ABAgent
from backend.api.deps import get_analysis_service, get_chat_service
from backend.api.routers.experiments import get_workbench
from backend.main import app
from backend.repositories.experiment_store import ExperimentStore
from backend.repositories.sqlite_chat_store import SQLiteChatStore
from backend.services import analysis_service
from backend.services.chat_service import ChatService
from backend.services.experiment_service import ExperimentService

PREFIX = "/api/v1/abagent"
CSV = "Dimension,Segment,A_users,B_users,A_orders,B_orders\n总计,整体,200,240,18,30\n"
SOURCE_REPORT = "**分组设置**　A 组到厅后展示「智慧推荐」。B 组按普通流程。"


@pytest.mark.parametrize(("idea", "variable"), [
    ("测试免息分期是否提高购买转化", "优惠"),
    ("增加小红书投放", "触达方式"),
    ("增加门店内赠礼", "触达方式"),
    ("改变优惠信息的展示内容", "界面与体验"),
    ("调整库存数量", "库存"),
    ("改变活动机制", "活动方案"),
    ("增加培训课程", "销售培训"),
    ("开展店员技能竞赛", "销售激励"),
])
def test_extended_variable_review_draft_and_confirmation(workbench, idea, variable):
    client, _ = workbench
    response = client.post(f"{PREFIX}/experiment-ideas/reviews", json={"idea": idea})
    assert response.status_code == 201, response.text
    review = response.json()
    assert review["variable"] == variable
    response = client.post(f"{PREFIX}/experiment-plans/draft", json={"idea_review_id": review["review_id"]})
    assert response.status_code == 200, response.text
    plan = response.json()["plan"]
    assert plan["variable"] == variable
    confirmed = client.post(f"{PREFIX}/experiment-plans", json={**plan, "idea_review_id": review["review_id"]})
    assert confirmed.status_code == 201, confirmed.text
    assert confirmed.json()["variable"] == variable


def test_extended_variables_respect_explicit_choice_and_fixed_conditions():
    from backend.services.idea_review_service import _variable

    assert _variable("优惠不变，调整页面布局", "") == "界面与体验"
    assert _variable("库存保持不变，开展店员奖励", "") == "销售激励"
    assert _variable("会员权益不变，增加短信推送", "") == "触达方式"
    assert _variable("调整库存并增加销售培训", "") is None
    assert _variable("调整库存并增加销售培训", "只改库存") == "库存"
    assert _variable("增加培训课程", "只改销售激励", {"variable": "销售培训"}) == "销售激励"


@pytest.fixture
def workbench(tmp_path, monkeypatch):
    monkeypatch.setenv("AB_AGENT_API_URL", "https://provider.example/v1")
    monkeypatch.setenv("AB_AGENT_MODEL", "test")
    monkeypatch.setenv("AB_AGENT_API_KEY", "test-key")
    monkeypatch.setattr(analysis_service, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr("app.data.input.reader._get_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("app.data.input.reader._generate_schema_with_llm", lambda _: {"is_irregular": False})
    monkeypatch.setattr("app.agent.agent.save_report_to_archive_and_db", lambda **kwargs: None)
    store = SQLiteChatStore(tmp_path / "chat.db")
    experiment_store = ExperimentStore(store.db_path)
    chat = ChatService(store)
    analysis = analysis_service.AnalysisService(store, experiment_store)
    experiments = ExperimentService(store, experiment_store)
    monkeypatch.setitem(app.dependency_overrides, get_chat_service, lambda: chat)
    monkeypatch.setitem(app.dependency_overrides, get_analysis_service, lambda: analysis)
    monkeypatch.setitem(app.dependency_overrides, get_workbench, lambda: experiments)
    stats, _ = ABAgent().collect_statistics({
        "total": {"A": {"users": 200, "orders": 18}, "B": {"users": 240, "orders": 30}}
    })
    source_id = store.create_session(file="3194-fixture.csv", report=SOURCE_REPORT, stats_output=stats)
    return TestClient(app), source_id


def read_draft(client, source_id):
    draft = client.post(f"{PREFIX}/experiment-plans/draft", json={"source_session_id": source_id})
    assert draft.status_code == 200, draft.text
    data = draft.json()
    assert data["source"]["file"] == "3194-fixture.csv"
    assert data["plan"]["control_group"] == "B"
    assert data["plan"]["b_level"] == "沿用现行优惠"
    assert data["plan"]["fixed_value"] == "到厅后展示「智慧推荐」"
    assert data["plan"]["primary_metric"] == "总SO转化率"
    assert data["references"][0]["id"] == "3037"
    return data["plan"]


def provider_message(content):
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}).encode()
    return response


def test_experiment_design_versions_and_model_validation(workbench, monkeypatch):
    client, source_id = workbench
    plan = read_draft(client, source_id)
    confirmation = {"source_session_id": source_id, "request_id": "confirm-v1", **plan}
    rejected = client.post(f"{PREFIX}/experiment-plans", json={**confirmation, "b_level": plan["a_level"]})
    assert rejected.status_code == 422
    first = client.post(f"{PREFIX}/experiment-plans", json=confirmation)
    assert first.status_code == 201
    assert client.post(f"{PREFIX}/experiment-plans", json=confirmation).json() == first.json()
    second = client.post(f"{PREFIX}/experiment-plans", json={
        **confirmation, "a_level": "增加一档购机优惠", "request_id": "confirm-v2", "parent_plan_id": first.json()["plan_id"],
    }).json()
    assert second["experiment_id"] == first.json()["experiment_id"]
    assert second["version"] == 2
    list_result = client.get(f"{PREFIX}/experiment-plans").json()["plans"]
    assert len(list_result) == 2
    assert list_result[-1]["a_level"] == plan["a_level"]

    proposal = {"variable": "优惠", "a_level": "增加固定购机优惠", "b_level": "使用基准优惠",
                "primary_metric": plan["primary_metric"]}
    monkeypatch.setattr("app.agent.client.client.requests.post", lambda *args, **kw: provider_message(json.dumps(proposal)))
    suggested = client.post(f"{PREFIX}/experiment-plans/draft", json={
        "source_session_id": source_id, "variable": "优惠", "current_plan": plan, "use_model": True,
    }).json()
    assert suggested["model_status"] == "model"
    assert suggested["plan"]["a_level"] == proposal["a_level"]
    assert suggested["plan"]["fixed_value"] == plan["fixed_value"]
    proposal["a_level"] = "新增短信渠道并增加优惠"
    refused = client.post(f"{PREFIX}/experiment-plans/draft", json={
        "source_session_id": source_id, "variable": "优惠", "current_plan": plan, "use_model": True,
    }).json()
    assert refused["plan"] == plan
    assert "未通过" in refused["model_status"]


@pytest.mark.parametrize("engine", ["legacy", "graph"])
def test_plan_result_upload_preserves_correct_arms_and_baseline_matching(workbench, monkeypatch, engine):
    client, source_id = workbench
    plan = {**read_draft(client, source_id), "population": "模拟样本"}
    monkeypatch.setattr("app.agent.client.client.requests.post",
                        lambda *args, **kwargs: provider_message("完整的简短统计解读。"))

    def create_and_analyze(*, link_source=True):
        confirmed = client.post(f"{PREFIX}/experiment-plans",
                                json={**plan, "source_session_id": source_id if link_source else None}).json()
        reply = client.post(f"{PREFIX}/analyze", files={"file": ("result.csv", CSV)},
                            data={"engine": engine, "experiment_plan_id": confirmed["plan_id"]})
        assert reply.status_code == 200, reply.text
        return confirmed, reply.json()

    _, prior = create_and_analyze(link_source=False)
    saved_plan, result = create_and_analyze()
    assert result["engine_used"] == engine
    assert result["experiment_plan"]["plan_id"] == saved_plan["plan_id"]
    assert "| 总计 | 总SO转化率 | 9.0000% (18/200) | 12.5000% (30/240) | -3.5000pp |" in result["report"]

    session = client.get(f"{PREFIX}/chat/sessions/{result['session_id']}").json()
    assert session["experiment_plan_id"] == saved_plan["plan_id"]
    baselines = client.get(f"{PREFIX}/chat/sessions/{result['session_id']}/baselines").json()
    assert baselines["current"]["control"] == "B"
    assert baselines["current"]["treatment"] == "A"
    assert baselines["matched"][0]["session_id"] == prior["session_id"]
    assert baselines["source_reference"]["session_id"] == source_id

    invalid = client.post(f"{PREFIX}/analyze",
                          files={"file": ("invalid.csv", CSV.replace("orders", "clicks"))},
                          data={"engine": engine, "experiment_plan_id": saved_plan["plan_id"]})
    assert invalid.status_code == 422
    archived = client.get(f"{PREFIX}/experiment-plans").json()["plans"]
    assert next(item for item in archived if item["plan_id"] == saved_plan["plan_id"])["latest_session_id"] == result["session_id"]


PHONE_CLEANING_IDEA = "相同触达方式下，提供清洗手机服务是否能够提升销量？"


@pytest.mark.parametrize("mode", ["generic", "both_offer", "invented_price", "invented_fee", "provider_error"])
def test_explicit_service_idea_keeps_concrete_levels_on_model_failure(workbench, monkeypatch, mode):
    client, source_id = workbench
    plan = {**read_draft(client, source_id), "idea": PHONE_CLEANING_IDEA}
    responses = {
        "generic": ("沿用现行优惠", "增加固定金额的购机优惠"),
        "both_offer": ("提供清洗手机服务", "额外提供清洗手机服务"),
        "invented_price": ("不提供手机清洗服务", "免费提供手机清洗服务"),
        "invented_fee": ("不提供手机清洗服务", "提供手机清洗服务并收费 20 元"),
    }
    if mode == "provider_error":
        provider_reply = requests.Response()
        provider_reply.status_code = 503
        provider_reply._content_consumed = True
    else:
        a_level, b_level = responses[mode]
        provider_reply = provider_message(json.dumps({
            "variable": "优惠", "a_level": b_level, "b_level": a_level,
            "primary_metric": plan["primary_metric"],
        }, ensure_ascii=False))

    def provider(*args, **kwargs):
        assert "清洗手机服务" in kwargs["json"]["messages"][-1]["content"]
        return provider_reply

    monkeypatch.setattr("app.agent.client.client.requests.post", provider)
    response = client.post(f"{PREFIX}/experiment-plans/draft", json={
        "source_session_id": source_id, "current_plan": plan, "use_model": True,
    })
    assert response.status_code == 200, response.text
    suggested = response.json()
    assert "已按 Idea 生成" in suggested["model_status"]
    assert "不额外提供「清洗手机服务」" in suggested["plan"]["b_level"]
    assert "额外提供「清洗手机服务」" in suggested["plan"]["a_level"]
    assert "记录用户是否接受" in suggested["plan"]["a_level"]
    assert "免费" not in suggested["plan"]["a_level"]
    assert suggested["plan"]["fixed_value"] == plan["fixed_value"]
    assert suggested["plan"]["primary_metric"] == plan["primary_metric"]


def test_explicit_service_idea_accepts_specific_model_levels(workbench, monkeypatch):
    client, source_id = workbench
    plan = {**read_draft(client, source_id), "idea": PHONE_CLEANING_IDEA}
    proposal = {"variable": "优惠", "b_level": "现行流程，不提供手机清洗服务",
                "a_level": "办理完成前主动提供清洗手机服务，登记是否接受", "primary_metric": "总SO转化率"}
    monkeypatch.setattr("app.agent.client.client.requests.post",
                        lambda *args, **kw: provider_message(json.dumps(proposal)))
    suggested = client.post(f"{PREFIX}/experiment-plans/draft", json={
        "source_session_id": source_id, "current_plan": plan, "use_model": True,
    }).json()
    assert suggested["model_status"] == "model"
    assert suggested["plan"]["a_level"] == proposal["a_level"]


def test_service_idea_preserves_fixed_touch_and_explicit_free_condition(workbench, monkeypatch):
    client, source_id = workbench

    def no_model(*args, **kwargs):
        pytest.fail("the model should not run when the selected variable conflicts with a fixed touch")

    monkeypatch.setattr("app.agent.client.client.requests.post", no_model)
    draft = client.post(f"{PREFIX}/experiment-plans/draft", json={
        "source_session_id": source_id, "idea": "固定触达方式，免费提供手机检测服务能否提升销量？",
    }).json()
    assert "额外免费提供「手机检测服务」" in draft["plan"]["a_level"]
    conflict = client.post(f"{PREFIX}/experiment-plans/draft", json={
        "source_session_id": source_id, "current_plan": {**draft["plan"], "variable": "触达方式"},
        "use_model": True,
    }).json()
    assert "请先选择「优惠 / 服务权益」" in conflict["model_status"]
    assert conflict["plan"]["variable"] == "触达方式"


def test_existing_unversioned_arm_roles_keep_a_as_control(workbench, monkeypatch):
    client, source_id = workbench
    plan = read_draft(client, source_id)
    response = client.post(f"{PREFIX}/experiment-plans", json={
        **plan, "source_session_id": source_id, "control_group": "A",
        "a_level": plan["b_level"], "b_level": plan["a_level"],
    })
    assert response.status_code == 201
    old_id = response.json()["plan_id"]
    experiments = client.app.dependency_overrides[get_workbench]()
    with sqlite3.connect(experiments.store.db_path) as db:
        original = json.loads(db.execute(
            "SELECT plan_json FROM confirmed_experiment_plans WHERE plan_id=?", (old_id,)
        ).fetchone()[0])
        original.pop("control_group")
        db.execute("UPDATE confirmed_experiment_plans SET plan_json=? WHERE plan_id=?",
                   (json.dumps(original), old_id))

    old_plan = client.get(f"{PREFIX}/experiment-plans").json()["plans"][0]
    assert old_plan["control_group"] == "A"
    assert old_plan["a_level"] == plan["b_level"]
    monkeypatch.setattr("app.agent.client.client.requests.post",
                        lambda *args, **kwargs: provider_message("完整的简短统计解读。"))
    result = client.post(f"{PREFIX}/analyze", files={"file": ("legacy-result.csv", CSV)}, data={
        "engine": "legacy", "experiment_plan_id": old_id,
    })
    assert result.status_code == 200, result.text
    baselines = client.get(f"{PREFIX}/chat/sessions/{result.json()['session_id']}/baselines").json()
    assert baselines["current"]["control"] == "A"
    assert baselines["current"]["treatment"] == "B"
    assert baselines["current"]["difference"] == "3.5000pp"

    revision = client.post(f"{PREFIX}/experiment-plans", json={
        **original, "parent_plan_id": old_id, "control_group": "A", "b_level": "增加一档购机券",
    })
    assert revision.status_code == 201
    assert revision.json()["version"] == 2
    assert revision.json()["control_group"] == "A"


MEMBERSHIP_IDEA = "购机的时候赠送其他内容平台的会员，能否提升销量？"


def test_membership_idea_evidence_discussion_and_confirm(workbench, monkeypatch, tmp_path):
    client, source_id = workbench
    historical = {
        "name": "SO转化率", "treatment": "A", "control": "B", "treatment_rate": "2.0000% (20/1000)",
        "control_rate": "1.9000% (19/1000)", "difference": "0.1000pp",
        "significance": "不显著", "p_value": "0.873", "scope": "固定的历史子群",
        "source": "测试历史报告",
    }
    (tmp_path / "experiment_case_3347.json").write_text(json.dumps(historical), encoding="utf-8")
    local = client.post(f"{PREFIX}/experiment-ideas/reviews", json={
        "idea": MEMBERSHIP_IDEA, "source_session_id": source_id,
    })
    assert local.status_code == 201, local.text
    first = local.json()
    assert first["variable"] == "优惠"
    assert first["model_status"] == "local"
    assert first["evidence"][0]["id"] == source_id
    case = first["evidence"][1]
    assert case["id"] == "3347" and case["kind"] == "local_result"
    assert case["metric"]["p_value"] == "0.873"
    assert case["metric_scope"] == "固定的历史子群"
    assert next(case for case in first["evidence"] if case["id"] == "3195")["metric"] is None
    assert any("结算成本" in value["name"] for value in first["assessment"]["data_requests"])

    assessment = {
        **first["assessment"], "basis_ids": ["3347"],
        "hypothesis": "购机前介绍会员可能让犹豫的用户更愿意成交。",
        "question": "旧格式的澄清问题",
        "data_requests": [{**item, "purpose": "旧格式的取数用途"} for item in first["assessment"]["data_requests"]],
    }

    def provider(*args, **kwargs):
        context = json.loads(kwargs["json"]["messages"][-1]["content"])
        assert "怎么评估履约成本" in context["notes"][-1]
        assert context["data"] == "模拟门店四周录得 200 次购机。"
        context_case = next(case for case in context["evidence"] if case["id"] == "3347")
        assert "不显著" in context_case["finding"] and "metric" not in context_case
        return provider_message(json.dumps(assessment))

    monkeypatch.setattr("app.agent.client.client.requests.post", provider)
    second = client.post(f"{PREFIX}/experiment-ideas/reviews", json={
        "idea_id": first["idea_id"], "message": "下一步怎么评估履约成本？",
        "data": "模拟门店四周录得 200 次购机。", "use_model": True,
    }).json()
    assert second["model_status"] == "model"
    assert second["assessment"]["basis_ids"] == ["3347"]
    assert "question" not in second["assessment"]
    assert all(set(item) == {"name", "definition"} for item in second["assessment"]["data_requests"])

    assessment["basis_ids"] = ["case-that-does-not-exist"]
    invalid = client.post(f"{PREFIX}/experiment-ideas/reviews", json={
        "idea_id": first["idea_id"], "use_model": True,
    }).json()
    assert invalid["model_status"] == "invalid_output"

    unavailable = requests.Response()
    unavailable.status_code = 503
    unavailable._content_consumed = True
    monkeypatch.setattr("app.agent.client.client.requests.post", lambda *args, **kwargs: unavailable)
    fallback = client.post(f"{PREFIX}/experiment-ideas/reviews", json={
        "idea_id": first["idea_id"], "use_model": True,
    }).json()
    assert fallback["model_status"] == "provider_error"
    assert fallback["data"] == second["data"]
    saved = client.get(f"{PREFIX}/experiment-ideas/{first['idea_id']}").json()
    assert saved["reviews"] == [first, second, invalid, fallback]
    assert client.get(f"{PREFIX}/experiment-ideas").json()["ideas"][0]["idea"] == MEMBERSHIP_IDEA

    draft = client.post(f"{PREFIX}/experiment-plans/draft", json={"idea_review_id": second["review_id"]}).json()["plan"]
    assert "购机前告知" in draft["a_level"] and "会员" in draft["a_level"]
    assert "不额外提供" in draft["b_level"]
    assert "固定金额" not in draft["a_level"]
    assert draft["control_group"] == "B" and draft["primary_metric"] == "总SO转化率"
    payload = {**draft, "source_session_id": source_id, "idea_review_id": second["review_id"]}
    result = client.post(f"{PREFIX}/experiment-plans", json=payload)
    assert result.status_code == 201, result.text
    assert result.json()["idea_review_id"] == second["review_id"]

    chat_store = app.dependency_overrides[get_workbench]().chat_store
    archived_id = chat_store.create_session(
        file="archived-membership.csv", report=SOURCE_REPORT,
        stats_output=chat_store.get_session(source_id)["stats_output"],
        experiment_plan_id=result.json()["plan_id"],
    )
    repeat = client.post(f"{PREFIX}/experiment-ideas/reviews", json={"idea": MEMBERSHIP_IDEA}).json()
    assert repeat["evidence"][0]["id"] == archived_id
    assert repeat["evidence"][0]["same_membership"]


def test_mixed_idea_waits_for_one_variable(workbench):
    client, _ = workbench
    first = client.post(f"{PREFIX}/experiment-ideas/reviews", json={
        "idea": "新增短信并赠送内容平台会员，会不会增加购机人数？",
    }).json()
    assert first["variable"] is None
    draft_url = f"{PREFIX}/experiment-plans/draft"
    response = client.post(draft_url, json={"idea_review_id": first["review_id"]})
    assert response.status_code == 422
    second = client.post(f"{PREFIX}/experiment-ideas/reviews", json={
        "idea_id": first["idea_id"], "message": "只改触达方式，优惠保持现状。",
    }).json()
    plan = client.post(draft_url, json={"idea_review_id": second["review_id"]}).json()["plan"]
    assert plan["variable"] == "触达方式" and "短信" in plan["a_level"]
    assert "会员" not in plan["a_level"]


def test_phone_context_preserves_named_membership_and_limits_historical_claim(workbench):
    client, source_id = workbench
    review_url = f"{PREFIX}/experiment-ideas/reviews"
    draft_url = f"{PREFIX}/experiment-plans/draft"
    generic = client.post(review_url, json={"idea": MEMBERSHIP_IDEA}).json()
    plan = client.post(draft_url, json={"idea_review_id": generic["review_id"]}).json()["plan"]
    confirmed = client.post(f"{PREFIX}/experiment-plans", json=plan).json()
    chat_store = app.dependency_overrides[get_workbench]().chat_store
    unrelated_id = chat_store.create_session(
        file="different-benefit.csv", report=SOURCE_REPORT,
        stats_output=chat_store.get_session(source_id)["stats_output"],
        experiment_plan_id=confirmed["plan_id"],
    )

    question = "电话触达的时候，如果提及赠送购机的同时赠送QQ音乐会员，能否提高销量？"
    response = client.post(review_url, json={"idea": question, "source_session_id": source_id})
    assert response.status_code == 201, response.text
    review = response.json()
    assert review["variable"] == "优惠"
    assert review["common_touch"] == "电话外呼"
    assert review["offer_name"] == "QQ音乐会员"
    assert "电话外呼" in review["assessment"]["hypothesis"]
    assert "QQ音乐会员" in review["assessment"]["hypothesis"]
    assert "question" not in review["assessment"]
    assert all(set(item) == {"name", "definition"} for item in review["assessment"]["data_requests"])
    assert "全部随机入组人数" in review["assessment"]["data_requests"][0]["definition"]
    assert any(case["id"] == "3349" and case["metric"] is None for case in review["evidence"])
    other_history = next(case for case in review["evidence"] if case["id"] == unrelated_id)
    assert not other_history["same_membership"]

    plan = client.post(draft_url, json={"idea_review_id": review["review_id"]}).json()["plan"]
    assert "QQ音乐会员" in plan["a_level"] and "不额外提供「QQ音乐会员」" in plan["b_level"]
    assert "购机的同时赠送" not in plan["a_level"]
    assert "同一电话外呼渠道" in plan["fixed_value"] and plan["control_group"] == "B"
    assert client.post(f"{PREFIX}/experiment-plans", json=plan).status_code == 201

    changed = client.post(review_url, json={
        "idea": "原来统一发短信，如果改为电话触达时同时赠送QQ音乐会员，能否提高销量？",
    }).json()
    assert changed["variable"] is None
    assert client.post(draft_url, json={"idea_review_id": changed["review_id"]}).status_code == 422
