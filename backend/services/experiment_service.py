import json
import re
import unicodedata

from fastapi import HTTPException
from langgraph.graph import END, StateGraph

from app.agent.client import AIClient

from ..repositories.chat_repository import ChatRepository
from ..repositories.experiment_store import ExperimentStore
from ..schemas.experiments import DraftRequest, PlanConfirmation
from .chat_agent_runtime import ChatAgentRuntime
from .chat_experiment_design import validate_design
from .chat_statistics import read_stat_rows
from .experiment_case_library import REFERENCE_CASES
from .experiment_idea import SAME_TOUCH, extract_service_offer, fixed_phone_touch, named_touch_channels
from .experiment_variables import VARIABLE_LABELS, draft_levels, fixed_label
from .idea_review_service import IdeaReviewService


def _normal(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).lower()


def _levels_by_role(plan):
    if plan["control_group"] == "A":
        return plan["a_level"], plan["b_level"]
    return plan["b_level"], plan["a_level"]


def _rows(session):
    return [row for row in read_stat_rows(session["stats_output"]) if row.dimension is None] if session else []


def _metric(rows, name):
    return next((row for row in rows if _normal(row.cells[1]) == _normal(name)), None)


def _row_values(row):
    return {
        "metric": row.cells[1],
        "treatment": row.treatment,
        "control": row.control,
        "treatment_rate": row.cells[2],
        "control_rate": row.cells[3],
        "difference": row.cells[4],
        "significance": row.cells[-1],
    }


def _references(variable):
    return sorted(REFERENCE_CASES, key=lambda item: item["variable"] != variable)


class ExperimentService:
    def __init__(self, chat_store: ChatRepository, store: ExperimentStore):
        self.chat_store = chat_store
        self.store = store
        self.graph = self._build_graph()
        self.ideas = IdeaReviewService(chat_store, store)

    def _session(self, session_id):
        session = self.chat_store.get_session(session_id)
        if not session:
            raise HTTPException(404, "找不到该分析会话。")
        return session

    def _build_graph(self):
        graph = StateGraph(dict)
        graph.add_node("retrieve_evidence", self._retrieve_evidence)
        graph.add_node("prepare_draft", self._prepare_draft)
        graph.add_node("request_model", self._request_model)
        graph.add_node("validate_model", self._validate_model)
        graph.set_entry_point("retrieve_evidence")
        graph.add_edge("retrieve_evidence", "prepare_draft")
        graph.add_conditional_edges(
            "prepare_draft",
            lambda state: "model" if state["request"].use_model and not state.get("axis_conflict") else "done",
            {"model": "request_model", "done": END},
        )
        graph.add_edge("request_model", "validate_model")
        graph.add_edge("validate_model", END)
        return graph.compile()

    def draft(self, request: DraftRequest):
        if request.idea_review_id:
            review = self.ideas.get_review(request.idea_review_id)
            if review["variable"] is None:
                raise HTTPException(422, "请先在讨论中明确本轮只调整哪一类内容、哪一个动作。")
            request = request.model_copy(update={
                "idea": review["idea"], "variable": review["variable"],
                "source_session_id": review["source_session_id"], "control_group": "B",
                "current_plan": None, "use_model": False,
            })
        state = self.graph.invoke({"request": request})
        if request.idea_review_id:
            plan = state["plan"]
            plan["title"] = request.idea[:80].rstrip("？?。") or "下一轮 A/B 实验"
            if plan["variable"] == "触达方式":
                channels = named_touch_channels(review["message"]) or named_touch_channels(request.idea)
                if len(channels) == 1:
                    plan["a_level"] = f"使用「{channels[0]}」触达，并记录送达或接通情况。"
                    plan["b_level"] = "按现行方式触达。请明确现用渠道、时点及频次。"
                plan["fixed_value"] = "统一现行优惠与服务权益。请在确认前填写两组共用的规则。"
        return {key: state[key] for key in ("plan", "model_status", "source", "references")}

    def _retrieve_evidence(self, state):
        request = state["request"]
        session = self._session(request.source_session_id) if request.source_session_id else None
        rows = _rows(session)
        source = None
        if session:
            setup = re.search(r"^\*\*分组设置\*\*\s*(.+)$", session["report"], re.MULTILINE)
            source = {
                "session_id": session["session_id"],
                "file": session["file"] or session["title"],
                "setup": setup[1] if setup else "",
                "metrics": [_row_values(row) for row in rows[:6]],
            }
        variable = request.current_plan.variable if request.current_plan else request.variable
        return {**state, "source": source, "rows": rows, "references": _references(variable)}

    @staticmethod
    def _prepare_draft(state):
        request, source = state["request"], state["source"]
        if request.current_plan:
            return ExperimentService._ground_draft(state, request.current_plan.model_dump())

        offer = request.variable == "优惠"
        recommendation = source and "智慧推荐" in source["setup"]
        metrics = state["rows"]
        metric = (_metric(metrics, "iPhone 购买人数率") or _metric(metrics, "总SO转化率")
                  or (metrics[0] if metrics else None))
        if offer:
            control_level = "沿用现行优惠"
            treatment_level = "在现行优惠基础上增加一档固定金额的购机优惠（金额待定）"
            fixed_value = "到厅后展示「智慧推荐」" if recommendation else "沿用同一触达流程（待确认）"
            idea = "相同触达下，增加一档购机优惠能否提高购买转化？"
        elif request.variable == "触达方式":
            control_level = "在现行时点触达一次"
            treatment_level = "保留首次触达，在预先指定的后续时点增加一次同内容触达"
            fixed_value = "沿用相同的现行优惠规则（待确认）"
            idea = "优惠一致时，增加一次同内容触达能否提高购买转化？"
            if recommendation:
                control_level = "到厅后展示一次「智慧推荐」"
                treatment_level = "保留首次展示，办理确认前再提示一次「智慧推荐」"

        else:
            control_level, treatment_level = draft_levels(request.variable, request.idea)
            fixed_value = "除本轮指定动作外，其余条件保持一致（具体共同条件待确认）"
            idea = f"仅调整{request.variable}中的一个具体动作，能否提高购买转化？"

        plan = {
            "title": "智慧推荐 · 下一轮实验" if recommendation else "下一轮 A/B 实验",
            "idea": request.idea or idea,
            "variable": request.variable,
            "control_group": request.control_group,
            "a_level": control_level if request.control_group == "A" else treatment_level,
            "b_level": control_level if request.control_group == "B" else treatment_level,
            "fixed_value": fixed_value,
            "primary_metric": metric.cells[1] if metric else "iPhone 购买人数率",
            "denominator": "随机分配用户数",
            "population": "",
            "window_days": 14,
        }
        return ExperimentService._ground_draft(state, plan)

    @staticmethod
    def _ground_draft(state, plan):
        offer = extract_service_offer(plan["idea"])
        state = {**state, "plan": plan, "model_status": "local", "service_offer": offer}
        if not offer:
            return state
        if plan["variable"] != "优惠":
            if SAME_TOUCH.search(plan["idea"]) or fixed_phone_touch(plan["idea"]):
                state.update(
                    axis_conflict=True,
                    model_status=f"这个 Idea 要固定触达方式，测试是否提供「{offer.name}」。请先选择「优惠 / 服务权益」。",
                )
            return state
        if fixed_phone_touch(plan["idea"]) and not state["request"].current_plan:
            plan = {**plan, "fixed_value": "两组使用同一电话外呼渠道、名单分配规则、拨打时点和频次。除本次权益外，其余话术一致。"}
            state["plan"] = plan
        if offer.matches_levels(*_levels_by_role(plan)):
            return state
        return {
            **state, "plan": {**plan, **offer.proposed_levels(plan["control_group"])},
            "grounded_locally": True,
            "model_status": f"已按 Idea 生成「{offer.name}」的 A/B 分组草案。",
        }

    @staticmethod
    def _request_model(state):
        plan = state["plan"]
        control = plan["control_group"]
        treatment = "B" if control == "A" else "A"
        evidence = {"current_draft": plan, "source": state["source"], "references": state["references"]}
        offer = state.get("service_offer")
        if offer and plan["variable"] == "优惠":
            evidence["service_to_test"] = offer.name
        messages = [
            {"role": "system", "content":
                f"请改进下一轮 A/B 实验草案。本轮只调整{plan['variable']}。"
                f"{treatment} 组为实验组，采用新干预。{control} 组为对照组，沿用基准条件。"
                f"已经指定的主指标、两组共用的{fixed_label(plan['variable'])}和窗口由表单保留。"
                "只输出 JSON 对象，字段为 variable、a_level、b_level、primary_metric。"
                f"variable 取{VARIABLE_LABELS}，a_level 和 b_level 只描述一个具体动作的两个不同取值，"
                "保留输入中的主指标。先从 Idea 找到具体干预，如服务、券、权益、渠道或提示。"
                "A/B 必须写清运营人员会分别提供什么、何时执行（如果 Idea 指定了时点），"
                "不要用『标准优惠』『增强触达』『给更优权益』替代 Idea 明确的内容。"
                f"如果 service_to_test 有值，{control} 组明确不提供、{treatment} 组明确提供同一项命名服务，"
                "可补充统一流程和是否接受的记录。保留 Idea 已明确的收费条件，缺失时允许待确认。"
                "引用的历史实验只作设计线索，不自行假设门店、次数、免费、具体金额或历史效果。"},
            {"role": "user", "content": json.dumps(evidence, ensure_ascii=False)},
        ]
        response = AIClient().call_chat(messages=messages, max_tokens=2200, max_retries=1)
        return {**state, "model_response": response}

    @staticmethod
    def _validate_model(state):
        response, plan = state["model_response"], state["plan"]
        if response.get("error"):
            return ExperimentService._keep_draft(state, response["error"])
        text = ChatAgentRuntime._sanitize_answer(response.get("text", ""))
        result, issue = validate_design(ChatAgentRuntime._extract_json_blob(text), plan["variable"])
        if issue or response.get("finish_reason") == "length":
            return ExperimentService._keep_draft(state, "模型建议未通过单变量或完整性校验。")
        if any(len(result[field]) > 250 for field in ("a_level", "b_level")):
            return ExperimentService._keep_draft(state, "模型给出的组别设置过长。")
        offer = state.get("service_offer")
        updated = {**plan, "a_level": result["a_level"], "b_level": result["b_level"]}
        if offer and plan["variable"] == "优惠" and not offer.matches_levels(*_levels_by_role(updated)):
            return ExperimentService._keep_draft(state, f"模型建议未按组别区分是否提供「{offer.name}」，或增加了未确认的收费条件。")
        return {**state, "plan": updated, "model_status": "model"}

    @staticmethod
    def _keep_draft(state, message):
        status = state["model_status"] if state.get("grounded_locally") else "已保留原草案。"
        return {**state, "model_status": f"{message} {status}"}

    def confirm(self, request: PlanConfirmation):
        if _normal(request.a_level) == _normal(request.b_level):
            raise HTTPException(422, "请为 A、B 两组设置不同的变量取值。")
        _, issue = validate_design(request.model_dump())
        if issue:
            raise HTTPException(422, issue)
        if request.source_session_id and not request.parent_plan_id:
            self._session(request.source_session_id)
        if request.idea_review_id:
            review = self.ideas.get_review(request.idea_review_id)
            if review["variable"] != request.variable:
                raise HTTPException(422, "方案变量需和已关联的提案研判一致。")
        try:
            return self.store.create(request)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @staticmethod
    def _comparable(current, candidate):
        keys = ("variable", "fixed_value", "primary_metric", "denominator", "population", "window_days")
        return bool(current and candidate and current["experiment_id"] != candidate["experiment_id"]
                    and all(_normal(current[key]) and _normal(current[key]) == _normal(candidate[key]) for key in keys)
                    and tuple(map(_normal, _levels_by_role(current))) == tuple(map(_normal, _levels_by_role(candidate))))

    def baselines(self, session_id):
        current = self._session(session_id)
        plan_id = current.get("experiment_plan_id")
        plan = self.store.get(plan_id) if plan_id else None
        rows = _rows(current)
        if plan:
            name = plan["primary_metric"]
        elif rows:
            preferred = _metric(rows, "iPhone 购买人数率")
            name = (preferred or rows[0]).cells[1]
        else:
            name = ""
        current_row = _metric(rows, name)
        source_reference = None
        if plan and plan.get("source_session_id"):
            source = self.chat_store.get_session(plan["source_session_id"])
            source_row = _metric(_rows(source), name)
            if source_row:
                source_reference = {
                    "title": source["file"] or source["title"],
                    "session_id": source["session_id"],
                    "values": _row_values(source_row),
                    "reason": "本方案的设计依据。原实验分组设置或统计口径可能不同，仅用于规划参考。",
                }

        matched, reference = [], []
        for item in self.store.recent_results(before=current["created_at"], exclude_session_id=session_id):
            candidate = item["plan"]
            if plan and (candidate["experiment_id"] == plan["experiment_id"]
                         or item["session_id"] == plan.get("source_session_id")):
                continue
            candidate_row = _metric(_rows(item), name)
            if not candidate_row:
                continue
            record = {
                "title": f"{candidate['title']} · v{candidate['version']}",
                "session_id": item["session_id"], "values": _row_values(candidate_row),
            }
            if (current_row and current_row.cells[-1] != "数据不足" and candidate_row.cells[-1] != "数据不足"
                    and self._comparable(plan, candidate)):
                matched.append(record)
            else:
                record["reason"] = "分组设置、人群、分母或观察窗尚未对齐，仅供参考。"
                reference.append(record)

        return {
            "file": current["file"] or current["title"],
            "metric": name,
            "current": _row_values(current_row) if current_row else None,
            "matched": matched[:6],
            "reference": reference[:6],
            "source_reference": source_reference,
            "cases": _references(plan["variable"] if plan else "触达方式"),
        }
