import re
import unicodedata
from dataclasses import dataclass

SERVICE_OFFER = re.compile(
    r"(?<![不未])(?P<free>免费\s*)?(?:提供|推出|引入|新增|赠送|安排|试点)\s*"
    r"(?P<service>[^，。！？；,.!?;]{1,30}?服务)"
    r"(?=\s*(?:$|[，。！？；,.!?;]|是否|能否|能不能|会不会|能不能够|并|能提升|能够|对))"
)
MEMBERSHIP_OFFER = re.compile(
    r"(?<![不未])(?P<action>提供|赠送|附赠|加送|(?<!赠)送|增加|新增)\s*(?:一份|一个|一下)?\s*"
    r"(?P<benefit>(?:(?!赠送|附赠|加送|同时)[^，。！？；,.!?;、]){0,22}?会员(?:权益)?)"
    r"[」”\"]?"
    r"(?=\s*(?:$|[，。！？；,.!?;]|是否|能否|能不能|会不会|能提升|能够|来|以|对))"
)
SAME_TOUCH = re.compile(r"(?:相同|同样)(?:的)?触达|同一触达|触达(?:方式)?(?:一致|相同|不变)|固定触达")
SERVICE_CONTROL = re.compile(r"不(?:主动)?(?:提供|安排|赠送|附加|享受|增加|包含)|未(?:提供|安排)|无(?:新增|附加|额外)?")
SERVICE_TREATMENT = re.compile(r"提供|安排|赠送|附加|享受|增加|包含|获得")
PHONE_CHANNEL = re.compile(r"电话(?:外呼|触达|联系|营销|沟通|通知)?|外呼")
PHONE_CONTEXT = re.compile(
    rf"(?:(?:{PHONE_CHANNEL.pattern})(?:的)?(?:时候|时|期间|过程中|里|中)|"
    rf"(?:在|通过|用)(?:{PHONE_CHANNEL.pattern})(?:内|告知|提及|介绍|时|中))"
)
PHONE_CHANGE = re.compile(
    r"(?:改用|改为|改成|改打|换成|新增|改走|加打|多打|增加|提高|减少)[^，。！？；,.!?;]{0,6}(?:电话|外呼)"
    r"|(?:电话|外呼)(?:频率|频次|渠道|时点|次数|方式)(?:改变|改为|提高|减少|增加)"
)
FREE_SERVICE = re.compile(r"免费|赠送|不收费|免收费|无需付费|免收费用|零元|0\s*元")
MONETARY_AMOUNT = re.compile(r"(?:(?:[¥￥]([0-9]+(?:\.[0-9]+)?))|([0-9]+(?:\.[0-9]+)?)(?:元|块))")
UNSPECIFIED_SERVICE = {"服务", "一项服务", "这项服务", "额外服务", "一项额外服务", "增值服务", "相关服务", "某项服务", "该服务"}


def _prices(text):
    return {left or right for left, right in MONETARY_AMOUNT.findall(text)}


def _normalize(text):
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\s+|[「」“”]", "", text)
    return text.replace("手机清洗", "清洗手机")


@dataclass(frozen=True)
class ServiceOffer:
    name: str
    requires_free: bool
    is_membership: bool = False

    def proposed_levels(self, control_group):
        service = f"「{self.name}」"
        action = "免费提供" if self.requires_free else "提供"
        control = f"按现行流程办理，不额外提供{service}。"
        treatment = f"按同一流程办理，额外{action}{service}，统一服务流程并记录用户是否接受。"
        if self.is_membership:
            treatment = (
                f"按同一流程办理，购机前告知用户购机后可{'免费' if self.requires_free else ''}获得{service}，"
                "按同一规则发放并记录领取与激活。会员期限和领取规则按提案确认。"
            )
        return {
            "a_level": control if control_group == "A" else treatment,
            "b_level": control if control_group == "B" else treatment,
        }

    def matches_levels(self, control_level, treatment_level):
        keyword = _normalize(self.name).removesuffix("服务")
        control, treatment = _normalize(control_level), _normalize(treatment_level)
        if keyword not in control or keyword not in treatment:
            return False
        if not SERVICE_CONTROL.search(control) or SERVICE_CONTROL.search(treatment) or not SERVICE_TREATMENT.search(treatment):
            return False
        return (
            self.requires_free == bool(FREE_SERVICE.search(treatment))
            and _prices(treatment) <= _prices(keyword)
        )


def extract_service_offer(idea):
    """Only create a local offer when the Idea names a concrete service."""
    offers = set()
    for match in SERVICE_OFFER.finditer(idea):
        includes_free = bool(match["free"] or re.search(r"免费", match["service"]))
        name = re.sub(r"^(?:一项|一次|一份|额外|免费|的)+", "", match["service"].strip("「」“” \t"))
        if name in UNSPECIFIED_SERVICE or re.search(r"[与或和]|以及|同时", name):
            continue
        if len(name.removesuffix("服务")) >= 2:
            offers.add(ServiceOffer(name, includes_free))
    for match in MEMBERSHIP_OFFER.finditer(idea):
        name = match["benefit"].strip("「」“” \t")
        if name:
            free = "送" in match["action"] or bool(FREE_SERVICE.search(name))
            offers.add(ServiceOffer(name.removeprefix("免费"), free, is_membership=True))
    return next(iter(offers)) if len(offers) == 1 else None


PROPOSED_CHANNEL = re.compile(
    r"(?:改用|改为|增加|新增|使用|换成|采用|加发|发送)\s*"
    r"(?P<channel>企业微信|短信|APP\s*Push|APP\s*推送|电话外呼|电话|外呼|智慧推荐|弹窗|到厅展示)",
    re.IGNORECASE,
)


def named_touch_channels(text):
    return list(dict.fromkeys(match["channel"] for match in PROPOSED_CHANNEL.finditer(text)))


def fixed_phone_touch(idea):
    return (
        bool(PHONE_CONTEXT.search(idea))
        and not PHONE_CHANGE.search(idea)
        and all(PHONE_CHANNEL.fullmatch(channel) for channel in named_touch_channels(idea))
    )
