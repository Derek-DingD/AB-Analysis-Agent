import json
import logging
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

LOGGER = logging.getLogger(__name__)


class LocalCaseResult(BaseModel):
    name: str
    treatment: Literal["A", "B"]
    control: Literal["A", "B"]
    treatment_rate: str
    control_rate: str
    difference: str
    significance: str
    p_value: str
    scope: str
    source: str


def load_local_case_result(directory: Path, case_id: str) -> dict | None:
    path = directory / f"experiment_case_{case_id}.json"
    try:
        return LocalCaseResult.model_validate(json.loads(path.read_text(encoding="utf-8"))).model_dump()
    except FileNotFoundError:
        return None
    except (OSError, ValidationError, ValueError):
        LOGGER.warning("Could not load local experiment case %s", case_id)
        return None


REFERENCE_CASES = (
    {
        "id": "3192", "title": "3192 · 企业微信 vs APP Push", "variable": "触达方式",
        "reason": "可参考不同触达方式的实验分组和转化链路。与到厅展示的渠道、受众及指标口径须分别核对。",
        "materials": "历史设计稿、转化链路分析表、分析 Notebook",
        "tags": ("channel",),
    },
    {
        "id": "3037", "title": "3037 · 千人千面 Offer", "variable": "优惠",
        "reason": "可参考优惠的对照条件和方案记录。分母、观测窗和受众尚未核对。",
        "materials": "历史设计稿、成交汇总表、分析代码",
        "tags": ("offer",),
    },
    {
        "id": "3347", "title": "3347 · 上海联通视频权益 vs 定向流量权益", "variable": "优惠",
        "reason": "可参考视频类权益的比较。原对照是另一种权益，新提案应验证购机赠会员相对现行流程的增量。",
        "materials": "历史设计稿、分人群 SO 转化率报表和分析 Notebook",
        "tags": ("offer", "non_cash", "membership"),
        "relevance": "权益设计参考",
    },
    {
        "id": "3349", "title": "3349 · 多样化外呼效果测试", "variable": "触达方式",
        "reason": "可参考外呼执行与接通至购买的转化漏斗。当前未收录赠送会员的对比结果。",
        "materials": "历史设计材料、转化漏斗报表、分组转化率报表",
        "tags": ("channel", "phone"),
        "relevance": "电话触达参考",
    },
    {
        "id": "3195", "title": "3195 · 天津联通 AirPods 定制权益", "variable": "优惠",
        "reason": "可参考非现金权益的分组与发放流程。实物权益与内容会员的使用场景、成本和吸引力有差异。",
        "materials": "历史方案材料、实验数据表",
        "tags": ("offer", "non_cash"),
    },
)
