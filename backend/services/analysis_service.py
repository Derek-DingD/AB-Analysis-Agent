import shutil
import re
import time
from pathlib import Path
from typing import Optional
from uuid import uuid4

from fastapi import HTTPException, UploadFile

from app import ABAgent, AgentRuntime
from app.agent.agent import ExperimentPlanDataError
from app.pipeline.validation import AnalysisDataError
from ..config import (
    ALLOWED_ENGINES,
    ALLOWED_FILE_SUFFIXES,
    ALLOWED_PARSING_POLICIES,
    DEFAULT_ENGINE,
    DEFAULT_PARSING_POLICY,
    ROOT_DIR,
    UPLOAD_DIR,
)
from ..repositories.chat_repository import ChatRepository
from ..repositories.experiment_store import ExperimentStore


class AnalysisService:
    def __init__(self, chat_store: ChatRepository, experiment_store: ExperimentStore | None = None):
        self.chat_store = chat_store
        self.experiment_store = experiment_store
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    def normalize_engine(self, engine: Optional[str]) -> str:
        normalized = (engine or DEFAULT_ENGINE).strip().lower()
        if normalized not in ALLOWED_ENGINES:
            raise HTTPException(status_code=400, detail=f"engine must be one of: {', '.join(sorted(ALLOWED_ENGINES))}")
        return normalized

    def normalize_parsing_policy(self, policy: Optional[str]) -> str:
        normalized = (policy or DEFAULT_PARSING_POLICY).strip().lower()
        if normalized not in ALLOWED_PARSING_POLICIES:
            raise HTTPException(
                status_code=400,
                detail=f"parsing_policy must be one of: {', '.join(sorted(ALLOWED_PARSING_POLICIES))}",
            )
        return normalized

    @staticmethod
    def extract_ingestion_meta(artifacts: dict) -> dict:
        ingestion_meta = artifacts.get("ingestion_meta")
        if isinstance(ingestion_meta, dict) and ingestion_meta:
            return dict(ingestion_meta)
        raw_df_meta = artifacts.get("raw_df_meta", {})
        if isinstance(raw_df_meta, dict):
            nested = raw_df_meta.get("ingestion_meta")
            if isinstance(nested, dict):
                return dict(nested)
        return {}

    @staticmethod
    def should_exclude_local_file(path: Path) -> bool:
        rel = path.relative_to(ROOT_DIR).as_posix()
        # uploads 目录允许访问
        if rel.startswith(".cache/uploads/"):
            return False
        excluded_prefixes = ("archive", "apps/frontend", ".cache", ".git")
        if rel in excluded_prefixes:
            return True
        return any(rel.startswith(f"{prefix}/") for prefix in excluded_prefixes)

    @staticmethod
    def should_exclude_local_dir(path: Path) -> bool:
        # Prune heavy/non-business directories early to avoid full-tree scan cost.
        common_skip_names = {
            ".git",
            ".cache",
            "archive",
            "node_modules",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            "dist",
            "build",
            ".venv",
            "venv",
        }
        if path.name in common_skip_names:
            return True
        return AnalysisService.should_exclude_local_file(path)

    # Removed list_local_files method

    def resolve_local_file_path(self, file_path: str) -> Path:
        candidate = Path(file_path)
        if not candidate.is_absolute():
            candidate = (ROOT_DIR / candidate).resolve()
        else:
            candidate = candidate.resolve()

        try:
            candidate.relative_to(ROOT_DIR)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="file_path must be inside project root") from exc

        # Fallback: if file doesn't exist, check in UPLOAD_DIR for uploaded files with uuid prefixes
        if not candidate.exists() or not candidate.is_file():
            from ..config import UPLOAD_DIR
            if UPLOAD_DIR.exists():
                for p in UPLOAD_DIR.iterdir():
                    if p.is_file() and p.name.endswith(f"_{candidate.name}"):
                        candidate = p
                        break

        if not candidate.exists() or not candidate.is_file():
            raise HTTPException(status_code=404, detail="Local file not found")
        if candidate.suffix.lower() not in ALLOWED_FILE_SUFFIXES:
            raise HTTPException(status_code=400, detail="Only Excel or CSV files are supported")
        if self.should_exclude_local_file(candidate):
            raise HTTPException(status_code=400, detail="This file path is not available for local analysis")

        return candidate

    def create_chat_session(self, payload: dict) -> str:
        plan_id = payload.get("experiment_plan_id")
        if plan_id and not payload.get("stats_output"):
            raise ExperimentPlanDataError("结果文件未生成可用统计，无法关联已确认方案。")
        plan_options = {"experiment_plan_id": plan_id} if plan_id else {}
        return self.chat_store.create_session(
            file=payload.get("file"),
            report=payload.get("report", ""),
            stats_output=payload.get("stats_output", ""),
            generated_at=payload.get("generated_at"),
            title=payload.get("title") or "分析会话",
            **plan_options,
        )

    @staticmethod
    def build_analysis_evidence(report: str, stats_output: str) -> dict:
        report_text = str(report or "").strip()
        stats_text = str(stats_output or "")
        significant_lines = []
        total_lines = []
        for line in stats_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if "✅ 显著" in stripped and stripped.startswith("|"):
                significant_lines.append(stripped)
            if re.match(r"^\|\s*总计\s*\|", stripped):
                total_lines.append(stripped)

        return {
            "report_summary": report_text[:500],
            "ate_total_rows": total_lines[:8],
            "significant_rows": significant_lines[:16],
        }

    def persist_session_evidence(self, session_id: str, report: str, stats_output: str) -> None:
        evidence = self.build_analysis_evidence(report, stats_output)
        self.chat_store.update_session_evidence(session_id, evidence)

    def run_analysis(
        self,
        file_path: Path,
        engine: Optional[str] = None,
        parsing_policy: Optional[str] = None,
        persist_payload: Optional[dict] = None,
        pdf_text: Optional[str] = None,
        experiment_plan: dict | None = None,
    ) -> dict:
        requested_engine = self.normalize_engine(engine)
        resolved_policy = self.normalize_parsing_policy(parsing_policy)
        agent = ABAgent(parsing_policy=resolved_policy, experiment_plan=experiment_plan) if experiment_plan else ABAgent(
            parsing_policy=resolved_policy
        )

        if requested_engine == "graph":
            runtime = AgentRuntime(agent=agent)
            try:
                return runtime.run_with_artifacts(
                    str(file_path),
                    persist_payload=persist_payload,
                    persist_callback=self.create_chat_session if persist_payload else None,
                    allow_fallback=True,
                    pdf_text=pdf_text,
                )
            except AnalysisDataError as exc:
                raise HTTPException(422, str(exc)) from exc

        start_at = time.time()
        trace_id = uuid4().hex
        artifacts = agent.run_with_artifacts(str(file_path), pdf_text=pdf_text)
        runtime_ms = int((time.time() - start_at) * 1000)

        result = {
            **artifacts,
            "trace_id": trace_id,
            "engine_used": "legacy",
            "fallback_used": False,
            "runtime_ms": runtime_ms,
            "engine_version": "legacy-v1",
            "errors": [],
            "idempotent_hit": False,
        }
        if persist_payload:
            result["session_id"] = self.create_chat_session(
                {
                    **persist_payload,
                    "report": result.get("report", ""),
                    "stats_output": result.get("stats_output", ""),
                    "generated_at": result.get("generated_at", int(time.time())),
                    "trace_id": trace_id,
                    "engine_used": "legacy",
                    "fallback_used": False,
                    "runtime_ms": runtime_ms,
                }
            )
        return result

    def analyze_local(
        self,
        file_path: str,
        engine: Optional[str] = None,
        parsing_policy: Optional[str] = None,
        pdf_text: Optional[str] = None,
    ) -> dict:
        target_path = self.resolve_local_file_path(file_path)
        normalized_engine = self.normalize_engine(engine)
        normalized_parsing_policy = self.normalize_parsing_policy(parsing_policy)
        relative_path = target_path.relative_to(ROOT_DIR).as_posix()

        artifacts = self.run_analysis(
            target_path,
            engine=normalized_engine,
            parsing_policy=normalized_parsing_policy,
            persist_payload={
                "file": relative_path,
                "title": f"本地分析: {relative_path}",
            },
            pdf_text=pdf_text,
        )
        ingestion_meta = self.extract_ingestion_meta(artifacts)
        session_id = artifacts.get("session_id")
        if not session_id:
            session_id = self.create_chat_session(
                {
                    "file": relative_path,
                    "title": f"本地分析: {relative_path}",
                    "report": artifacts.get("report", ""),
                    "stats_output": artifacts.get("stats_output", ""),
                    "generated_at": artifacts.get("generated_at", int(time.time())),
                }
            )
        self.persist_session_evidence(session_id, artifacts.get("report", ""), artifacts.get("stats_output", ""))
        return {
            "report": artifacts.get("report", ""),
            "file": relative_path,
            "session_id": session_id,
            "request_id": artifacts.get("trace_id"),
            "engine_requested": normalized_engine,
            "engine_used": artifacts.get("engine_used", "legacy"),
            "trace_id": artifacts.get("trace_id"),
            "fallback_used": bool(artifacts.get("fallback_used", False)),
            "runtime_ms": int(artifacts.get("runtime_ms", 0)),
            "storage_backend": getattr(self.chat_store, "storage_backend", "unknown"),
            "parsing_mode": ingestion_meta.get("parsing_mode", "legacy_raw"),
            "parsing_policy": ingestion_meta.get("policy", normalized_parsing_policy),
            "quality_flags": ingestion_meta.get("quality_flags", []),
            "dropped_rows": int(ingestion_meta.get("dropped_rows", 0)),
            "dropped_meta_rows": int(ingestion_meta.get("dropped_meta_rows", 0)),
            "ingestion_meta": ingestion_meta,
            "validation": artifacts.get("validation", {}),
            "analysis_meta": {
                "file": relative_path,
                "generated_at": artifacts.get("generated_at", int(time.time())),
                "engine_used": artifacts.get("engine_used", "legacy"),
                "trace_id": artifacts.get("trace_id"),
                "fallback_used": bool(artifacts.get("fallback_used", False)),
                "runtime_ms": int(artifacts.get("runtime_ms", 0)),
                "parsing_mode": ingestion_meta.get("parsing_mode", "legacy_raw"),
                "parsing_policy": ingestion_meta.get("policy", normalized_parsing_policy),
                "quality_flags": ingestion_meta.get("quality_flags", []),
                "dropped_rows": int(ingestion_meta.get("dropped_rows", 0)),
                "dropped_meta_rows": int(ingestion_meta.get("dropped_meta_rows", 0)),
            },
        }

    @staticmethod
    def _plan_background(plan):
        a = " ".join(plan["a_level"].split()).rstrip("。")
        b = " ".join(plan["b_level"].split()).rstrip("。")
        fixed = " ".join(plan["fixed_value"].split()).rstrip("。")
        other = {"优惠": "触达方式", "触达方式": "优惠"}.get(plan["variable"], "其他实验条件")
        a_role, b_role = ("对照组", "实验组") if plan["control_group"] == "A" else ("实验组", "对照组")
        return (
            f"实验假设：{plan['idea']}\n"
            f"A 组为{a_role}，设置为{a}。B 组为{b_role}，设置为{b}。\n"
            f"两组{other}均为{fixed}，观测窗为分组后 {plan['window_days']} 天。\n"
            f"主指标：{plan['primary_metric']}\n"
            f"分母：{plan['denominator']}"
        )

    def analyze_upload(
        self,
        file: UploadFile,
        pdf_file: Optional[UploadFile] = None,
        pdf_text: Optional[str] = None,
        engine: Optional[str] = None,
        parsing_policy: Optional[str] = None,
        experiment_plan_id: Optional[str] = None,
    ) -> dict:
        experiment_plan = None
        if experiment_plan_id:
            experiment_plan = self.experiment_store.get(experiment_plan_id) if self.experiment_store else None
            if not experiment_plan:
                raise HTTPException(404, "找不到已确认的方案版本。")
        if not file.filename or Path(file.filename).suffix.lower() not in ALLOWED_FILE_SUFFIXES:
            raise HTTPException(status_code=400, detail="Only Excel or CSV files are supported")

        normalized_engine = self.normalize_engine(engine)
        normalized_parsing_policy = self.normalize_parsing_policy(parsing_policy)
        safe_name = Path(file.filename).name
        target_file = UPLOAD_DIR / f"{uuid4().hex}_{safe_name}"

        with target_file.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        resolved_pdf_text = pdf_text
        if not resolved_pdf_text and pdf_file and pdf_file.filename:
            try:
                import pdfplumber
                pdf_file.file.seek(0)
                with pdfplumber.open(pdf_file.file) as pdf:
                    text_list = []
                    for page in pdf.pages:
                        t = page.extract_text()
                        if t:
                            text_list.append(t)
                    resolved_pdf_text = "\n".join(text_list)
                import logging
                logging.getLogger(__name__).info(f"Extracted {len(resolved_pdf_text)} chars from uploaded PDF: {pdf_file.filename}")
            except Exception as e:
                import logging
                logging.getLogger(__name__).error(f"Error parsing uploaded PDF: {e}")

        if experiment_plan:
            resolved_pdf_text = self._plan_background(experiment_plan)

        try:
            artifacts = self.run_analysis(
                target_file,
                engine=normalized_engine,
                parsing_policy=normalized_parsing_policy,
                persist_payload={
                    "file": safe_name,
                    "title": f"上传分析: {safe_name}",
                    **({"experiment_plan_id": experiment_plan_id} if experiment_plan_id else {}),
                },
                pdf_text=resolved_pdf_text,
                **({"experiment_plan": experiment_plan} if experiment_plan else {}),
            )
        except ExperimentPlanDataError as exc:
            target_file.unlink(missing_ok=True)
            raise HTTPException(422, str(exc)) from exc
        except Exception:
            target_file.unlink(missing_ok=True)
            raise
        ingestion_meta = self.extract_ingestion_meta(artifacts)
        session_id = artifacts.get("session_id")
        if not session_id:
            session_id = self.create_chat_session(
                {
                    "file": safe_name,
                    "title": f"上传分析: {safe_name}",
                    **({"experiment_plan_id": experiment_plan_id} if experiment_plan_id else {}),
                    "report": artifacts.get("report", ""),
                    "stats_output": artifacts.get("stats_output", ""),
                    "generated_at": artifacts.get("generated_at", int(time.time())),
                }
            )
        self.persist_session_evidence(session_id, artifacts.get("report", ""), artifacts.get("stats_output", ""))

        return {
            "report": artifacts.get("report", ""),
            "session_id": session_id,
            **({"experiment_plan": experiment_plan} if experiment_plan else {}),
            "request_id": artifacts.get("trace_id"),
            "engine_requested": normalized_engine,
            "engine_used": artifacts.get("engine_used", "legacy"),
            "trace_id": artifacts.get("trace_id"),
            "fallback_used": bool(artifacts.get("fallback_used", False)),
            "runtime_ms": int(artifacts.get("runtime_ms", 0)),
            "storage_backend": getattr(self.chat_store, "storage_backend", "unknown"),
            "parsing_mode": ingestion_meta.get("parsing_mode", "legacy_raw"),
            "parsing_policy": ingestion_meta.get("policy", normalized_parsing_policy),
            "quality_flags": ingestion_meta.get("quality_flags", []),
            "dropped_rows": int(ingestion_meta.get("dropped_rows", 0)),
            "dropped_meta_rows": int(ingestion_meta.get("dropped_meta_rows", 0)),
            "ingestion_meta": ingestion_meta,
            "validation": artifacts.get("validation", {}),
            "analysis_meta": {
                "file": safe_name,
                "generated_at": artifacts.get("generated_at", int(time.time())),
                "engine_used": artifacts.get("engine_used", "legacy"),
                "trace_id": artifacts.get("trace_id"),
                "fallback_used": bool(artifacts.get("fallback_used", False)),
                "runtime_ms": int(artifacts.get("runtime_ms", 0)),
                "parsing_mode": ingestion_meta.get("parsing_mode", "legacy_raw"),
                "parsing_policy": ingestion_meta.get("policy", normalized_parsing_policy),
                "quality_flags": ingestion_meta.get("quality_flags", []),
                "dropped_rows": int(ingestion_meta.get("dropped_rows", 0)),
                "dropped_meta_rows": int(ingestion_meta.get("dropped_meta_rows", 0)),
            },
        }
