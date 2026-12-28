import hashlib
import json
import os
import threading
import time
import traceback
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from uuid import uuid4

from ..data.input.ingestion import DataIngestionService
from .events import log_event, start_span
from ..agent.agent import ABAgent, ExperimentPlanDataError
from ..agent.client.client import ModelAPIError
from ..agent.report import build_local_report
from .state import RuntimeState
from .validation import AnalysisDataError, validate_data, validate_report, validate_source_frame

PersistCallback = Callable[[Dict[str, Any]], Optional[str]]


class GraphPersistenceError(RuntimeError):
    """A storage failure should retry storage, never rerun analysis via legacy."""


class AgentRuntime:
    _idempotency_cache: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    _idempotency_lock = threading.Lock()
    _idempotency_ttl_seconds = int(os.getenv("AB_AGENT_RUNTIME_CACHE_TTL_SECONDS", "600"))
    _idempotency_max_entries = int(os.getenv("AB_AGENT_RUNTIME_CACHE_MAX_ENTRIES", "256"))

    def __init__(self, agent: Optional[ABAgent] = None, engine_version: str = "graph-v2", max_report_attempts=2):
        self.agent = agent or ABAgent()
        self.engine_version = engine_version
        self.max_report_attempts = max(1, min(int(max_report_attempts), 3))
        self.ingestion_service = getattr(self.agent, "ingestion_service", None) or DataIngestionService()
        self._graph = None
        self._trace_context: Dict[str, Dict[str, Any]] = {}
        self._trace_context_lock = threading.Lock()

    def run_with_artifacts(
        self,
        excel_path: str,
        *,
        session_id: Optional[str] = None,
        persist_callback: Optional[PersistCallback] = None,
        persist_payload: Optional[Dict[str, Any]] = None,
        allow_fallback: bool = True,
        pdf_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        start_at = time.time()
        trace_id = uuid4().hex
        file_hash = self._hash_file(excel_path)
        parsing_policy = str(getattr(self.agent, "parsing_policy", "") or "auto").strip().lower() or "auto"
        model_name = str(getattr(getattr(self.agent, "client", None), "model", "") or "unknown")
        requested_engine = "graph"
        options_hash = hashlib.sha256(json.dumps({
            "plan": getattr(self.agent, "experiment_plan", None), "pdf_text": pdf_text,
            "version": self.engine_version, "max_report_attempts": self.max_report_attempts,
        }, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        idempotency_key = f"{file_hash}:{requested_engine}:{parsing_policy}:{model_name}:{session_id or 'none'}:{options_hash}"
        cache_enabled = not (persist_callback is not None and session_id is None)

        if cache_enabled:
            cached = self._get_cached_result(idempotency_key)
            if cached:
                cloned = dict(cached)
                cloned["trace_id"] = trace_id
                cloned["idempotent_hit"] = True
                log_event("agent_runtime.idempotent_hit", trace_id, input_file=excel_path, idempotency_key=idempotency_key)
                return cloned

        initial_state = RuntimeState(
            session_id=session_id,
            input_file=str(excel_path),
            trace_id=trace_id,
            engine_version=self.engine_version,
            file_hash=file_hash,
            persist_payload=dict(persist_payload or {}),
            pdf_text=pdf_text,
        )

        with self._trace_context_lock:
            self._trace_context[trace_id] = {
                "df": None,
                "persist_callback": persist_callback,
            }

        log_event("agent_runtime.start", trace_id, input_file=excel_path, engine="graph")

        try:
            with start_span(
                "ab_analysis.runtime.run",
                trace_id,
                attributes={
                    "ab_analysis.engine_requested": "graph",
                    "ab_analysis.input_file": str(excel_path),
                },
            ):
                final_state: RuntimeState
                try:
                    graph = self._build_graph()
                    output = graph.invoke(self._state_dump(initial_state))
                    merged = {**self._state_dump(initial_state), **output}
                    final_state = RuntimeState(**merged)
                    if not final_state.generated_at:
                        final_state.generated_at = int(time.time())
                except (ModelAPIError, ExperimentPlanDataError, AnalysisDataError, GraphPersistenceError):
                    raise
                except Exception as exc:
                    final_state = self._run_fallback(initial_state, exc, allow_fallback=allow_fallback)

            runtime_ms = int((time.time() - start_at) * 1000)
            final_state.runtime_ms = runtime_ms

            if persist_callback and not final_state.persisted_session_id:
                payload = self._build_persist_payload(final_state)
                final_state.persisted_session_id = self._with_retry(
                    lambda: persist_callback(payload),
                    retries=3,
                    retry_delay=0.8,
                    trace_id=trace_id,
                    node_name="persist_node",
                )

            result = {
                "report": final_state.final_report,
                "stats_output": final_state.stats_output,
                "generated_at": final_state.generated_at or int(time.time()),
                "trace_id": final_state.trace_id,
                "engine_used": final_state.engine_used,
                "fallback_used": final_state.fallback_used,
                "runtime_ms": final_state.runtime_ms,
                "engine_version": final_state.engine_version,
                "errors": final_state.errors,
                "session_id": final_state.persisted_session_id,
                "raw_df_meta": final_state.raw_df_meta,
                "ingestion_meta": dict((final_state.raw_df_meta or {}).get("ingestion_meta", {})),
                "idempotent_hit": final_state.idempotent_hit,
                "validation": {
                    "data": final_state.data_validation,
                    "report": {
                        "passed": bool(final_state.report_quality.get("model_status") == "passed"
                                       and not final_state.report_issues),
                        "attempts": final_state.report_attempts,
                        "degraded": final_state.report_degraded,
                        "issues": final_state.report_issues,
                    },
                },
            }

            # 自动落盘归档与写入审计数据库
            from ..agent.agent import save_report_to_archive_and_db
            save_report_to_archive_and_db(
                excel_path=excel_path,
                report=result["report"],
                stats_output=result["stats_output"],
                ingestion_meta=result["ingestion_meta"],
                engine=result["engine_used"]
            )

            if cache_enabled and not final_state.report_degraded:
                self._set_cached_result(idempotency_key, result)

            log_event(
                "agent_runtime.complete",
                trace_id,
                input_file=excel_path,
                engine_used=result["engine_used"],
                fallback_used=result["fallback_used"],
                runtime_ms=result["runtime_ms"],
            )
            return result
        finally:
            with self._trace_context_lock:
                self._trace_context.pop(trace_id, None)

    def _run_fallback(self, initial_state: RuntimeState, exc: Exception, allow_fallback: bool) -> RuntimeState:
        trace_id = initial_state.trace_id
        err_msg = f"graph runtime error: {exc}"
        log_event("agent_runtime.graph_error", trace_id, error=err_msg, traceback=traceback.format_exc(limit=3))
        if not allow_fallback:
            raise exc

        artifacts = self.agent.run_with_artifacts(initial_state.input_file, pdf_text=initial_state.pdf_text)
        report = str(artifacts.get("report", ""))
        generated_at = int(artifacts.get("generated_at") or int(time.time()))
        payload = self._state_dump(initial_state)
        payload.update(
            {
                "final_report": report,
                "stats_output": str(artifacts.get("stats_output", "")),
                "generated_at": generated_at,
                "fallback_used": True,
                "engine_used": "legacy",
                "errors": [err_msg],
                "raw_df_meta": {
                    "ingestion_meta": dict(artifacts.get("ingestion_meta", {})),
                },
            }
        )
        return RuntimeState(**payload)

    def _build_graph(self):
        if self._graph is not None:
            return self._graph

        try:
            from langgraph.graph import END, StateGraph
        except Exception as exc:
            raise RuntimeError("LangGraph is not available. Install `langgraph` first.") from exc

        workflow = StateGraph(dict)
        workflow.add_node("ingest_node", self._ingest_node)
        workflow.add_node("normalize_node", self._normalize_node)
        workflow.add_node("validate_data_node", self._validate_data_node)
        workflow.add_node("stats_node", self._stats_node)
        workflow.add_node("report_node", self._report_node)
        workflow.add_node("validate_report_node", self._validate_report_node)
        workflow.add_node("local_report_node", self._local_report_node)
        workflow.add_node("persist_node", self._persist_node)

        workflow.set_entry_point("ingest_node")
        workflow.add_edge("ingest_node", "normalize_node")
        workflow.add_edge("normalize_node", "validate_data_node")
        workflow.add_edge("validate_data_node", "stats_node")
        workflow.add_edge("stats_node", "report_node")
        workflow.add_edge("report_node", "validate_report_node")
        workflow.add_conditional_edges("validate_report_node", self._report_route, {
            "retry": "report_node", "valid": "persist_node", "degraded": "local_report_node",
        })
        workflow.add_edge("local_report_node", "persist_node")
        workflow.add_edge("persist_node", END)
        self._graph = workflow.compile()
        return self._graph

    def _get_ctx(self, trace_id: str) -> Dict[str, Any]:
        with self._trace_context_lock:
            return self._trace_context.setdefault(trace_id, {"df": None, "persist_callback": None})

    def _ingest_node(self, state: Dict[str, Any]) -> Dict[str, Any]:
        trace_id = state["trace_id"]
        input_file = Path(state["input_file"])
        if not input_file.exists() or not input_file.is_file():
            raise FileNotFoundError(f"Input file not found: {input_file}")
        if input_file.suffix.lower() not in {".xlsx", ".xls", ".csv"}:
            raise ValueError("Only Excel/CSV files are supported.")

        ingestion = self.ingestion_service.ingest(
            str(input_file),
            source_name=input_file.name,
            policy=getattr(self.agent, "parsing_policy", None),
        )
        df = ingestion.dataframe
        if df is None or df.empty:
            raise AnalysisDataError("文件为空，请补充实验数据。")

        ctx = self._get_ctx(trace_id)
        ctx["df"] = df
        ingestion_meta = ingestion.meta.model_dump() if hasattr(ingestion.meta, "model_dump") else ingestion.meta.dict()
        raw_df_meta = {
            "rows": int(df.shape[0]),
            "cols": int(df.shape[1]),
            "columns": [str(c) for c in list(df.columns)],
            "file_hash": state.get("file_hash", ""),
            "ingestion_meta": ingestion_meta,
        }
        log_event(
            "agent_runtime.node_ingest",
            trace_id,
            rows=raw_df_meta["rows"],
            cols=raw_df_meta["cols"],
            parsing_mode=ingestion_meta.get("parsing_mode"),
            quality_flags=ingestion_meta.get("quality_flags", []),
        )
        return {**state, "raw_df_meta": raw_df_meta}

    def _normalize_node(self, state: Dict[str, Any]) -> Dict[str, Any]:
        trace_id = state["trace_id"]
        ctx = self._get_ctx(trace_id)
        df = ctx.get("df")
        if df is None:
            raise RuntimeError("DataFrame context missing before normalize_node.")

        validate_source_frame(df)
        structured_data = self.agent.convert_dataframe_to_structured(df)
        if "error" in structured_data:
            raise AnalysisDataError(str(structured_data.get("error")))

        log_event("agent_runtime.node_normalize", trace_id, total_groups=len(structured_data.get("total", {})))
        return {**state, "structured_data": structured_data}

    def _validate_data_node(self, state):
        plan = getattr(self.agent, "experiment_plan", None)
        if plan and set(state["structured_data"].get("total", {})) != {"A", "B"}:
            raise ExperimentPlanDataError("此方案只接受标明 A 组和 B 组的结果数据。")
        validation = validate_data(state["structured_data"], control_group=plan["control_group"] if plan else None)
        log_event("agent_runtime.node_validate_data", state["trace_id"], **validation)
        return {**state, "data_validation": validation}

    def _stats_node(self, state: Dict[str, Any]) -> Dict[str, Any]:
        trace_id = state["trace_id"]
        stats_output, rows = self.agent.collect_statistics(state.get("structured_data", {}))
        if not rows or not any(row.dimension is None and row.cells[-1] != "数据不足" for row in rows):
            raise AnalysisDataError("未生成可比较的总体统计，请核对两组指标的分子和分母。")
        validation = dict(state.get("data_validation", {}))
        if any(row.cells[-1] == "数据不足" for row in rows):
            validation["warnings"] = [*validation.get("warnings", []), "部分指标或细分缺少双组有效数据，已标记为数据不足。"]
        log_event("agent_runtime.node_stats", trace_id, stats_chars=len(stats_output), stat_rows=len(rows))
        # Rows are consumed by the report node within this run.
        return {**state, "stats_output": stats_output, "stat_rows": rows, "data_validation": validation}

    def _report_node(self, state: Dict[str, Any]) -> Dict[str, Any]:
        quality = {}
        attempts = state.get("report_attempts", 0) + 1
        try:
            final_report = self.agent.generate_report(
                state["stat_rows"], pdf_text=state.get("pdf_text"), quality=quality,
                feedback="；".join(state.get("report_issues", [])),
            )
        except ModelAPIError as exc:
            if not exc.retryable:
                raise
            quality = {"model_status": "unavailable", "issue": str(exc), "retryable": True}
            final_report = ""
        except Exception:
            # Retain computed evidence even if the report component itself fails.
            quality = {"model_status": "invalid_output", "issue": "报告生成失败。", "retryable": True}
            final_report = ""
        log_event("agent_runtime.node_report", state["trace_id"], response_chars=len(final_report))
        return {**state, "final_report": final_report, "generated_at": int(time.time()),
                "report_quality": quality, "report_attempts": attempts}

    def _validate_report_node(self, state):
        quality = state["report_quality"]
        issues = validate_report(state["final_report"], state["stat_rows"], quality)
        errors = list(state.get("errors", []))
        if issues:
            errors.append(f"报告第 {state['report_attempts']} 次校验失败：{'；'.join(issues)}")
        log_event("agent_runtime.node_validate_report", state["trace_id"], issues=issues,
                  attempts=state["report_attempts"])
        return {**state, "report_issues": issues, "errors": errors}

    def _report_route(self, state):
        if not state["report_issues"]:
            return "valid"
        if state["report_attempts"] < self.max_report_attempts and state["report_quality"].get("retryable", True):
            return "retry"
        return "degraded"

    def _local_report_node(self, state):
        report = build_local_report(state["stat_rows"], pdf_text=state.get("pdf_text"))
        issues = "；".join(state["report_issues"])
        report += f"\n\n> 模型解读未生成或未通过校验，已保留程序生成的结论和完整统计表。{issues}"
        return {**state, "final_report": report, "report_degraded": True}

    def _persist_node(self, state: Dict[str, Any]) -> Dict[str, Any]:
        trace_id = state["trace_id"]
        warnings = state.get("data_validation", {}).get("warnings", [])
        if warnings:
            state = {**state, "final_report": state["final_report"] + "\n\n> 数据口径提示：" + "；".join(warnings)}
        callback = self._get_ctx(trace_id).get("persist_callback")
        if not callback:
            return state

        payload = self._build_persist_payload(RuntimeState(**state))
        try:
            session_id = self._with_retry(
                lambda: callback(payload), retries=3, retry_delay=0.8,
                trace_id=trace_id, node_name="persist_node",
            )
        except Exception as exc:
            raise GraphPersistenceError("结果保存失败，请重试保存。") from exc
        log_event("agent_runtime.node_persist", trace_id, session_id=session_id)
        return {**state, "persisted_session_id": session_id}

    def _build_persist_payload(self, state: RuntimeState) -> Dict[str, Any]:
        payload = dict(state.persist_payload or {})
        payload.setdefault("report", state.final_report)
        payload.setdefault("stats_output", state.stats_output)
        payload.setdefault("generated_at", state.generated_at or int(time.time()))
        payload.setdefault("trace_id", state.trace_id)
        payload.setdefault("engine_used", state.engine_used)
        payload.setdefault("fallback_used", state.fallback_used)
        payload.setdefault("runtime_ms", state.runtime_ms)
        payload.setdefault("engine_version", state.engine_version)
        return payload

    def _state_dump(self, state: RuntimeState) -> Dict[str, Any]:
        if hasattr(state, "model_dump"):
            return state.model_dump()
        return state.dict()

    def _with_retry(
        self,
        fn: Callable[[], Any],
        *,
        retries: int,
        retry_delay: float,
        trace_id: str,
        node_name: str,
    ) -> Any:
        last_err = None
        delay = retry_delay
        for attempt in range(1, retries + 1):
            try:
                return fn()
            except Exception as exc:
                last_err = exc
                log_event(
                    "agent_runtime.retry",
                    trace_id,
                    node=node_name,
                    attempt=attempt,
                    retries=retries,
                    error=str(exc),
                )
                if isinstance(exc, ModelAPIError) and not exc.retryable:
                    raise
                if attempt < retries:
                    time.sleep(delay)
                    delay *= 2
        if isinstance(last_err, ModelAPIError):
            raise last_err
        raise RuntimeError(f"{node_name} failed after {retries} attempts: {last_err}") from last_err

    def _hash_file(self, file_path: str) -> str:
        sha256 = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                sha256.update(chunk)
        return sha256.hexdigest()

    def _prune_cache_locked(self, now: float) -> None:
        expired_keys = []
        for key, entry in self._idempotency_cache.items():
            if float(entry.get("expires_at", 0)) <= now:
                expired_keys.append(key)
        for key in expired_keys:
            self._idempotency_cache.pop(key, None)

        while len(self._idempotency_cache) > max(1, self._idempotency_max_entries):
            self._idempotency_cache.popitem(last=False)

    def _get_cached_result(self, key: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        with self._idempotency_lock:
            self._prune_cache_locked(now)
            entry = self._idempotency_cache.pop(key, None)
            if not entry:
                return None
            if float(entry.get("expires_at", 0)) <= now:
                return None
            self._idempotency_cache[key] = entry
            result = dict(entry.get("result", {}))
            return result or None

    def _set_cached_result(self, key: str, result: Dict[str, Any]) -> None:
        now = time.time()
        with self._idempotency_lock:
            self._prune_cache_locked(now)
            self._idempotency_cache.pop(key, None)
            self._idempotency_cache[key] = {
                "result": dict(result),
                "expires_at": now + max(1, self._idempotency_ttl_seconds),
            }
            self._prune_cache_locked(now)
