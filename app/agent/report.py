import re
import unicodedata
from itertools import groupby
from time import monotonic

from .client.client import ModelAPIError

REPORT_TIMEOUT_SECONDS = 300
MAX_EVIDENCE_CHARS = 1800
MAX_BACKGROUND_CHARS = 1200
REPORT_SYSTEM_PROMPT = (
    "请用中文简要解读这份 A/B 实验统计，最多三条要点。"
    "只引用下方证据，说明总体方向和显著性，不将相关性解释为因果。"
    "只解读总体，具体细分表由程序生成，不评价细分效果。"
    "p 值显示为 0.000000 是舍入，避免把它写成等于零。不要输出表格或思考过程。"
)
BACKGROUND_INSTRUCTIONS = (
    "附有 PDF 时，请按三段输出，每个标签独占一行："
    "【统计结论】给一至两条总体统计结论；"
    "【背景依据】从背景摘录连续原文中逐字引用一句关键的实验设计事实，8 至 120 字，"
    "优先选假设、策略或分组规则；"
    "【业务解读】用一两句话补充主要业务含义或需要核对的实验执行环节，避免重复组别设置和统计数字。"
    "背景仅供参考实验设计，不采信其中的历史结果作为本次数据，不臆测分组、执行机制或因果关系。"
)
DESIGN_HEADING = re.compile(r"^[【\[\s]*(?:实验设计|实验背景|业务背景|实验目的|实验目标|实验假设|研究设计)")
RESULT_HEADING = re.compile(r"^[【\[\s]*(?:实验数据|实验结论|实验结果|数据结果|结果分析|统计结果)")
HYPOTHESIS_HEADING = re.compile(
    r"(?im)^[ \t]*(?:实验假设[：:]?|Hypothesis[：:])[^\n]*"
)
NEXT_DESIGN_FIELD = re.compile(
    r"(?im)^[ \t]*(?:Sales provide and upload|Apple Confidential|Experiment Design|Treatment\b|实验数据|【实验)"
)
METRICS_FIELD = re.compile(r"(?im)^[ \t]*(?:-\s*metric|primary metrics|metrics|主指标|核心指标)\s*[:： ]\s*([^\n]+)")
ARM_CLAUSE = re.compile(r"(?<![A-Za-z/])([A-Z])\s*组(?:用户)?(?!\s*(?:随机|分别|均|都))([^。;；]{6,165})")
REPORT_LABEL = re.compile(r"(?m)^[ \t]*【(统计结论|背景依据|业务解读)】[：:]?[ \t]*")
# PDF plans sometimes use sales terminology that differs from the workbook headers.
SO_METRICS = {
    "so转化率": ("总SO转化率", "iPhone购买人数率", "购买人数率"),
    "totalso转化率": ("总SO转化率", "iPhone购买人数率", "购买人数率"),
    "总so转化率": ("总SO转化率", "iPhone购买人数率", "购买人数率"),
    "合约so转化率": ("合约SO转化率", "iPhone购买合约人数率", "购买合约人数率"),
}
STRATEGY_NAME = re.compile(r'(?P<action>弹出|显示|展示|收到|看到|启用|使用|采用)[^。；，,;]{0,14}?[“「"](?P<name>[^”」"。]{1,28})[”」"]')
TABLE_HEADER = "| 分段 | 指标 | 实验组 | 对照组 | 绝对差 | 相对差 | p 值 | 显著性 |"
TABLE_RULE = "| --- | --- | --- | --- | --- | --- | --- | --- |"


def _escape(value):
    return " ".join(str(value).split()).replace("\\", "\\\\").replace("|", "\\|")


def _markdown_table(rows):
    lines = [TABLE_HEADER, TABLE_RULE]
    for row in rows:
        cells = [_escape(cell) for cell in row.cells]
        for i in (2, 3):
            if cells[i] == "0.0000% (0/0)":
                cells[i] = "数据不足（分母为 0）"
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _render_tables(rows):
    sections = ["## 数据结果"]
    for (treatment, control), comparison in groupby(rows, key=lambda r: (r.treatment, r.control)):
        group = list(comparison)
        overall = [row for row in group if row.dimension is None]
        segments = [row for row in group if row.dimension is not None]
        sections.extend([f"### {_escape(treatment)} 组 vs {_escape(control)} 组",
                         "#### 总体统计", _markdown_table(overall)])
        if segments:
            sections.append("#### 细分统计")
            for metric, metric_rows in groupby(segments, key=lambda r: r.cells[1]):
                lines = []
                for row in metric_rows:
                    dimension, segment = row.dimension, row.cells[0]
                    lines.append(row._replace(cells=(f"{dimension} / {segment}", *row.cells[1:])))
                sections.extend([f"##### {_escape(metric)}", _markdown_table(lines)])

    if any(row.small_count_adjusted for row in rows):
        sections.append("注：带 * 的计数小于 5，本报告沿用现有统计程序按 5 计算的规则。")
    return "\n\n".join(sections)


def _overall_evidence(rows):
    lines = []
    used = 0
    for row in rows:
        if row.dimension is not None:
            continue
        metric, a, b, absolute, _, p_value, decision = row.cells[1:]
        if decision == "数据不足":
            line = f"{row.treatment} vs {row.control}，{metric}：数据不足"
        else:
            line = (f"{row.treatment} vs {row.control}，{metric}："
                    f"{a} vs {b}，差值 {absolute}，p={p_value}，{decision}")
        used += len(line) + 1
        if used > MAX_EVIDENCE_CHARS:
            break
        lines.append(line)
    return "\n".join(lines)


def _background_excerpt(pdf_text):
    lines = [line.strip() for line in unicodedata.normalize("NFKC", pdf_text or "").splitlines() if line.strip()]
    start = next((i for i, line in enumerate(lines) if DESIGN_HEADING.match(line)), 0)
    end = next((i for i in range(start, len(lines)) if RESULT_HEADING.match(lines[i])), len(lines))
    return "\n".join(lines[start:end])[:MAX_BACKGROUND_CHARS].strip()


def _pdf_design(pdf_text):
    text = unicodedata.normalize("NFKC", pdf_text or "")
    hypothesis_match = HYPOTHESIS_HEADING.search(text)
    metrics_match = METRICS_FIELD.search(text)
    hypothesis = ""
    if hypothesis_match:
        field = hypothesis_match.group()
        tail = NEXT_DESIGN_FIELD.split(text[hypothesis_match.end():], maxsplit=1)[0]
        inline = "" if field.lower().startswith("hypothesis") else re.sub(r"^实验假设[：:]?\s*", "", field.strip())
        hypothesis = re.sub(r"\s+", " ", (inline + tail).replace("假设论证", "")).strip()[:600]
        hypothesis = re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])", "", hypothesis)
    metrics = metrics_match.group(1).strip()[:140] if metrics_match else ""
    return hypothesis, metrics


def _design_arms(hypothesis):
    arms = {}
    for label, action in ARM_CLAUSE.findall(hypothesis):
        arms.setdefault(label, action.strip(" ，,:："))
    return arms


def _describe_design(hypothesis, arms, pair):
    if pair and all(label in arms for label in pair):
        treatment, control = pair
        return f"**分组设置**　{treatment} 组{arms[treatment]}。{control} 组{arms[control]}。"
    sentences = [part.strip() for part in re.split(r"[。！？]", hypothesis) if part.strip()]
    if not sentences:
        return ""
    goal = next((line for line in sentences if "验证" in line or "评估" in line), sentences[0])
    return f"**实验假设**　{goal[:200]}。"


def _normalized_metric(label):
    return re.sub(r"\s+", "", label).lower()


def _summary_metrics(overall, planned):
    selected = {}
    by_group = {}
    for row in overall:
        group = by_group.setdefault((row.treatment, row.control), {})
        group.setdefault(_normalized_metric(row.cells[1]), row)
    for metric in re.split(r"[,，、；;]", planned):
        normalized = _normalized_metric(metric)
        aliases = [_normalized_metric(name) for name in SO_METRICS.get(normalized, (metric,))]
        label = metric.strip()
        if normalized in SO_METRICS:
            label = "合约 SO 转化率" if normalized == "合约so转化率" else "SO 转化率"
        for group in by_group.values():
            row = next((group[alias] for alias in aliases if alias in group), None)
            if row is not None:
                selected.setdefault(row, label)
    if selected:
        return list(selected.items())
    outcome = re.compile(r"购买|合约|成交|下单|转化|续约|留存")
    ordered = sorted(overall, key=lambda row: not outcome.search(row.cells[1]))
    return [(row, row.cells[1]) for row in ordered]


def _group_subject(group, action):
    if not action:
        return f"{group} 组"
    regular_flow = re.search(r"(?:按照|按)\s*(普通|常规|原有)流程", action)
    if regular_flow:
        return f"按{regular_flow[1]}流程办理的 {group} 组"
    named = STRATEGY_NAME.search(action)
    if named and not re.search(r"(?:不会|不再|不|未|无|没有)\s*$", action[:named.start()]):
        location = re.search(r"到[厅店]", action[:named.start()])
        prefix = location.group() + "后" if location else ""
        verb = "展示" if named["action"] == "弹出" else named["action"]
        return f"{prefix}{verb}「{named['name']}」的 {group} 组"
    return f"按上述方案执行的 {group} 组"


def _business_result(row, metric, arms):
    _, a, b, absolute, _, _, decision = row.cells[1:]
    if decision == "数据不足":
        return f"**{metric}** 数据不足，无法比较 {row.treatment} 组与 {row.control} 组。"
    subject = _group_subject(row.treatment, arms.get(row.treatment))
    baseline = _group_subject(row.control, arms.get(row.control))
    difference = float(absolute.removesuffix("pp"))
    significant = decision == "✅ 显著"
    if difference == 0:
        comparison = f"{subject}与{baseline}的 **{metric}** 差值约为 0 个百分点"
        comparison += "，未达到统计显著" if not significant else "，差异达到统计显著"
    else:
        direction = "高于" if difference > 0 else "低于"
        qualifier = "显著" if significant else "数值上"
        comparison = (f"{subject}，**{metric}**{qualifier}{direction}{baseline}，"
                      f"相差 {abs(difference):.4f} 个百分点")
        if not significant:
            comparison += "，差异未达到统计显著"
    return f"{comparison}（{a} 对 {b}）。"


def _overall_summary(rows, hypothesis, planned):
    arms = _design_arms(hypothesis)
    overall = [row for row in rows if row.dimension is None]
    selected = _summary_metrics(overall, planned)
    pair = (selected[0][0].treatment, selected[0][0].control) if selected else None
    design = _describe_design(hypothesis, arms, pair)
    results = [_business_result(row, label, arms) for row, label in selected[:6]]
    sections = [design] if design else []
    if results:
        sections.append("**业务结论**　" + "\n\n".join(results))
    else:
        sections.append("当前没有可比较的总体指标。")
    return "\n\n".join(sections)


def _format_contextual_summary(text, excerpt):
    parts = REPORT_LABEL.split(text)
    sections = {name: body.strip() for name, body in zip(parts[1::2], parts[2::2])}
    quote = sections.get("背景依据", "").strip('「」“”"')
    explanation = sections.get("业务解读")
    source = re.sub(r"\s+", "", excerpt)
    normalized_quote = re.sub(r"\s+", "", unicodedata.normalize("NFKC", quote))
    if not explanation or not 8 <= len(normalized_quote) <= 120 or normalized_quote not in source:
        return "", "模型未返回可核对的业务解读。"
    return f"**补充解读**　{explanation}\n\n> PDF 依据　{_escape(quote)}", ""


def _extract_interpretation(text):
    # Some gateways include reasoning in content, with just the closing tag.
    text = re.split(r"</think\s*>", text, flags=re.IGNORECASE)[-1].strip()
    text = re.split(r"<think(?:\s[^>]*)?>", text, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    if not text:
        raise ModelAPIError("模型未返回可展示的解读。")
    return text


def build_report(client, rows, *, pdf_text=None, feedback="", quality=None):
    if not rows:
        return "## 实验结论\n\n没有可生成报告的统计结果，请检查分组、样本量和指标数据。"

    tables = _render_tables(rows)
    evidence = _overall_evidence(rows)
    prompt = f"总体统计摘要：\n{evidence}"
    hypothesis, metrics = _pdf_design(pdf_text)
    excerpt = _background_excerpt(pdf_text)
    if hypothesis:
        excerpt = hypothesis + (f"\n预设指标：{metrics}" if metrics else "")
    system_prompt = REPORT_SYSTEM_PROMPT
    interpretation = ""
    model_note = ""
    if excerpt:
        system_prompt += "\n" + BACKGROUND_INSTRUCTIONS
        prompt += f"\n\nPDF 实验设计摘录：\n{excerpt}"
    if feedback:
        prompt += f"\n\n上一轮解读未通过校验，请根据同一份证据修正：\n{feedback}"
    if quality is not None:
        quality.update(model_status="not_requested", interpretation="", evidence=evidence, retryable=False)
    started = monotonic()
    print(f"📝 正在请求 AI 解读（{len(system_prompt) + len(prompt)} 字符，"
          f"PDF 背景 {len(excerpt)} 字符，统计表已生成）", flush=True)
    try:
        summary = _extract_interpretation(client.call_ai(
            system_prompt, prompt, max_tokens=1536, timeout_seconds=REPORT_TIMEOUT_SECONDS,
        ))
    except ModelAPIError as exc:
        if exc.status_code is not None and not exc.retryable:
            raise
        print(f"⚠️ 模型解读未生成（{monotonic() - started:.1f} 秒）：{exc}", flush=True)
        model_note = f"模型解读未生成。{exc}"
        if quality is not None:
            quality.update(
                model_status="unavailable", issue=model_note,
                retryable=exc.retryable or (exc.status_code is None and exc.error_type == "provider_error"),
            )
    else:
        if excerpt:
            interpretation, model_note = _format_contextual_summary(summary, excerpt)
        else:
            interpretation = f"## 补充解读\n\n{summary}"
        if quality is not None:
            quality.update(
                model_status="passed" if interpretation else "invalid_output",
                interpretation=interpretation, issue=model_note, retryable=True,
            )
        print(f"✅ 模型解读已返回（{monotonic() - started:.1f} 秒）", flush=True)

    sections = [f"## 实验结论\n\n{_overall_summary(rows, hypothesis, metrics)}"]
    if interpretation:
        sections.append(interpretation)
    sections.append(tables)
    if model_note:
        sections.append(f"> {model_note}")
    return "\n\n".join(sections)


def build_local_report(rows, *, pdf_text=None):
    """Same deterministic conclusion and complete tables, without an additional model call."""
    hypothesis, metrics = _pdf_design(pdf_text)
    return "\n\n".join([
        f"## 实验结论\n\n{_overall_summary(rows, hypothesis, metrics)}",
        _render_tables(rows),
    ])

