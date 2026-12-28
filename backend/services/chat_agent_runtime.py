from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional

from app.agent.client import AIClient
from app.agent.client.client import ModelAPIError

from .chat_experiment_design import design_draft, render_design, requested_variable, validate_design
from .experiment_variables import VARIABLE_LABELS
from .chat_statistics import focus_rows, insight_answer, lookup_statistics, read_stat_rows, render_rows


CLASSIFIER_TYPES = {"summary", "risk_attribution", "action_plan", "freeform", "consulting"}
INSIGHT_TYPES = {"audience_overall", "segmented_analysis"}
QUESTION_TYPES = CLASSIFIER_TYPES | INSIGHT_TYPES | {"experiment_design"}

DESIGN_QUESTION = re.compile(r"(下一轮|下一次|后续|新一轮|新实验).{0,35}(设计|实验|验证)|设计.{0,35}(下一轮|下一次|新实验)")
RISK_QUESTION = re.compile(r"风险|归因|偏差|(解释|贡献|导致).{0,24}(提升|变化|效果|转化)|还缺.{0,10}证据")

BASE_CHAT_SYSTEM_PROMPT = """
你是一个严谨的数据分析复盘助手。你必须只基于给定的实验分析上下文回答，避免臆测。
回答必须中文、简洁、可执行，不允许自问自答和模板续写。
""".strip()


class ChatAgentRuntime:
    def __init__(self, *, llm_client: Optional[AIClient] = None):
        self.client = llm_client or AIClient()

    def route_question_type(self, user_message: str, explicit_question_type: Optional[str] = None, *, model_errors=None) -> str:
        explicit = str(explicit_question_type or "").strip().lower()
        if explicit in QUESTION_TYPES:
            return explicit
        if DESIGN_QUESTION.search(user_message):
            return "experiment_design"
        if RISK_QUESTION.search(user_message):
            return "risk_attribution"

        sys_prompt = "You are an intent classifier. Reply with exactly one word from [summary, risk_attribution, action_plan, consulting, freeform] based on the user's query intent. Do not explain."
        try:
            response = self.client.call_ai(system_prompt=sys_prompt, user_prompt=str(user_message), max_tokens=32)
        except ModelAPIError as exc:
            if model_errors is not None:
                model_errors.append({
                    "stage": "routing", "attempt": 1, "type": exc.error_type,
                    "http_status": exc.status_code, "message": str(exc),
                })
            return "freeform"

        normalized = str(response or "").strip().lower()
        normalized = re.sub(r'[^a-z_]', '', normalized)
        if normalized in CLASSIFIER_TYPES:
            return normalized
        return "freeform"

    @staticmethod
    def _trim_text(text: str, limit: int) -> str:
        value = str(text or "")
        if limit <= 0 or len(value) <= limit:
            return value
        return value[:limit] + "\n...[已截断]"

    def _extract_stats_focus(self, stats_output: str, question_type: str) -> str:
        lines = [line.rstrip() for line in str(stats_output or "").splitlines()]
        if not lines:
            return ""

        significant = [line for line in lines if "✅ 显著" in line]
        nonsig = [line for line in lines if "❌ 不显著" in line]
        total_rows = [line for line in lines if re.match(r"^\|\s*总计\s*\|", line.strip())]

        focused: List[str] = []
        focused.extend(total_rows[:6])
        focused.extend(significant[:20])
        if question_type == "risk_attribution":
            focused.extend(nonsig[:12])

        if focused:
            return "\n".join(focused)
        return "\n".join(lines[:100])

    def _build_context(self, context: Dict[str, Any], question_type: str, *, aggressive: bool,
                       selected_rows=()) -> Dict[str, Any]:
        report_budget = 1200 if aggressive else 2000
        stats_budget = 2200 if aggressive else 3500
        history_turns = 2 if aggressive else 4
        per_history_budget = 180 if aggressive else 280

        report = self._trim_text(str(context.get("report", "")), report_budget)
        if selected_rows:
            selected_lines = render_rows(selected_rows).splitlines()
            included = []
            remaining = stats_budget
            for line in selected_lines:
                if len(line) + 1 > remaining:
                    break
                included.append(line)
                remaining -= len(line) + 1
            stats_output = "\n".join(included)
        else:
            focused_stats = self._extract_stats_focus(str(context.get("stats_output", "")), question_type)
            stats_output = self._trim_text(focused_stats, stats_budget)

        messages = list(context.get("history_messages", []))
        recent = messages[-(history_turns * 2):]
        history_lines = []
        for msg in recent:
            role = "用户" if msg.get("role") == "user" else "助手"
            content = self._trim_text(str(msg.get("content", "")).strip(), per_history_budget)
            if content:
                history_lines.append(f"- {role}: {content}")
        history_block = "\n".join(history_lines) if history_lines else "- （暂无历史对话）"

        evidence = context.get("analysis_evidence")
        evidence_block = ""
        if not selected_rows and isinstance(evidence, dict) and evidence:
            serialized = json.dumps(evidence, ensure_ascii=False)
            evidence_block = self._trim_text(serialized, 1000 if not aggressive else 600)

        return {
            "report": report,
            "stats_output": stats_output,
            "history_block": history_block,
            "evidence_block": evidence_block,
        }

    def _compose_messages(self, *, question_type: str, question: str, built_context: Dict[str, Any],
                          repair: bool, repair_feedback: str = "") -> List[Dict[str, str]]:
        type_requirements = {
            "summary": (
                "必须输出严格 JSON 对象，字段：current_conclusion(string), core_metric_changes(array[string]), "
                "significance_judgement(string), final_decision(string)。core_metric_changes 最多 3 条。"
                "每个字段请尽量简洁（建议 80 字以内）。禁止输出额外字段与解释。"
            ),
            "risk_attribution": (
                "必须输出严格 JSON 对象，字段：items(array)。每个 item 包含 risk(string), evidence(string), "
                "priority(string), attribution(string)。items 建议 3 条，最多 4 条。"
                "先直接回答能否归因，再区分观察到的差异、可能机制和识别因果所缺的证据。"
                "只有分组汇总时，不能估计某个过程指标解释了多少购买提升。"
                "每个字段请尽量简洁（建议 80 字以内）。禁止输出额外字段与解释。"
            ),
            "experiment_design": (
                "请基于本轮证据提出一轮后续 A/B 实验。直接输出一个 JSON 对象。"
                "A 组是实验组，采用新干预。B 组是对照组，沿用基准条件。"
                f"仅以下四个字段必填：variable（{VARIABLE_LABELS}）、a_level（A 组实验条件）、"
                "b_level（B 组对照条件）、primary_metric（主指标及口径）。"
                "a_level 与 b_level 只描述一个具体动作的不同取值。系统会自动写入其他实验条件保持一致。"
                "可选字段 hypothesis、guardrail、sample_size_inputs。"
                "省略无法确定的可选字段，避免猜测样本量和实际优惠金额。"
            ),
            "action_plan": (
                "必须输出严格 JSON 对象，字段：items(array)。每个 item 包含 action(string), priority(string), "
                "owner_suggestion(string), expected_impact(string), rationale(string)。items 建议 3 条，最多 4 条。"
                "每个字段请尽量简洁（建议 80 字以内）。禁止输出额外字段与解释。"
            ),
            "consulting": (
                "【特别指令】当前为深度业务咨询模式。你可以适度放宽『避免臆测』的限制。作为专业的 A/B 测试专家与数据科学家（Data Scientist），"
                "请基于真实的实验数据进行合理的业务推演与归因分析，并给出落地、务实的下一步实验或产品策略建议。"
                "注意：请保持客观、严谨的分析口吻，策略建议必须贴合实际业务，严禁生造夸张的营销词汇或凭空给策略乱起名。请自由进行 Markdown 排版回答。"
            ),
            "freeform": (
                "请以 Markdown 输出，结构固定为：当前结论、关键证据、下一步建议。"
            ),
        }

        repair_suffix = "请简短、完整地返回正文。" if repair else ""
        if repair_feedback:
            repair_suffix += f" 上次输出的问题是：{repair_feedback}。"
        if question_type == "consulting":
            system_prompt = (
                f"{type_requirements['consulting']}\n"
                f"{repair_suffix}"
            ).strip()
        else:
            system_prompt = (
                f"{BASE_CHAT_SYSTEM_PROMPT}\n"
                f"{type_requirements.get(question_type, type_requirements['freeform'])}\n"
                f"{repair_suffix}"
            ).strip()

        user_prompt = f"""
【实验报告】
{built_context["report"]}

【统计证据】
{built_context["stats_output"]}

【证据缓存】
{built_context["evidence_block"] or "（暂无）"}

【最近对话】
{built_context["history_block"]}

【当前问题】
{question}
""".strip()

        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    @staticmethod
    def _extract_json_blob(text: str) -> Optional[Dict[str, Any]]:
        raw = str(text or "").strip()
        if not raw:
            return None
        raw = re.sub(r"^```json\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            return None
        candidate = raw[start : end + 1]
        try:
            parsed = json.loads(candidate)
        except Exception:
            return None
        return parsed if isinstance(parsed, dict) else None

    def _render_structured_answer(self, question_type: str, raw_text: str) -> Optional[str]:
        if question_type in {"freeform", "consulting"}:
            return raw_text.strip()

        data = self._extract_json_blob(raw_text)
        if not data:
            return None

        if question_type == "summary":
            metrics = data.get("core_metric_changes") or []
            metrics_lines = "\n".join([f"- {str(item)}" for item in metrics[:6]]) or "- （无）"
            return (
                f"**当前结论**\n{str(data.get('current_conclusion', '')).strip()}\n\n"
                f"**核心指标变化**\n{metrics_lines}\n\n"
                f"**显著性判断**\n{str(data.get('significance_judgement', '')).strip()}\n\n"
                f"**最终结论**\n{str(data.get('final_decision', '')).strip()}"
            ).strip()

        if question_type == "risk_attribution":
            items = data.get("items") or []
            lines = ["**风险与可能归因清单**"]
            for idx, item in enumerate(items[:8], 1):
                if not isinstance(item, dict):
                    continue
                lines.append(
                    f"{idx}. 风险描述：{str(item.get('risk', '')).strip()}\n"
                    f"   证据：{str(item.get('evidence', '')).strip()}\n"
                    f"   优先级：{str(item.get('priority', '')).strip()}\n"
                    f"   可能归因：{str(item.get('attribution', '')).strip()}"
                )
            return "\n".join(lines).strip()

        if question_type == "action_plan":
            items = data.get("items") or []
            lines = ["**下一步行动计划（按优先级）**"]
            for idx, item in enumerate(items[:8], 1):
                if not isinstance(item, dict):
                    continue
                lines.append(
                    f"{idx}. 行动：{str(item.get('action', '')).strip()}\n"
                    f"   优先级：{str(item.get('priority', '')).strip()}\n"
                    f"   负责人建议：{str(item.get('owner_suggestion', '')).strip()}\n"
                    f"   预期收益：{str(item.get('expected_impact', '')).strip()}\n"
                    f"   依据：{str(item.get('rationale', '')).strip()}"
                )
            return "\n".join(lines).strip()

        return raw_text.strip()

    @staticmethod
    def _sanitize_answer(text: str) -> str:
        cleaned = str(text or "").strip()
        cleaned = re.split(r"</think\s*>", cleaned, flags=re.IGNORECASE)[-1].strip()
        cleaned = re.split(r"<think(?:\s[^>]*)?>", cleaned, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        cleaned = re.sub(r"(?im)^response\s*:\s*", "", cleaned).strip()
        return cleaned

    @staticmethod
    def _quality_gate(answer: str, question_type: str, finish_reason: str) -> Dict[str, Any]:
        reasons: List[str] = []
        normalized_finish = str(finish_reason or "").strip().lower()
        if normalized_finish == "length":
            reasons.append("finish_reason_length")

        text = str(answer or "").strip()
        if not text:
            reasons.append("empty_answer")
        if question_type in {"summary", "risk_attribution", "action_plan"} and len(text) < 180:
            reasons.append("answer_too_short")
        if question_type == "summary":
            if "当前结论" not in text:
                reasons.append("missing_current_conclusion")
            if "核心指标变化" not in text and "关键证据" not in text:
                reasons.append("missing_evidence_block")
            if "最终结论" not in text:
                reasons.append("missing_final_decision")
        if question_type == "risk_attribution":
            if "优先级" not in text:
                reasons.append("missing_priority")
            if "风险" not in text:
                reasons.append("missing_risk")
        if question_type == "action_plan":
            if "优先级" not in text:
                reasons.append("missing_priority")
            if "负责人" not in text:
                reasons.append("missing_owner")

        if re.search(r"[+，：、\-\|/]$", text):
            reasons.append("trailing_incomplete")

        deduped = sorted(set(reasons))
        return {"passed": len(deduped) == 0, "fail_reasons": deduped}

    @staticmethod
    def _fallback_answer(question_type: str, fail_reasons: List[str]) -> str:
        reason_text = "、".join(sorted(set([str(x) for x in fail_reasons if x]))) or "上下文不足"
        if question_type == "summary":
            return (
                "**当前结论**\n当前上下文不足以稳定生成完整摘要。\n\n"
                "**关键证据**\n- 本次追问触发了质量保护机制，避免返回半句或截断内容。\n"
                f"- 失败原因：{reason_text}\n\n"
                "**下一步建议**\n- 请重试一次；若仍失败，可缩短问题范围到单一指标。"
            )
        if question_type == "risk_attribution":
            return (
                "**风险与可能归因清单**\n"
                "1. 风险描述：当前回答未达到完整性要求。\n"
                f"   证据：系统质量闸门触发（{reason_text}）。\n"
                "   优先级：高\n"
                "   可能归因：上下文过长或模型输出截断。"
            )
        if question_type == "action_plan":
            return (
                "**下一步行动计划（按优先级）**\n"
                "1. 行动：缩小问题范围并重试。\n"
                "   优先级：P0\n"
                "   负责人建议：数据分析同学\n"
                "   预期收益：提高回答完整率\n"
                f"   依据：质量闸门触发（{reason_text}）。"
            )
        return f"本次回答触发质量保护机制（{reason_text}）。请缩小问题范围后重试。"

    @staticmethod
    def _fallback_with_evidence(question_type, question, selected_rows, model_errors, fail_reasons, *, report):
        final_error = next((error for error in reversed(model_errors) if error["stage"] == "generation"), None)
        if final_error:
            notice = f"**模型解读暂未完成**　{final_error['message']}"
            if fail_reasons - {"provider_error"}:
                notice += "本次也有回复未通过完整性检查。"
        else:
            notice = "**模型解读暂未完成**　返回内容未通过完整性检查，可以重试解读。"
        sections = [notice]
        if question_type == "experiment_design":
            sections.append(design_draft(question, report, selected_rows))
        if selected_rows:
            sections.append("### 已核对的实验数据\n\n" + render_rows(selected_rows[:6]))
        if question_type == "risk_attribution" and "外呼" in question:
            sections.append(
                "### 归因所需证据\n\n"
                "分组汇总只能显示外呼率和购买率的差异。估计外呼解释了多少购买提升，"
                "需要按随机分组关联用户级外呼及购买记录、确认先后顺序，并使用能识别外呼影响的实验或分析设计。"
            )
        return "\n\n".join(sections)

    @staticmethod
    def _usage_number(usage: Dict[str, Any], key: str) -> int:
        value = usage.get(key, 0)
        try:
            return int(value)
        except Exception:
            return 0

    @staticmethod
    def _resolve_max_tokens(question_type: str, requested_max_tokens: int, attempt_idx: int) -> int:
        base = max(128, int(requested_max_tokens or 1100))
        if question_type == "summary":
            base = max(base, 1200)
        elif question_type in {"risk_attribution", "action_plan", "experiment_design"}:
            base = max(base, 2200)
        else:
            base = max(base, 1100)

        if attempt_idx >= 2:
            base = min(3200, int(base * 1.25))
        return base

    def run(
        self,
        *,
        context: Dict[str, Any],
        user_message: str,
        question_type: str,
        max_tokens: int = 1100,
    ) -> Dict[str, Any]:
        started_at = time.monotonic()
        model_errors = []
        rows = read_stat_rows(context.get("full_stats_output") or context.get("stats_output") or "")
        local_answer = insight_answer(rows, question_type, str(context.get("report", "")))
        if question_type in ("", "auto"):
            local_answer = lookup_statistics(rows, user_message)
        if local_answer:
            return {
                "answer": local_answer, "question_type": question_type if question_type in INSIGHT_TYPES else "stat_lookup",
                "engine_used": "local_statistics", "fallback_used": False,
                "quality_meta": {"passed": True, "retry_count": 0, "fail_reasons": [], "model_errors": []},
                "usage_meta": {"history_turns": int(context.get("history_turns", 0))},
                "runtime_ms": int((time.monotonic() - started_at) * 1000),
            }
        routed_type = self.route_question_type(user_message, question_type, model_errors=model_errors)
        selected_rows = focus_rows(rows, user_message, include_risks=routed_type == "risk_attribution")
        attempt_settings: List[Dict[str, Any]] = [
            {"aggressive": False, "repair": False},
            {"aggressive": True, "repair": True},
        ]

        merged_fail_reasons: List[str] = []
        last_provider = "unknown"
        last_finish_reason = "unknown"
        prompt_tokens = 0
        completion_tokens = 0
        repair_feedback = ""
        for attempt_idx, setting in enumerate(attempt_settings, 1):
            built = self._build_context(context, routed_type, aggressive=setting["aggressive"], selected_rows=selected_rows)
            messages = self._compose_messages(
                question_type=routed_type,
                question=user_message,
                built_context=built,
                repair=setting["repair"],
                repair_feedback=repair_feedback,
            )
            attempt_max_tokens = self._resolve_max_tokens(
                routed_type,
                int(max_tokens or 1100),
                attempt_idx,
            )

            llm_result = self.client.call_chat(
                messages=messages,
                max_tokens=attempt_max_tokens,
                max_retries=1,
                retry_delay=0.8,
            )
            usage = llm_result.get("usage") if isinstance(llm_result.get("usage"), dict) else {}
            prompt_tokens += self._usage_number(usage, "prompt_tokens")
            completion_tokens += self._usage_number(usage, "completion_tokens")
            last_provider = str(llm_result.get("provider") or last_provider)
            last_finish_reason = str(llm_result.get("finish_reason") or last_finish_reason)
            if llm_result.get("error"):
                repair_feedback = "未返回可用正文，请优先输出四个必填字段" if routed_type == "experiment_design" else ""
                model_errors.append({
                    "stage": "generation", "attempt": attempt_idx, "type": llm_result.get("error_type", "provider_error"),
                    "http_status": llm_result.get("status_code"), "message": str(llm_result["error"]),
                    "finish_reason": llm_result.get("finish_reason"),
                    "reasoning_only": bool(llm_result.get("reasoning_only")),
                })
                merged_fail_reasons.append("provider_error")
                status = llm_result.get("status_code")
                if (isinstance(status, int) and 400 <= status < 500) or llm_result.get("error_type") in {
                    "configuration_error", "model_unavailable"
                }:
                    break
                continue

            raw_text = self._sanitize_answer(str(llm_result.get("text", "")))
            if routed_type == "experiment_design":
                design, issue = validate_design(self._extract_json_blob(raw_text), requested_variable(user_message))
                if issue:
                    merged_fail_reasons.append("invalid_design")
                    model_errors.append({
                        "stage": "validation", "attempt": attempt_idx, "type": "invalid_design",
                        "http_status": None, "message": issue,
                    })
                    repair_feedback = issue
                    continue
                rendered = render_design(design)
            else:
                rendered = self._render_structured_answer(routed_type, raw_text)
                if rendered is None:
                    merged_fail_reasons.append("json_parse_failed")
                    continue
            answer = self._sanitize_answer(rendered)
            quality_meta = self._quality_gate(answer, routed_type, last_finish_reason)
            if quality_meta["passed"]:
                return {
                    "answer": answer,
                    "question_type": routed_type,
                    "engine_used": "chat_agent",
                    "fallback_used": False,
                    "quality_meta": {
                        "passed": True,
                        "retry_count": attempt_idx - 1,
                        "fail_reasons": [],
                        "model_errors": model_errors,
                    },
                    "usage_meta": {
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": completion_tokens,
                        "finish_reason": last_finish_reason,
                        "provider": last_provider,
                        "history_turns": int(context.get("history_turns", 0)),
                    },
                    "runtime_ms": int((time.monotonic() - started_at) * 1000),
                }

            merged_fail_reasons.extend(quality_meta["fail_reasons"])

        fail_reasons = set(merged_fail_reasons)
        fallback = self._fallback_with_evidence(
            routed_type, user_message, selected_rows, model_errors, fail_reasons, report=str(context.get("report", "")),
        )
        return {
            "answer": fallback,
            "question_type": routed_type,
            "engine_used": "chat_agent",
            "fallback_used": True,
            "quality_meta": {
                "passed": False,
                "retry_count": attempt_idx - 1,
                "fail_reasons": sorted(fail_reasons),
                "model_errors": model_errors,
            },
            "usage_meta": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "finish_reason": last_finish_reason,
                "provider": last_provider,
                "history_turns": int(context.get("history_turns", 0)),
            },
            "runtime_ms": int((time.monotonic() - started_at) * 1000),
        }

    def run_stream(self, *, context, user_message, question_type, max_tokens=1100):
        # These routes return a validated result as a single event.
        rows = read_stat_rows(context.get("full_stats_output") or context.get("stats_output") or "")
        if question_type in INSIGHT_TYPES | {"experiment_design", "risk_attribution"} or (
            question_type == "auto" and (
                DESIGN_QUESTION.search(user_message) or RISK_QUESTION.search(user_message)
                or lookup_statistics(rows, user_message)
            )
        ):
            result = self.run(context=context, user_message=user_message, question_type=question_type, max_tokens=max_tokens)
            event = {
                "text": result["answer"], "done": True, "quality_meta": result["quality_meta"],
                "question_type": result["question_type"],
            }
            yield f"data: {json.dumps(event)}\n\n"
            return
        try:
            yield from self._run_stream(
                context=context, user_message=user_message, question_type=question_type, max_tokens=max_tokens,
            )
        except ModelAPIError:
            fallback = self._fallback_answer(question_type, ["provider_error"])
            result = {
                "text": fallback,
                "done": True,
                "quality_meta": {"passed": False, "fail_reasons": ["provider_error"]},
            }
            yield f"data: {json.dumps(result)}\n\n"

    def _run_stream(
        self,
        *,
        context: Dict[str, Any],
        user_message: str,
        question_type: str,
        max_tokens: int = 1100,
    ):
        routed_type = self.route_question_type(user_message, question_type)
        setting = {"aggressive": False, "repair": False}
        
        started_at = time.time()
        built = self._build_context(context, routed_type, aggressive=setting["aggressive"])
        messages = self._compose_messages(
            question_type=routed_type,
            question=user_message,
            built_context=built,
            repair=setting["repair"],
        )
        attempt_max_tokens = self._resolve_max_tokens(
            routed_type,
            int(max_tokens or 1100),
            1,
        )

        llm_result = self.client.call_chat(
            messages=messages,
            max_tokens=attempt_max_tokens,
            max_retries=1,
            retry_delay=0.8,
            stream=True
        )

        if isinstance(llm_result, dict) and llm_result.get("error"):
            fallback = self._fallback_answer(routed_type, ["provider_error"])
            yield f'data: {json.dumps({"text": fallback, "done": True, "quality_meta": {"passed": False, "fail_reasons": ["provider_error"]}})}\n\n'
            return

        full_text = ""
        last_finish_reason = "stop"
        is_structured = routed_type in {"summary", "risk_attribution", "action_plan"}

        if is_structured:
            for chunk in llm_result:
                full_text += chunk
            
            rendered = self._render_structured_answer(routed_type, full_text)
            if rendered is None:
                fallback = self._fallback_answer(routed_type, ["json_parse_failed"])
                yield f'data: {json.dumps({"text": fallback, "done": True, "quality_meta": {"passed": False, "fail_reasons": ["json_parse_failed"]}})}\n\n'
                return
            
            answer = self._sanitize_answer(rendered)
            quality_meta = self._quality_gate(answer, routed_type, last_finish_reason)
            
            if quality_meta["passed"]:
                yield f'data: {json.dumps({"text": answer, "done": True, "quality_meta": quality_meta})}\n\n'
            else:
                fallback = self._fallback_answer(routed_type, quality_meta["fail_reasons"])
                yield f'data: {json.dumps({"text": fallback, "done": True, "quality_meta": quality_meta})}\n\n'
        else:
            for chunk in llm_result:
                full_text += chunk
                yield f'data: {json.dumps({"text": chunk, "done": False})}\n\n'
            
            answer = self._sanitize_answer(full_text)
            quality_meta = self._quality_gate(answer, routed_type, last_finish_reason)
            
            yield f'data: {json.dumps({"done": True, "quality_meta": quality_meta, "final_text": answer})}\n\n'

