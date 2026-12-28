"""中文实验变量词表；Add New 是图表占位符，不作为识别词。"""
import re
from typing import Literal

ExperimentVariable = Literal["优惠", "触达方式", "界面与体验", "库存", "活动方案", "销售培训", "销售激励"]
VARIABLES = ("优惠", "触达方式", "界面与体验", "库存", "活动方案", "销售培训", "销售激励")
VARIABLE_LABELS = "、".join(VARIABLES)
VARIABLE_TAGS = dict(zip(VARIABLES, ("offer", "channel", "experience", "inventory", "program", "training", "incentive")))

VIRTUAL_GIFT = r"虚拟(?:赠礼|赠品|礼品|权益)|自有权益|第三方权益|增值服务|课程|话费"
PHYSICAL_GIFT = (
    r"实物(?:赠礼|赠品|礼品|权益)|充电头|充电器|手表礼盒|手表表带|手表表针|手表配件|"
    r"(?:苹果手表|Watch)\s*(?:礼盒|表带|配件|pin)|"
    r"(?:(?:苹果手机|苹果平板|iPhone|iPad|手机|平板)\s*)?(?:壳膜|保护壳|保护膜)|"
    r"鼠标|购物袋|电影票|泡泡玛特(?:玩具)?|PopMart(?:玩具)?|AirPods|赠品|礼品|实物权益"
)
# 具体子项优先，便于草案带出用户提到的调整对象。
VARIABLE_PATTERNS = {
    "优惠": re.compile(
        r"优惠|折扣|打折|券|以旧换新|换新补贴|旧机补贴|分期|融资|权益|补贴|服务|会员|"
        r"赠送|附赠|加送|赠礼|送礼|" + VIRTUAL_GIFT + "|" + PHYSICAL_GIFT, re.IGNORECASE,
    ),
    "触达方式": re.compile(
        r"线上付费投放|线上付费流量|付费投流|付费广告|私域流量|私域运营|私域|自有媒体|社交媒体|"
        r"企业微信|微信|自有应用|自有APP|小红书|短信|电话|外呼|主动触达|触达|推送|弹窗|弹屏|智慧推荐|"
        r"到厅展示|线下引流|户外广告|线下公域投放|门店活动|店内活动|门店内赠礼|台卡|海报|"
        r"APP\s*Push|WeChat|WeCom|Red\s*Note|SMS", re.IGNORECASE,
    ),
    "界面与体验": re.compile(
        r"门店布局|店铺布局|陈列布局|陈列设施|展示设施|展架|货架|线下展示|线下陈列|"
        r"曝光机会|展示内容|产品演示|现场演示|演示|讲解|界面布局|页面布局|界面内容|页面内容|"
        r"优惠信息|功能信息|颜色|字体|图片|价格展示|价格显示|关键词|用户旅程|用户路径|操作流程|"
        r"新增功能|新功能|页面|按钮|横幅|横幅广告|界面与体验|界面体验|用户体验|线上设计|UI/UX|UI|UX|Banner|Demo", re.IGNORECASE,
    ),
    "库存": re.compile(r"库存数量|库存量|库存|备货数量|备货量|备货|现货数量|供货数量", re.IGNORECASE),
    # Program 没有具体子项，使用明确类别词，避免把任意“方案”都判成活动方案。
    "活动方案": re.compile(r"活动方案|项目方案|项目机制|活动机制|专项计划|Program", re.IGNORECASE),
    "销售培训": re.compile(
        r"销售培训|培训内容|技能培训|知识培训|培训课程|培训话术|销售话术|话术培训|话术|"
        r"AI\s*教练|智能教练|产品知识|产品卡片|产品卡|培训知识|AI\s*Coach|Seed", re.IGNORECASE,
    ),
    "销售激励": re.compile(r"销售激励|店员奖励|销售员奖励|销售人员奖励|销售奖励|店员技能竞赛|销售技能竞赛|技能竞赛|技能比赛", re.IGNORECASE),
}

VARIABLE_NAMES = {value: value for value in VARIABLES}
VARIABLE_NAMES.update({
    "优惠 / 服务权益": "优惠", "服务权益": "优惠", "权益": "优惠", "服务": "优惠",
    "优惠力度": "优惠", "优惠金额": "优惠", "优惠方案": "优惠", "折扣": "优惠", "折扣力度": "优惠",
    "触达": "触达方式", "渠道": "触达方式", "触达渠道": "触达方式", "触达频次": "触达方式",
    "营销": "触达方式", "营销触达": "触达方式", "外呼": "触达方式", "短信": "触达方式",
    "界面体验": "界面与体验", "用户体验": "界面与体验", "UI/UX": "界面与体验",
    "库存数量": "库存", "项目方案": "活动方案", "Program": "活动方案",
    "培训": "销售培训", "激励": "销售激励",
})
_names = "|".join(re.escape(name) for name in sorted(VARIABLE_NAMES, key=len, reverse=True))
EXPLICIT_VARIABLE = re.compile(r"(?:只(?:能)?|仅)\s*(?:改变|改动|调整|测试|变更|改)\s*(" + _names + ")", re.IGNORECASE)


def explicit_variables(text):
    return {VARIABLE_NAMES[match[1]] for match in EXPLICIT_VARIABLE.finditer(text)}


def variable_tags(text):
    # 先排除“优惠信息展示”“培训课程”“门店内赠礼”等完整子项中的跨类别关键词。
    remaining = re.sub(r"优惠信息|功能信息|价格展示|价格显示", "", text)
    remaining = re.sub(r"培训课程|门店内赠礼", "", remaining)
    tags = set()
    for variable, pattern in VARIABLE_PATTERNS.items():
        candidate = text if variable in {"界面与体验", "销售培训", "触达方式"} else remaining
        if not pattern.search(candidate):
            continue
        aliases = [name for name, canonical in VARIABLE_NAMES.items() if canonical == variable]
        fixed_names = "|".join(re.escape(name) for name in sorted(aliases, key=len, reverse=True))
        fixed = re.compile(
            rf"(?:保持|固定|相同|同样)(?:的|原有|原)?(?:{fixed_names})|"
            rf"(?:{fixed_names})(?:保持)?(?:相同|一致|不变|现状)"
        )
        if not fixed.search(text):
            tags.add(VARIABLE_TAGS[variable])
    return tags


def fixed_label(variable):
    return {"优惠": "触达方式", "触达方式": "优惠 / 服务权益"}.get(variable, "其他实验条件")


def draft_levels(variable, idea=""):
    match = VARIABLE_PATTERNS[variable].search(idea)
    subject = match[0] if match else variable
    return f"沿用现行{variable}设置（具体取值待确认）", f"调整{subject}（具体动作和取值待确认）"
