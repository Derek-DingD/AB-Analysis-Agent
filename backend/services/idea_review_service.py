import json
import re
import time
from uuid import uuid4

from fastapi import HTTPException
from langgraph.graph import END, StateGraph
from pydantic import ValidationError

from app.agent.client import AIClient

from ..schemas.experiments import IdeaAssessment
from .chat_agent_runtime import ChatAgentRuntime
from .chat_statistics import read_stat_rows
from .experiment_case_library import REFERENCE_CASES, load_local_case_result
from .experiment_idea import PHONE_CHANNEL, extract_service_offer, fixed_phone_touch
from .experiment_variables import (
    PHYSICAL_GIFT,
    VARIABLE_TAGS,
    VIRTUAL_GIFT,
    explicit_variables,
    variable_tags,
)
from .idea_review_prompts import review_system_prompt

MEMBERSHIP = re.compile(r"会员|订阅|视频平台|内容平台")
NUMERIC_CLAIM = re.compile(r"\d\s*(?:%|％|pp|个百分点)|(?:提升|上涨|增长|下降|降低|达到)\s*\d|[pP]\s*[=<>]\s*\d")


def _tags(text):
    tags = variable_tags(text)
    if "offer" in tags:
        if MEMBERSHIP.search(text):
            tags.update(("non_cash", "membership"))
        elif extract_service_offer(text) or re.search(f"{VIRTUAL_GIFT}|{PHYSICAL_GIFT}", text, re.IGNORECASE):
            tags.add("non_cash")
    return tags


def _variable(idea, message, previous=None):
    choices = explicit_variables(message)
    if choices:
        return next(iter(choices)) if len(choices) == 1 else None
    if previous and previous["variable"]:
        return previous["variable"]
    choices = explicit_variables(idea)
    if choices:
        return next(iter(choices)) if len(choices) == 1 else None
    tags = _tags(idea)
    categories = {name for name, tag in VARIABLE_TAGS.items() if tag in tags}
    if categories == {"触达方式", "优惠"} and fixed_phone_touch(idea):
        return "优惠"
    return next(iter(categories)) if len(categories) == 1 else None


def _offer_matches(plan, name):
    offer = extract_service_offer(plan["idea"])
    return bool(offer and re.sub(r"\s+", "", offer.name).casefold() == re.sub(r"\s+", "", name).casefold())



def _metric(session, name=None):
    normalized = re.sub(r"\s+", "", name or "")
    for row in read_stat_rows(session["stats_output"]):
        if row.dimension is not None or row.cells[-1] == "数据不足":
            continue
        if not normalized or re.sub(r"\s+", "", row.cells[1]) == normalized:
            return {
                "name": row.cells[1], "treatment": row.treatment, "control": row.control,
                "treatment_rate": row.cells[2], "control_rate": row.cells[3],
                "difference": row.cells[4], "significance": row.cells[-1],
            }
    return None


def _data(name, definition):
    return {"name": name, "definition": definition}


def _local_assessment(idea, variable, offer_name, common_touch):
    baseline = _data(
        "可入组人数与购买基线",
        "目标人群按门店和周统计可入组人数、购机人数和转化率。沿用准备采用的入组与观测窗口径。",
    )
    if "membership" in _tags(idea) and variable == "优惠":
        benefit = f"「{offer_name}」" if offer_name else "会员权益"
        announcement = f"在{common_touch}时告知" if common_touch else "购机前告知"
        if common_touch:
            baseline = _data(
                "外呼基线与购机转化",
                "对目标外呼名单按周统计可入组人数、实际拨打人数、接通人数和观测窗内购机人数。"
                "主指标用购机人数除以全部随机入组人数。",
            )
        return {
            "hypothesis": f"{announcement}购机可获{benefit}，有可能提高购机方案的吸引力，推动仍在犹豫的用户成交。",
            "risks": [f"已订阅或较少使用{benefit}的用户，可能对这项权益反应有限。",
                      "领取或激活流程复杂会降低权益兑现率，且发放成本可能抵消增量毛利。"],
            "next_step": f"先核对购买基线、{benefit}的需求和结算成本，再决定是否开展小流量 A/B。",
            "basis_ids": [],
            "data_requests": [
                baseline,
                _data("会员需求与已有订阅", f"调查目标用户对{benefit}的使用情况、当前付费会员比例及领取或续期意愿。"),
                _data("权益领取与激活", "若有类似权益记录，统计合资格人数、领取人数、激活人数和主要失败原因。"),
                _data("权益结算成本与购机毛利", "核对结算按发放、领取还是激活计费，记录每份成本、履约成本和单笔购机毛利。"),
            ],
        }
    if variable == "触达方式":
        hypothesis = "触达变化有可能影响用户实际看到信息的概率和购买时点，从而影响转化。"
        risks = ["渠道覆盖不同会改变可触达人群。", "重复触达可能带来投诉或疲劳。"]
        extra = _data("渠道漏斗与覆盖", "分渠道统计合资格人数、实际送达或接通人数、购买人数和重复触达比例。")
    elif variable == "优惠":
        hypothesis = "新增权益有可能提高购机意愿，主要取决于目标人群感知价值和权益兑现条件。"
        risks = ["权益可能主要被原本就会购买的用户领取。", "履约成本、库存或流程差异可能影响结果。"]
        extra = _data("权益偏好与履约成本", "整理目标用户对候选权益的偏好、历史领取情况、每份成本和购机毛利。")
    else:
        subject = variable or "本次调整"
        hypothesis = f"{subject}的变化可能影响用户决策或销售执行，需要通过单变量实验验证。"
        risks = ["同时改变多个动作会影响归因。", "门店或销售人员之间的执行差异可能影响结果。"]
        extra = _data(f"{subject}的现状与执行记录", "整理现行设置、拟调整的具体动作、适用对象、执行时间和成本，核对两组执行一致性。")
    return {
        "hypothesis": hypothesis,
        "risks": risks,
        "next_step": "先明确本轮只改变的动作，核对基线与执行条件后，确定是否起草实验。",
        "basis_ids": [],
        "data_requests": [baseline, extra],
    }


class IdeaReviewService:
    def __init__(self, chat_store, store):
        self.chat_store, self.store = chat_store, store
        graph = StateGraph(dict)
        graph.add_node("retrieve_cases", self._retrieve_cases)
        graph.add_node("prepare_assessment", self._prepare_assessment)
        graph.add_node("assess_with_model", self._assess_with_model)
        graph.set_entry_point("retrieve_cases")
        graph.add_edge("retrieve_cases", "prepare_assessment")
        graph.add_conditional_edges(
            "prepare_assessment", lambda state: "model" if state["use_model"] else "done",
            {"model": "assess_with_model", "done": END},
        )
        graph.add_edge("assess_with_model", END)
        self.graph = graph.compile()

    def get_review(self, review_id):
        review = self.store.get_idea_review(review_id)
        if not review:
            raise HTTPException(404, "找不到该提案研判记录。")
        return review

    def discussion(self, idea_id):
        turns = self.store.idea_discussion(idea_id)
        if not turns:
            raise HTTPException(404, "找不到该提案。")
        return {"reviews": turns}

    def review(self, request):
        turns = self.discussion(request.idea_id)["reviews"] if request.idea_id else []
        idea = turns[-1]["idea"] if turns else request.idea
        if not idea:
            raise HTTPException(422, "请先填写要讨论的业务想法。")
        if turns and request.idea and request.idea != idea:
            raise HTTPException(422, "如需修改原始提案，请新建讨论。也可以在当前讨论中补充说明。")
        source_id = turns[-1]["source_session_id"] if turns else request.source_session_id
        source = self.chat_store.get_session(source_id) if source_id else None
        if source_id and not source:
            raise HTTPException(404, "找不到该分析会话。")
        previous = turns[-1] if turns else None
        notes = [turn["message"] for turn in turns if turn["message"]][-5:]
        if request.message:
            notes.append(request.message)
        data = next((turn["data"] for turn in reversed(turns) if turn["data"]), "")
        if request.data:
            data = request.data
        variable = _variable(idea, request.message, previous)
        offer = extract_service_offer(idea)
        common_touch = "电话外呼" if variable == "优惠" and fixed_phone_touch(idea) else None
        state = self.graph.invoke({
            "idea": idea, "notes": notes, "data": data, "source": source,
            "use_model": request.use_model, "variable": variable,
            "offer_name": offer.name if offer and variable == "优惠" else None,
            "common_touch": common_touch,
            "previous_assessment": previous["assessment"] if previous and previous["model_status"] == "model" else None,
        })
        snapshot = {
            **{key: state[key] for key in ("idea", "variable", "evidence", "assessment", "model_status", "offer_name", "common_touch")},
            "idea_id": request.idea_id or uuid4().hex,
            "review_id": uuid4().hex,
            "source_session_id": source_id,
            "message": request.message,
            "data": data,
            "created_at": int(time.time()),
        }
        self.store.save_idea_review(snapshot)
        return snapshot

    def _retrieve_cases(self, state):
        query = _tags(state["idea"])
        if state["variable"]:
            category_tag = VARIABLE_TAGS[state["variable"]]
            query = (query - set(VARIABLE_TAGS.values())) | {category_tag}
        if state["common_touch"]:
            query.add("phone")
        candidates = []
        for case in REFERENCE_CASES:
            tags = query.intersection(case["tags"])
            if tags:
                metric = load_local_case_result(self.store.db_path.parent, case["id"])
                local_case = {**case, "kind": "design_reference", "metric": metric}
                if metric:
                    local_case.update(
                        kind="local_result", metric_scope=metric["scope"],
                        finding=f"原表所列人群主指标：{metric['significance']}。",
                    )
                phone_reference = 3 if "phone" in tags else 0
                candidates.append((1 + len(tags) + 2 * bool(metric) + phone_reference, local_case))
        source = state["source"]
        for archived in self.store.recent_results():
            if source and archived["session_id"] == source["session_id"]:
                continue
            plan = archived["plan"]
            change = " ".join(plan[key] for key in ("idea", "a_level", "b_level"))
            tags = query.intersection(_tags(change))
            if not tags or (state["variable"] and plan["variable"] != state["variable"]):
                continue
            observed = _metric(archived, plan["primary_metric"])
            same_intervention = "membership" in tags and plan["variable"] == "优惠"
            comparable_offer = same_intervention and (
                not state["offer_name"] or _offer_matches(plan, state["offer_name"])
            )
            matching_touch = not state["common_touch"] or bool(PHONE_CHANNEL.search(plan["fixed_value"]))
            reason = (
                "同为会员权益实验。请核对平台、人群、触达、指标与观测窗后再比较。" if same_intervention
                else "干预类型相近。可参考分组和指标，效果需结合原实验条件阅读。"
            ) if observed else "已关联结果，但主指标缺少可核验的双组统计。"
            score = 1 + len(tags) + 2 * bool(observed) + 2 * comparable_offer
            if state["common_touch"] and matching_touch:
                score += 1
            candidates.append((score, {
                "id": archived["session_id"], "title": f"{plan['title']} · v{plan['version']}",
                "variable": plan["variable"], "kind": "archived_result" if observed else "design_reference",
                "reason": reason, "metric": observed,
                "same_membership": bool(comparable_offer and matching_touch and observed),
                "relevance": "同款权益参考" if comparable_offer else "相关权益参考" if same_intervention else None,
                "setup": f"A 组 {plan['a_level']} B 组 {plan['b_level']}",
                "metric_scope": f"{plan['denominator']} · {plan['window_days']} 天 · {plan['population'] or '人群未填写'}",
            }))
        evidence = [case for _, case in sorted(candidates, key=lambda entry: entry[0], reverse=True)[:4]]
        if source:
            evidence.insert(0, {
                "id": source["session_id"], "title": source["file"] or source["title"], "kind": "source",
                "reason": "这是打开设计页时选中的实验。可参考其基线与指标定义。",
                "metric": _metric(source, "iPhone 购买人数率") or _metric(source, "总SO转化率") or _metric(source),
            })
        return {**state, "evidence": evidence}

    @staticmethod
    def _prepare_assessment(state):
        assessment = _local_assessment(state["idea"], state["variable"], state["offer_name"], state["common_touch"])
        return {**state, "assessment": assessment, "model_status": "local"}

    @staticmethod
    def _assess_with_model(state):
        evidence = [
            {key: case[key] for key in ("id", "title", "kind", "reason", "setup", "metric_scope", "finding") if key in case}
            for case in state["evidence"]
        ]
        context = {key: state[key] for key in ("idea", "notes", "data", "variable", "offer_name", "common_touch")}
        context["evidence"] = evidence
        if state["previous_assessment"]:
            context["previous_assessment"] = IdeaAssessment.model_validate(state["previous_assessment"]).model_dump()
        messages = [
            {"role": "system", "content": review_system_prompt(state["variable"])},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ]
        result = AIClient().call_chat(messages=messages, max_tokens=3000, max_retries=1, timeout_seconds=300)
        if result.get("error"):
            return {**state, "model_status": "provider_error"}
        try:
            assessment = IdeaAssessment.model_validate(
                ChatAgentRuntime._extract_json_blob(ChatAgentRuntime._sanitize_answer(result.get("text", "")))
            )
        except ValidationError:
            return {**state, "model_status": "invalid_output"}
        ids = {case["id"] for case in evidence}
        if (result.get("finish_reason") == "length" or not set(assessment.basis_ids) <= ids
                or NUMERIC_CLAIM.search(assessment.model_dump_json())
                or any(not risk.strip() or len(risk) > 140 for risk in assessment.risks)):
            return {**state, "model_status": "invalid_output"}
        return {**state, "assessment": assessment.model_dump(), "model_status": "model"}
