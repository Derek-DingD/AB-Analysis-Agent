from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from .reader import load_data
from ..normalize.normalizer import normalize_dataframe

from ..contracts import IngestionMeta, IngestionResult
from ..policies import ParsingPolicy, env_default_policy, env_ingestion_enabled, resolve_parsing_policy


class ParsingError(RuntimeError):
    """Raised when ingestion/normalization fails under strict policy."""


def _collect_group_metrics(columns: Sequence[str]) -> Tuple[List[str], Dict[str, List[str]]]:
    groups: Dict[str, List[str]] = {}
    for col in columns:
        text = str(col)
        if text in {"Dimension", "Segment"}:
            continue
        if "_" not in text:
            continue
        group, metric = text.split("_", 1)
        group = group.strip()
        metric = metric.strip()
        if not group or not metric:
            continue
        groups.setdefault(group, [])
        if metric not in groups[group]:
            groups[group].append(metric)
    metrics_by_group = {g: sorted(v) for g, v in sorted(groups.items())}
    return sorted(metrics_by_group.keys()), metrics_by_group


class DataIngestionService:
    def __init__(
        self,
        *,
        enabled: Optional[bool] = None,
        default_policy: Optional[ParsingPolicy] = None,
    ):
        self.enabled = env_ingestion_enabled(default=False) if enabled is None else bool(enabled)
        self.default_policy = default_policy or env_default_policy(default=ParsingPolicy.AUTO)

    def ingest(
        self,
        file_path: str,
        *,
        source_name: str = "",
        policy: Optional[object] = None,
    ) -> IngestionResult:
        resolved_policy = resolve_parsing_policy(policy, default=self.default_policy)
        raw_df = load_data(file_path)
        if raw_df is None or raw_df.empty:
            raise ParsingError("load_data returned empty dataframe")

        if not self.enabled or resolved_policy == ParsingPolicy.LEGACY:
            groups, metrics_by_group = _collect_group_metrics(list(raw_df.columns))
            return IngestionResult(
                dataframe=raw_df,
                meta=IngestionMeta(
                    enabled=self.enabled,
                    policy=resolved_policy.value,
                    parsing_mode="legacy_raw",
                    groups=groups,
                    metrics_by_group=metrics_by_group,
                ),
            )

        try:
            normalized = normalize_dataframe(raw_df, source_name=source_name)
            dropped_rows = max(int(raw_df.shape[0]) - int(normalized.normalized_df.shape[0]), 0)
            meta = IngestionMeta(
                enabled=True,
                policy=resolved_policy.value,
                parsing_mode=f"normalized_{normalized.decisions.get('layout', 'generic')}",
                fallback_used=False,
                quality_flags=list(normalized.quality_flags),
                dropped_rows=dropped_rows,
                dropped_meta_rows=int(normalized.dropped_meta_rows),
                groups=list(normalized.groups),
                metrics_by_group=dict(normalized.metrics_by_group),
                comparison_mode=normalized.comparison_mode,
                control_group=normalized.control_group,
                mapping_decisions=dict(normalized.decisions),
            )
            return IngestionResult(dataframe=normalized.normalized_df, meta=meta)
        except Exception as exc:
            if resolved_policy == ParsingPolicy.STRICT:
                raise ParsingError(f"normalization failed in strict mode: {exc}") from exc

            groups, metrics_by_group = _collect_group_metrics(list(raw_df.columns))
            meta = IngestionMeta(
                enabled=True,
                policy=resolved_policy.value,
                parsing_mode="legacy_fallback",
                fallback_used=True,
                quality_flags=["normalization_fallback_legacy"],
                groups=groups,
                metrics_by_group=metrics_by_group,
                mapping_decisions={"error": str(exc)},
            )
            return IngestionResult(dataframe=raw_df, meta=meta)
