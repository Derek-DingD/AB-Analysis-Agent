import re

from .experiment_variables import VARIABLE_LABELS, VARIABLE_NAMES, draft_levels, explicit_variables

FIXED_VARIABLE = {"触达方式": "优惠", "优惠": "触达方式"}
OTHER_VARIABLE_TERMS = {
    "触达方式": re.compile(r"优惠|折扣|补贴|代金券|优惠券|返现|减免|立减"),
    "优惠": re.compile(r"短信|外呼|电话|微信|弹窗|弹屏|渠道|触达方式"),
}
REQUESTED_VARIABLE = re.compile(r"(?:只(?:能)?|仅)(?:改(?:变|动)?|调整|测试)\s*(触达方式|优惠)|固定\s*(触达方式|优惠)")
DESIGN_REQUIRED_FIELDS = ("variable", "a_level", "b_level", "primary_metric")


def requested_variable(question):
    choices = explicit_variables(question)
    for match in REQUESTED_VARIABLE.finditer(question):
        choices.add(match[1] or FIXED_VARIABLE[match[2]])
    return choices.pop() if len(choices) == 1 else None


def validate_design(data, preferred=None):
    if not data:
        return None, "未找到有效 JSON 对象"
    missing = [key for key in DESIGN_REQUIRED_FIELDS if not isinstance(data.get(key), str) or not data[key].strip()]
    if missing:
        return None, "缺少字段 " + "、".join(missing)

    variable = VARIABLE_NAMES.get(data["variable"].strip())
    if not variable:
        return None, f"variable 只能是{VARIABLE_LABELS}"
    if preferred and variable != preferred:
        return None, f"本题要求只调整{preferred}"

    a_level, b_level = data["a_level"].strip(), data["b_level"].strip()
    if a_level == b_level:
        return None, "A、B 两组该变量的取值相同"
    if variable in OTHER_VARIABLE_TERMS and OTHER_VARIABLE_TERMS[variable].search(f"{a_level} {b_level}"):
        return None, f"A、B 取值混入了{FIXED_VARIABLE[variable]}，组别字段只填写所选变量的取值"

    fields = (*DESIGN_REQUIRED_FIELDS, "hypothesis", "guardrail", "sample_size_inputs")
    result = {key: data[key].strip() for key in fields if isinstance(data.get(key), str) and data[key].strip()}
    result["variable"] = variable
    return result, None


def render_design(design, *, draft=False):
    variable = design["variable"]
    title = "下一轮 A/B 实验草案" if draft else "下一轮 A/B 实验方案"
    parts = [f"## {title}", ""]
    if design.get("hypothesis"):
        parts.append(f"- **待验证的假设**　{design['hypothesis']}")
    controls = design.get("controls") or f"两组{FIXED_VARIABLE.get(variable, '其他实验条件')}保持一致，按同一规则随机分组，使用相同的观测窗。"
    parts.extend([
        f"- **唯一调整的变量**　{variable}",
        f"- **A 组 · 实验组**　{design['a_level']}",
        f"- **B 组 · 对照组**　{design['b_level']}",
        f"- **控制条件**　{controls}",
        f"- **主指标**　{design['primary_metric']}",
    ])
    if design.get("guardrail"):
        parts.append(f"- **护栏指标**　{design['guardrail']}")
    parts.append(
        f"- **实验前确认**　{design.get('sample_size_inputs') or '确认观测窗、基线转化率和最小可检测效果，再估算每组样本量。'}"
    )
    return "\n".join(parts)


def design_draft(question, report, rows):
    variable = requested_variable(question) or "优惠"
    group_setup = re.search(r"^\*\*分组设置\*\*[^\n]+", report, re.MULTILINE)
    recommendation = bool(group_setup and "智慧推荐" in group_setup[0])

    metrics = {re.sub(r"\s+", "", row.cells[1]).lower(): row.cells[1] for row in rows if row.dimension is None}
    if re.search(r"合约\s*SO|合约.*(?:作为|为|当|做)主指标|主指标.{0,6}合约", question, re.IGNORECASE) and (
        contract := metrics.get("iphone购买合约人数率")
    ):
        primary = f"{contract}，即观察窗内购买 iPhone 合约的用户数 ÷ 该组随机分配用户数。"
    elif metrics.get("iphone购买人数率") or metrics.get("总so转化率"):
        metric = metrics.get("iphone购买人数率") or metrics["总so转化率"]
        primary = f"{metric}，即观察窗内完成购买的用户数 ÷ 该组随机分配用户数。"
    else:
        primary = "目标转化率，即观察窗内达到实验目标的用户数 ÷ 该组随机分配用户数。投放前确认具体转化事件。"

    design = {
        "variable": variable,
        "primary_metric": primary,
        "sample_size_inputs": "确认观察窗、基线转化率和希望检测的最小提升，再估算每组样本量。",
    }
    if variable == "优惠":
        common_touch = "两组均在到厅后按同一流程展示「智慧推荐」" if recommendation else "两组采用相同的触达方式和执行流程"
        design.update(
            hypothesis="同样触达下，增加固定金额优惠能否带来增量购买。",
            a_level="沿用同一基准规则，只额外提供一档固定金额的购机优惠。",
            b_level="沿用基准优惠规则。",
            controls=f"{common_touch}，随机分组并采用相同的观察窗。",
            guardrail="每新增一单的补贴成本、投诉率。",
        )
        design["sample_size_inputs"] = "先确认优惠金额和使用条件。" + design["sample_size_inputs"]
    elif variable == "触达方式":
        reminder = "同一条「智慧推荐」提示" if recommendation else "同一条推荐提示"
        design.update(
            hypothesis="相同优惠下，多一次同内容提示能否带来增量购买。",
            a_level=f"保留同一时点的首次展示，并在办理确认前额外展示一次{reminder}。",
            b_level=f"在现行时点展示一次{reminder}。",
            controls="两组优惠、推荐内容、首次展示时点和观察窗一致，随机分组。",
            guardrail="投诉率、办理耗时。",
        )
    else:
        control, treatment = draft_levels(variable, question)
        design.update(
            hypothesis=f"仅调整{variable}中的一个具体动作，能否带来增量购买。",
            a_level=treatment,
            b_level=control,
            controls="除指定动作外，其余条件保持一致，随机分组并采用相同观察窗。",
            guardrail="执行成本、投诉率。",
        )
    return render_design(design, draft=True)
