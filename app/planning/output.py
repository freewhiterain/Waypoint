"""One publication boundary for operator edits, city legs and generated drafts."""

from app.schemas.planning import TravelPlanDraft
from app.services.trip_quality import review_plan
from app.services.trip_window import respect_trip_window


def finalize_plan(draft: TravelPlanDraft) -> TravelPlanDraft:
    itinerary = respect_trip_window(draft.requirement, draft.itinerary)
    if itinerary is not draft.itinerary:
        draft = draft.model_copy(update={"itinerary": itinerary})
    # Provider notices are historical evidence. Review notes are recalculated
    # from this version so an edit can resolve a previous warning.
    return draft.model_copy(update={"review_notes": review_plan(draft)})
