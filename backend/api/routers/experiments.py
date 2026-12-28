from typing import Annotated

from fastapi import APIRouter, Depends, Request

from ...schemas.experiments import DraftRequest, IdeaReviewRequest, PlanConfirmation
from ...services.experiment_service import ExperimentService

router = APIRouter(tags=["experiment-workbench"])


def get_workbench(request: Request) -> ExperimentService:
    return request.app.state.experiment_service


Workbench = Annotated[ExperimentService, Depends(get_workbench)]


@router.get("/experiment-plans")
def list_plans(service: Workbench):
    return {"plans": service.store.list()}


@router.post("/experiment-plans/draft")
def draft(request: DraftRequest, service: Workbench):
    return service.draft(request)


@router.post("/experiment-plans", status_code=201)
def confirm(request: PlanConfirmation, service: Workbench):
    return service.confirm(request)


@router.get("/chat/sessions/{session_id}/baselines")
def baselines(session_id: str, service: Workbench):
    return service.baselines(session_id)


@router.get("/experiment-ideas")
def list_ideas(service: Workbench):
    return {"ideas": service.store.list_ideas()}


@router.get("/experiment-ideas/{idea_id}")
def idea_discussion(idea_id: str, service: Workbench):
    return service.ideas.discussion(idea_id)


@router.post("/experiment-ideas/reviews", status_code=201)
def review_idea(request: IdeaReviewRequest, service: Workbench):
    return service.ideas.review(request)
