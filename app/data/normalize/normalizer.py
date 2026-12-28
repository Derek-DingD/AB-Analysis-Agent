from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd


META_ROW_PATTERNS = [
    r"^\s*ps[:：]?",
    r"^\s*\d+[、.．]",
    r"判定标准",
    r"计数口径",
    r"不统计",
    r"本报告",
]


@dataclass
class NormalizationResult:
    normalized_df: pd.DataFrame
    groups: List[str]
    metrics_by_group: Dict[str, List[str]]
    comparison_mode: str
    control_group: Optional[str]
    dropped_meta_rows: int = 0
    quality_flags: List[str] = field(default_factory=list)
    decisions: Dict[str, Any] = field(default_factory=dict)


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none"}:
        return ""
    return text


def _is_meta_text(value: Any) -> bool:
    text = _safe_text(value)
    if not text:
        return False
    lowered = text.lower()
    return any(re.search(pattern, lowered, flags=re.IGNORECASE) for pattern in META_ROW_PATTERNS)


def _normalize_group_name(value: str) -> str:
    raw = _safe_text(value).replace("\n", " ").strip()
    if not raw:
        return raw

    compact = raw.replace("组", "").replace(" ", "")
    # A\n50838 -> A, B（对照） -> B, C_123 -> C
    m = re.match(r"^([A-Za-z])(?:$|[（\(\-_0-9].*)", compact)
    if m:
        return m.group(1).upper()

    lowered = compact.lower()
    if "实验" in compact or "测试" in compact or lowered.startswith("treatment"):
        return "A"
    if "对照" in compact or lowered.startswith("control"):
        return "B"
    return compact


def _normalize_metric_name(value: str) -> str:
    metric = _safe_text(value).replace("\n", " ").strip()
    metric = re.sub(r"\s+", "", metric)
    return metric


def _extract_group_metric(col_name: str) -> Optional[Tuple[str, str]]:
    col = _safe_text(col_name)
    match = re.match(r"^([^_]+)_(.+)$", col)
    if not match:
        return None
    group = _normalize_group_name(match.group(1))
    metric = _normalize_metric_name(match.group(2))
    if not group or not metric:
        return None
    return group, metric


def _coerce_numeric_series(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(0)


def _has_beijing_layout(columns: Sequence[str]) -> bool:
    col_set = set(columns)
    return {"分组", "A", "B", "C", "成交人数", "成交人数.1", "成交人数.2"}.issubset(col_set)


def _has_liaoning_layout(columns: Sequence[str]) -> bool:
    col_list = list(columns)
    return any(str(c).startswith("A人数_") for c in col_list) and any(str(c).startswith("B人数_") for c in col_list)


def _normalize_beijing(df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    out = df.copy()
    out["分组"] = out["分组"].ffill()
    out["Unnamed: 1"] = out.get("Unnamed: 1", pd.Series(index=out.index, dtype="object")).fillna("整体")

    converted = pd.DataFrame(
        {
            "Dimension": out["分组"].replace({"人数": "总计"}),
            "Segment": out["Unnamed: 1"],
            "A_实验人数": _coerce_numeric_series(out["A"]),
            "A_成交数": _coerce_numeric_series(out["成交人数"]),
            "B_实验人数": _coerce_numeric_series(out["B"]),
            "B_成交数": _coerce_numeric_series(out["成交人数.1"]),
            "C_实验人数": _coerce_numeric_series(out["C"]),
            "C_成交数": _coerce_numeric_series(out["成交人数.2"]),
        }
    )

    is_total = converted["Dimension"].astype(str).eq("总计")
    if is_total.any():
        converted = pd.concat([converted[is_total], converted[~is_total]], ignore_index=True)
    return converted, {"layout": "beijing", "group_count": 3}


def _pick_liaoning_columns(columns: Sequence[str], group_prefix: str) -> Tuple[str, str]:
    matched = [str(c) for c in columns if str(c).startswith(f"{group_prefix}_")]
    if len(matched) < 2:
        raise ValueError(f"not enough metric columns for {group_prefix}")

    def suffix_value(col_name: str) -> float:
        suffix = col_name.split("_", 1)[1]
        try:
            return float(suffix)
        except ValueError:
            return -1.0

    ranked = sorted(matched, key=suffix_value, reverse=True)
    return ranked[0], ranked[1]


def _normalize_liaoning(df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    a_den, a_num = _pick_liaoning_columns(df.columns, "A人数")
    b_den, b_num = _pick_liaoning_columns(df.columns, "B人数")

    dim = df.get("Dimension", pd.Series(index=df.index, dtype="object")).replace("", "总计").fillna("总计")
    seg = df.get("Segment", pd.Series(index=df.index, dtype="object")).replace("", "整体").fillna("整体")

    converted = pd.DataFrame(
        {
            "Dimension": dim,
            "Segment": seg,
            "A_实验人数": _coerce_numeric_series(df[a_den]),
            "A_成交数": _coerce_numeric_series(df[a_num]),
            "B_实验人数": _coerce_numeric_series(df[b_den]),
            "B_成交数": _coerce_numeric_series(df[b_num]),
        }
    )
    is_total = converted["Dimension"].astype(str).eq("总计")
    if is_total.any():
        converted = pd.concat([converted[is_total], converted[~is_total]], ignore_index=True)

    decisions = {
        "layout": "liaoning",
        "column_mapping": {
            "A_实验人数": a_den,
            "A_成交数": a_num,
            "B_实验人数": b_den,
            "B_成交数": b_num,
        },
    }
    return converted, decisions


def _generic_normalize(df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, Any], int]:
    out = df.copy()
    if "Dimension" not in out.columns:
        out["Dimension"] = out.iloc[:, 0] if out.shape[1] > 0 else "总计"
    if "Segment" not in out.columns:
        out["Segment"] = out.iloc[:, 1] if out.shape[1] > 1 else "整体"

    out["Dimension"] = out["Dimension"].ffill()
    out["Segment"] = out["Segment"].fillna("整体")

    metric_columns = []
    renamed: Dict[str, str] = {}
    groups: Dict[str, List[str]] = {}

    for col in out.columns:
        if col in {"Dimension", "Segment"}:
            continue
        parsed = _extract_group_metric(str(col))
        if not parsed:
            continue
        group, metric = parsed
        new_col = f"{group}_{metric}"
        metric_columns.append(new_col)
        renamed[str(col)] = new_col
        groups.setdefault(group, []).append(metric)

    if not metric_columns:
        raise ValueError("no Group_Metric columns detected after normalization")

    out = out.rename(columns=renamed)

    # 过滤说明文字行：维度或分段命中说明文本 + 全指标几乎都为 0/空
    dropped_meta_rows = 0
    dropped_zero_separator_rows = 0
    keep_mask = []
    for _, row in out.iterrows():
        dim = row.get("Dimension", "")
        seg = row.get("Segment", "")
        metric_values = [_coerce_numeric_series(pd.Series([row.get(c, 0)])).iloc[0] for c in metric_columns]
        all_zero = all(float(v) == 0.0 for v in metric_values)
        is_meta = _is_meta_text(dim) or _is_meta_text(seg)
        seg_text = _safe_text(seg)
        # 常见的分组分隔空行：segment 为空且所有指标为 0，直接剔除。
        is_zero_separator = all_zero and not seg_text
        if is_meta and all_zero:
            keep_mask.append(False)
            dropped_meta_rows += 1
            continue
        if is_zero_separator:
            keep_mask.append(False)
            dropped_zero_separator_rows += 1
            continue
        keep_mask.append(True)

    out = out.loc[keep_mask].copy()
    out["Dimension"] = out["Dimension"].fillna("总计")
    out["Segment"] = out["Segment"].fillna("整体")
    decisions = {
        "layout": "generic",
        "dropped_meta_rows": dropped_meta_rows,
        "dropped_zero_separator_rows": dropped_zero_separator_rows,
    }
    return out, decisions, dropped_meta_rows + dropped_zero_separator_rows


def _collect_metrics_by_group(columns: Iterable[str]) -> Dict[str, List[str]]:
    metrics: Dict[str, List[str]] = {}
    for col in columns:
        parsed = _extract_group_metric(str(col))
        if not parsed:
            continue
        group, metric = parsed
        metrics.setdefault(group, [])
        if metric not in metrics[group]:
            metrics[group].append(metric)
    return {g: sorted(v) for g, v in sorted(metrics.items())}


def normalize_dataframe(
    df: pd.DataFrame,
    *,
    source_name: str = "",
    comparison_mode: Optional[str] = None,
    control_group: Optional[str] = None,
) -> NormalizationResult:
    cols = [str(c) for c in df.columns]
    quality_flags: List[str] = []
    decisions: Dict[str, Any] = {"source_name": source_name}
    dropped_meta_rows = 0

    if _has_beijing_layout(cols):
        normalized_df, local_decisions = _normalize_beijing(df)
        decisions.update(local_decisions)
        if comparison_mode is None:
            comparison_mode = "pairwise_all"
    elif _has_liaoning_layout(cols):
        normalized_df, local_decisions = _normalize_liaoning(df)
        decisions.update(local_decisions)
        quality_flags.append("inferred_metric_role_mapping")
        if comparison_mode is None:
            comparison_mode = "vs_control"
    else:
        normalized_df, local_decisions, dropped_meta_rows = _generic_normalize(df)
        decisions.update(local_decisions)
        if local_decisions.get("dropped_meta_rows", 0):
            quality_flags.append("meta_rows_filtered")
        if local_decisions.get("dropped_zero_separator_rows", 0):
            quality_flags.append("zero_separator_rows_filtered")
        if comparison_mode is None:
            comparison_mode = "vs_control"

    metrics_by_group = _collect_metrics_by_group(normalized_df.columns)
    groups = sorted(metrics_by_group.keys())

    if not groups or len(groups) < 2:
        raise ValueError(f"normalized groups are insufficient: {groups}")
    if control_group is None:
        if "B" in groups:
            control_group = "B"
        else:
            control_group = groups[0]

    return NormalizationResult(
        normalized_df=normalized_df,
        groups=groups,
        metrics_by_group=metrics_by_group,
        comparison_mode=comparison_mode,
        control_group=control_group,
        dropped_meta_rows=dropped_meta_rows,
        quality_flags=quality_flags,
        decisions=decisions,
    )


def plan_comparisons(groups: Sequence[str], *, mode: str = "vs_control", control_group: Optional[str] = None) -> List[Tuple[str, str]]:
    ordered = sorted(set(str(g) for g in groups if str(g).strip()))
    if len(ordered) < 2:
        raise ValueError("at least 2 groups are required")

    if mode == "pairwise_all":
        return [(left, right) for left, right in itertools.combinations(ordered, 2)]

    control = control_group if control_group in ordered else ("B" if "B" in ordered else ordered[0])
    pairs: List[Tuple[str, str]] = []
    for group in ordered:
        if group == control:
            continue
        pairs.append((group, control))
    if not pairs:
        raise ValueError("no treatment/control pair generated")
    return pairs


def build_pair_dataframe(df: pd.DataFrame, *, treatment_group: str, control_group: str) -> pd.DataFrame:
    base_cols = ["Dimension", "Segment"]
    for col in base_cols:
        if col not in df.columns:
            raise ValueError(f"missing required column: {col}")

    rename_map: Dict[str, str] = {}
    ordered_cols = list(base_cols)

    for col in df.columns:
        parsed = _extract_group_metric(str(col))
        if not parsed:
            continue
        group, metric = parsed
        if group == treatment_group:
            new_col = f"A_{metric}"
        elif group == control_group:
            new_col = f"B_{metric}"
        else:
            continue
        rename_map[str(col)] = new_col
        ordered_cols.append(str(col))

    if len(ordered_cols) <= 2:
        raise ValueError(
            f"no overlapping metrics found for treatment={treatment_group}, control={control_group}"
        )

    out = df[ordered_cols].copy().rename(columns=rename_map)
    return out


def extract_ate_rows(stats_output: str) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    metric_block = ""
    for line in stats_output.splitlines():
        header_match = re.search(r"【实验指标分析】(.+)$", line)
        if header_match:
            metric_block = header_match.group(1).strip()
            continue

        if not re.match(r"^\|\s*总计\s*\|", line.strip()):
            continue

        parts = [p.strip() for p in line.strip().strip("|").split("|")]
        if len(parts) < 8:
            continue
        rows.append(
            {
                "metric_block": metric_block or parts[1],
                "segment": parts[0],
                "metric": parts[1],
                "group_a_rate": parts[2],
                "group_b_rate": parts[3],
                "abs_lift": parts[4],
                "rel_lift": parts[5],
                "p_value": parts[6],
                "result": parts[7],
            }
        )
    return rows
