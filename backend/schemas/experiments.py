from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..services.experiment_variables import ExperimentVariable


class ExperimentPlan(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=120)
    idea: str = Field(min_length=1, max_length=600)
    variable: ExperimentVariable
    control_group: Literal["A", "B"] = "B"
    a_level: str = Field(min_length=1, max_length=250)
    b_level: str = Field(min_length=1, max_length=250)
    fixed_value: str = Field(min_length=1, max_length=250)
    primary_metric: str = Field(min_length=1, max_length=120)
    denominator: str = Field(default="随机分配用户数", min_length=1, max_length=100)
    population: str = Field(default="", max_length=160)
    window_days: int = Field(ge=1, le=365)


class PlanConfirmation(ExperimentPlan):
    source_session_id: str | None = Field(default=None, max_length=64)
    parent_plan_id: str | None = Field(default=None, max_length=64)
    request_id: str | None = Field(default=None, max_length=64)
    idea_review_id: str | None = Field(default=None, max_length=64)


class DraftRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    source_session_id: str | None = Field(default=None, max_length=64)
    idea: str = Field(default="", max_length=600)
    variable: ExperimentVariable = "优惠"
    control_group: Literal["A", "B"] = "B"
    current_plan: ExperimentPlan | None = None
    use_model: bool = False
    idea_review_id: str | None = Field(default=None, max_length=64)


class IdeaReviewRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    idea_id: str | None = Field(default=None, max_length=64)
    idea: str = Field(default="", max_length=600)
    message: str = Field(default="", max_length=900)
    data: str = Field(default="", max_length=2200)
    source_session_id: str | None = Field(default=None, max_length=64)
    use_model: bool = False


class IdeaDataRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=45)
    definition: str = Field(min_length=1, max_length=180)


class IdeaAssessment(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    hypothesis: str = Field(min_length=1, max_length=220)
    risks: list[str] = Field(min_length=1, max_length=4)
    next_step: str = Field(min_length=1, max_length=180)
    basis_ids: list[str] = Field(max_length=4)
    data_requests: list[IdeaDataRequest] = Field(min_length=1, max_length=4)
