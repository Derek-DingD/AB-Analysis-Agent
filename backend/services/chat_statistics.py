import re
import unicodedata
from collections import defaultdict

from app.calculation.proportional.stats import StatRow

COMPARISON = re.compile(r"^实验分组对比: (.+) \(实验组\) vs (.+) \(对照组\)$")
DIMENSION = re.compile(r"^--- 维度: (.+) ---$")
LOOKUP_FIELDS = re.compile(r"查|样本量|显著性|多少|分别为|给出")
INTERPRETATION = re.compile(r"为什么|原因|归因|解释|机制|贡献|风险|建议|推广|设计|下一轮|下一次")
METRIC_ALIASES = {
    "iphone购买人数率": ("购买转化率", "iphone购买率", "购买率", "总so转化率", "totalso转化率", "so转化率"),
    "iphone购买合约人数率": ("合约转化率", "合约购买率", "合约so转化率"),
    "总so转化率": ("购买转化率", "totalso转化率", "so转化率"),
    "实际外呼率": ("外呼率",),
    "外呼接通人数率": ("外呼接通率", "接通率"),
}


def _normalize(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).lower())


def read_stat_rows(stats_output):
    """Read the complete stored statistics, preserving arm and dimension labels."""
    rows = []
    arms = None
    dimension = None
    for raw_line in stats_output.splitlines():
        line = raw_line.strip().removeprefix("📊 ").strip()
        comparison = COMPARISON.fullmatch(line)
        if comparison:
            arms = comparison.groups()
            dimension = None
        elif line.startswith(("【实验指标分析】", "--- 总体效果")):
            dimension = None
        elif match := DIMENSION.fullmatch(line):
            dimension = match[1]
        elif arms and line.startswith("|") and line.endswith("|"):
            cells = tuple(cell.strip() for cell in line[1:-1].split("|"))
            if len(cells) == 8 and cells[-1] in {"✅ 显著", "❌ 不显著", "数据不足"}:
                if dimension or cells[0] == "总计":
                    rows.append(StatRow(*arms, dimension, cells, "*" in cells[2] or "*" in cells[3]))
    return rows


def _contains(query, label):
    # Reject partial matches such as 3年以上 inside 13年以上.
    prefix = r"(?<![0-9])" if label[0].isdigit() else ""
    suffix = r"(?![0-9])" if label[-1].isdigit() else ""
    return re.search(prefix + re.escape(label) + suffix, query) is not None


def _mentioned_metrics(query, rows):
    matches = []
    for metric in dict.fromkeys(row.cells[1] for row in rows):
        name = _normalize(metric)
        for label in (name, *METRIC_ALIASES.get(name, ())):
            for found in re.finditer(re.escape(label), query):
                matches.append((metric, found.start(), found.end()))
    return {
        metric for metric, start, end in matches
        if not any(other_start <= start and end <= other_end and (other_start, other_end) != (start, end)
                   for _, other_start, other_end in matches)
    }


def lookup_statistics(rows, question):
    if not rows or not LOOKUP_FIELDS.search(question) or INTERPRETATION.search(question):
        return None

    query = _normalize(question)
    metrics = _mentioned_metrics(query, rows)
    if not metrics:
        return None

    dimensions = {row.dimension for row in rows if row.dimension and _contains(query, _normalize(row.dimension))}
    segments = {
        (row.dimension, row.cells[0]) for row in rows
        if row.dimension and (not dimensions or row.dimension in dimensions)
        and _contains(query, _normalize(row.cells[0]))
    }
    if not segments:
        if dimensions:
            if re.search(r"所有|分段|各组|不同|按.+分组", query):
                return render_rows([row for row in rows if row.dimension in dimensions and row.cells[1] in metrics])
            return "当前会话的统计表里没有找到所问的分群。请核对分段名称，或按该维度查询各分段。"
        if not re.search(r"总体|全体|整体|总计", query):
            return None
        return render_rows([row for row in rows if row.dimension is None and row.cells[1] in metrics])

    if not dimensions and len({dimension for dimension, _ in segments}) > 1:
        labels = "、".join(f"「{dimension} / {segment}」" for dimension, segment in sorted(segments))
        return f"请确认要查的分群维度。当前统计表有 {labels}。"

    return render_rows([
        row for row in rows if (row.dimension, row.cells[0]) in segments and row.cells[1] in metrics
    ])


def render_rows(rows):
    if not rows:
        return "当前会话的统计表里没有找到所问的指标和分群组合。"
    lines = []
    for row in rows:
        segment, metric, a, b, delta, _, p_value, decision = row.cells
        scope = f"{row.dimension} / {segment}" if row.dimension else "总体"
        a = "数据不足（分母为 0）" if a == "0.0000% (0/0)" else a
        b = "数据不足（分母为 0）" if b == "0.0000% (0/0)" else b
        arms = f"{row.treatment} 组 {a}，{row.control} 组 {b}"
        if decision == "数据不足":
            lines.append(f"- **{scope}｜{metric}**　{arms}，数据不足。")
            continue
        label = "p < 0.000001" if p_value == "0.000000" else f"p = {p_value}"
        significance = "差异显著" if decision == "✅ 显著" else "差异不显著"
        lines.append(f"- **{scope}｜{metric}**　{arms}，差值（实验组减对照组）{delta.replace('pp', ' 个百分点')}，{label}，{significance}。")
    if any(row.small_count_adjusted for row in rows):
        lines.append("\n注：带 * 的计数沿用原统计报告的小样本处理，请核对原始样本。")
    return "\n".join(lines)


def insight_answer(rows, question_type, report):
    if not rows and question_type in {"audience_overall", "segmented_analysis"}:
        return "当前会话没有可读取的统计结果。请先完成一次实验分析。"
    if question_type == "audience_overall":
        setup = re.search(r"^\*\*分组设置\*\*[^\n]+", report, re.MULTILINE)
        if setup:
            business = re.search(
                r"^\*\*业务结论\*\*\s*(.+?)(?=\n\n(?:\*\*补充解读|> |#)|\Z)",
                report, re.MULTILINE | re.DOTALL,
            )
            if business:
                totals = render_rows([row for row in rows if row.dimension is None])
                return f"## 人群整体结论\n\n{setup[0]}\n\n{business[1].strip()}\n\n### 总体指标\n\n{totals}"
        return "## 人群整体结论\n\n" + render_rows([row for row in rows if row.dimension is None])
    if question_type == "segmented_analysis":
        by_dimension = defaultdict(list)
        for row in rows:
            if row.dimension:
                by_dimension[row.dimension].append(row)
        if not by_dimension:
            return "当前实验没有保存细分人群统计。"
        sections = ["## 细分人群结论",
                    "下列显著性对应各分段内部的 A/B 对比。判断哪些人群更受益需要组间效果差异检验。"]
        for dimension, dimension_rows in by_dimension.items():
            sections.append(f"### {dimension}\n\n{render_rows(dimension_rows)}")
        return "\n\n".join(sections)
    return None


def focus_rows(rows, question, *, include_risks=False, limit=10):
    query = _normalize(question)
    metrics = _mentioned_metrics(query, rows)
    dimensions = {row.dimension for row in rows if row.dimension and _contains(query, _normalize(row.dimension))}
    possible_segments = [
        row for row in rows if row.dimension and (not dimensions or row.dimension in dimensions)
        and (not metrics or row.cells[1] in metrics)
    ]
    named_segments = [
        row for row in possible_segments if (dimensions or len(_normalize(row.cells[0])) >= 2)
        and _contains(query, _normalize(row.cells[0]))
    ]
    related_segments = named_segments or (possible_segments if dimensions else [])
    totals = [row for row in rows if row.dimension is None]
    requested_totals = [row for row in totals if row.cells[1] in metrics]
    risk_rows = []
    if include_risks:
        risk_rows = [
            row for row in rows if row.dimension
            and (row.cells[-1] == "数据不足" or (row.cells[-1] == "✅ 显著" and row.cells[4].startswith("-")))
            and (not metrics or row.cells[1] in metrics)
        ]
    selected = dict.fromkeys([*related_segments[:6], *requested_totals, *totals, *risk_rows])
    return list(selected)[:limit]
