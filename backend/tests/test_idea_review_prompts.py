import json

import pytest

from backend.services.idea_review_service import IdeaReviewService


@pytest.mark.parametrize(("variable", "focus_terms"), [
    ("优惠", ("领取激活漏斗", "增量毛利")),
    ("触达方式", ("全部入组对象", "重复触达")),
    ("界面与体验", ("可用性反馈", "新奇效应")),
    ("库存", ("缺货时长", "共享库存")),
    ("活动方案", ("参与者自选择", "报名参与完成漏斗")),
    ("销售培训", ("员工互相传授", "学习与行为生效")),
    ("销售激励", ("刷单", "奖励支出")),
    (None, ("当前变量待明确", "选定一类中的一个动作")),
])
def test_model_request_uses_category_guidance_and_preserves_discussion(monkeypatch, variable, focus_terms):
    previous = {
        "hypothesis": "待验证业务机制。", "risks": ["执行存在差异。"],
        "next_step": "先核对业务基线。", "basis_ids": [],
        "data_requests": [{"name": "基线", "definition": "按周汇总目标人群购买记录。"}],
    }
    state = {
        "idea": "待评估提案", "notes": ["请结合新信息评估执行成本。"], "data": "用户补充的成本摘要",
        "variable": variable, "offer_name": None, "common_touch": None,
        "evidence": [], "previous_assessment": previous, "assessment": previous, "model_status": "local",
    }
    updated = {**previous, "next_step": "核对执行成本后再决定是否起草。"}
    captured = []

    def call_chat(self, *, messages, **kwargs):
        captured.append(messages)
        return {"text": json.dumps(updated, ensure_ascii=False), "finish_reason": "stop"}

    monkeypatch.setattr("backend.services.idea_review_service.AIClient.call_chat", call_chat)
    result = IdeaReviewService._assess_with_model(state)
    assert result["model_status"] == "model"
    assert result["assessment"] == updated
    system, user = captured[0]
    assert system["role"] == "system"
    assert all(term in system["content"] for term in focus_terms)
    assert "观察性汇总不足以证明因果" in system["content"]
    assert "只输出 JSON 对象" in system["content"]
    context = json.loads(user["content"])
    assert context["variable"] == variable
    assert context["notes"] == state["notes"]
    assert context["data"] == state["data"]
    assert context["previous_assessment"] == previous
