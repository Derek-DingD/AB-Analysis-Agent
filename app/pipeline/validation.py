"""Graph-only checks. Statistical calculations remain shared with the legacy engine."""

import math
import re
from decimal import Decimal

from ..agent.report import _render_tables


class AnalysisDataError(ValueError):
    """Invalid inputs must never bypass validation via legacy fallback."""


def validate_source_frame(frame):
    if frame.columns.duplicated().any():
        raise AnalysisDataError("存在重复列名，请明确各组指标列。")
    dimension = next((key for key in ("Dimension", "维度") if key in frame.columns), None)
    segment = next((key for key in ("Segment", "分段") if key in frame.columns), None)
    if dimension is None:
        return
    totals = frame[dimension].astype(str).str.contains(r"总计|Total|Overall", case=False, na=False)
    if totals.sum() > 1:
        raise AnalysisDataError("存在多条总体行，请确认唯一的总体统计，避免静默丢弃数据。")
    if segment and frame.loc[~totals].duplicated(subset=[dimension, segment]).any():
        raise AnalysisDataError("同一维度下存在重复分段，请先核对或汇总，避免覆盖数据。")


def validate_data(data, *, control_group=None):
    totals = data.get("total") if isinstance(data, dict) else None
    if not isinstance(totals, dict) or len(totals) < 2:
        raise AnalysisDataError("请补全数据：至少需要两个有效分组。")
    if any(not isinstance(metrics, dict) or not metrics for metrics in totals.values()):
        raise AnalysisDataError("请补全数据：各组必须包含有效指标。")
    control = control_group or next((name for name in ("B", "Control", "对照组", "对照", "对照-B") if name in totals), None)
    if control and control not in totals:
        raise AnalysisDataError(f"数据中找不到对照组 {control}。")
    control = control or next((name for name in totals if "control" in name.lower() or "对照" in name), None)
    control = control or list(totals)[1]
    candidates = ("users", "sample_size", "samples", "views", "sessions", "total")
    denominator = next((key for key in candidates if key in totals[control]), None)
    denominator = denominator or next((key for key in candidates if any(key in m for m in totals.values())), None)
    warnings = []
    if denominator is None:
        numeric = {k: v for k, v in totals[control].items() if isinstance(v, (int, float)) and math.isfinite(v) and v > 0}
        if not numeric:
            raise AnalysisDataError("无法识别统计分母，请提供各组样本量或明确分母字段。")
        denominator = max(numeric, key=numeric.get)
        warnings.append(f"沿用统计程序推断的分母 {denominator}，请确认其业务口径。")

    def check_groups(groups, scope, overall=False):
        if not isinstance(groups, dict):
            raise AnalysisDataError(f"{scope}的分组结构无效。")
        for group, metrics in groups.items():
            if not isinstance(metrics, dict):
                raise AnalysisDataError(f"{scope} / {group} 的指标结构无效。")
            for key, value in metrics.items():
                if value is not None and (
                    isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0
                ):
                    raise AnalysisDataError(f"{scope} / {group} / {key} 必须是有限的非负数。")
            base = metrics.get(denominator)
            if base is None or base <= 0:
                if overall:
                    raise AnalysisDataError(f"{scope} / {group} 的分母 {denominator} 缺失或不大于零。")
                warnings.append(f"{scope} / {group} 分母缺失或为零，相关细分标记为数据不足。")
            for key, value in metrics.items():
                if key == denominator or value is None:
                    continue
                # Match the existing calculation's CTR denominator selection.
                total_key = "views" if key == "clicks" and "views" in totals[control] else denominator
                total = metrics.get(total_key)
                if total is not None and value > total:
                    raise AnalysisDataError(
                        f"{scope} / {group} 的 {key} 大于分母 {total_key}，不适用于当前比例检验；"
                        "请核对计数单位和分母。"
                    )

    check_groups(totals, "总体", overall=True)
    numerators = set().union(*(set(m) for m in totals.values())) - {denominator}
    if not any(
        totals[control].get(key) is not None and any(
            group != control and metrics.get(key) is not None for group, metrics in totals.items()
        ) for key in numerators
    ):
        raise AnalysisDataError("未找到可跨组比较的指标，请补全两组的分子和分母。")
    segments = data.get("segments", {})
    if not isinstance(segments, dict):
        raise AnalysisDataError("细分数据结构无效。")
    for dimension, items in segments.items():
        if not isinstance(items, dict):
            raise AnalysisDataError(f"维度 {dimension} 的细分结构无效。")
        for segment, groups in items.items():
            check_groups(groups, f"{dimension} / {segment}")
    return {"passed": True, "denominator": denominator, "warnings": list(dict.fromkeys(warnings))}


def validate_report(report, rows, quality):
    """Conservative rule checks on model prose; program-generated tables are authoritative."""
    issues = []
    if not str(report or "").strip():
        issues.append("报告为空。")
    if rows and _render_tables(rows) not in str(report or ""):
        issues.append("报告未完整保留程序生成的统计表。")
    if quality.get("model_status") != "passed":
        issues.append(quality.get("issue") or "模型解读未生成。")
    # The PDF quotation was already checked against the supplied background. Its
    # design numbers are not claims about this run's statistical results.
    text = re.sub(r"(?m)^> PDF 依据.*$", "", quality.get("interpretation", ""))
    if not text:
        return list(dict.fromkeys(issues))
    if re.search(r"^\s*\|.+\|", text, re.MULTILINE):
        issues.append("模型解读包含自行生成的统计表。")
    overall = [row for row in rows if row.dimension is None]
    valid_groups = {group for row in overall for group in (row.treatment, row.control)}
    if any(group not in valid_groups for group in re.findall(r"\b([A-Z])\s*组", text)):
        issues.append("模型解读引用了不存在的分组。")
    # Numbers with units must occur in the supplied overall evidence, not merely in a PDF.
    evidence = quality.get("evidence", "")
    number = r"[-+]?\d+(?:\.\d+)?"
    unit_pattern = rf"({number})\s*(%|％|pp|个百分点)"
    normalize = lambda value, unit: (abs(Decimal(value)), "pp" if unit.lower() in {"pp", "个百分点"} else "%")
    allowed = {normalize(value, unit) for value, unit in re.findall(unit_pattern, evidence, re.IGNORECASE)}
    if any(normalize(value, unit) not in allowed for value, unit in re.findall(unit_pattern, text, re.IGNORECASE)):
        issues.append("模型解读包含无法在总体统计证据中核对的比例或差值。")
    counts = set(re.findall(r"\d+\*?/\d+", evidence))
    if any(value not in counts for value in re.findall(r"\d+\*?/\d+", text)):
        issues.append("模型解读中的分子或分母无法在总体统计证据中核对。")
    p_values = {Decimal(value) for value in re.findall(rf"p\s*=\s*({number})", evidence, re.IGNORECASE)}
    for operator, value in re.findall(rf"p\s*([=<>≤≥])\s*({number})", text, re.IGNORECASE):
        if operator == "=" and (Decimal(value) == 0 or Decimal(value) not in p_values):
            issues.append("模型解读的 p 值与统计证据不一致或将舍入值当作零。")
    for sentence in re.split(r"[。；;\n]", text):
        compact = re.sub(r"\s+|\*", "", sentence)
        matched = [row for row in overall if re.sub(r"\s+", "", row.cells[1]) in compact]
        if not matched and len(overall) == 1:
            matched = overall
        if len(matched) != 1:
            continue
        row = matched[0]
        if row.cells[-1] == "数据不足":
            continue
        rates = {row.treatment: Decimal(row.cells[2].split("%")[0]),
                 row.control: Decimal(row.cells[3].split("%")[0])}
        for group, value in re.findall(rf"([A-Z])组(?:(?![A-Z]组)[^，,。；%]){{0,30}}?({number})\s*[%％]", compact):
            if group in rates and Decimal(value) != rates[group]:
                issues.append("模型解读将比例对应到了错误的分组。")
        p_value = Decimal(row.cells[6])
        for operator, value in re.findall(rf"p\s*([<>≤≥])\s*({number})", sentence, re.IGNORECASE):
            if not p_value.is_finite():
                issues.append("当前总体统计没有可用 p 值，不能断言其范围。")
                continue
            threshold = Decimal(value)
            if not {"<": p_value < threshold, ">": p_value > threshold,
                    "≤": p_value <= threshold, "≥": p_value >= threshold}[operator]:
                issues.append("模型解读的 p 值范围与总体统计不一致。")
        negative = re.search(r"不显著|未[^，,]{0,12}显著|尚未[^，,]{0,12}显著|无[^，,]{0,6}显著|没有[^，,]{0,6}显著", compact)
        if "显著" in compact and (bool(negative) == (row.cells[-1] == "✅ 显著")):
            issues.append("模型解读的显著性判断与总体统计不一致。")
        delta = float(row.cells[4].removesuffix("pp"))
        for first, direction, second in re.findall(
            r"([A-Z])组[^。；]{0,45}?(高于|低于)[^。；]{0,20}?([A-Z])组", compact
        ):
            if {first, second} == {row.treatment, row.control} and delta:
                expected_positive = delta > 0 if first == row.treatment else delta < 0
                if (direction == "高于") != expected_positive:
                    issues.append("模型解读的组间方向与总体统计不一致。")
    return list(dict.fromkeys(issues))
