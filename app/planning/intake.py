"""Merge user-approved memory, the active trip, and explicit edits in that order."""

import asyncio
import logging
from collections.abc import Mapping

from pydantic import TypeAdapter, ValidationError

from app.memory.defaults import apply_preference_defaults, resolve_preference_defaults
from app.memory.service import PreferenceRepository
from app.planning.contract import TripDetails
from app.planning.state import CORE, apply_edits, bound_to_trip
from app.schemas.planning import TravelRequirement
from app.services.trip_times import extract_trip_times

log = logging.getLogger(__name__)
# A stale optional field in old conversation JSON must not discard its siblings.
_CONTEXT_FIELDS = {
    key: TypeAdapter(field.rebuild_annotation())
    for key, field in TravelRequirement.model_fields.items()
    if key not in CORE
}


def context_fields(args: dict | None, form: dict) -> dict:
    args = args if isinstance(args, Mapping) else {}
    context = args.get("requirement_context")
    if not isinstance(context, Mapping):
        return {}
    initial = args.get("initial_values")
    original = initial.get("destination") if isinstance(initial, Mapping) else None
    clean = {}
    for key, value in context.items():
        if key not in _CONTEXT_FIELDS or value is None:
            continue
        try:
            clean[key] = _CONTEXT_FIELDS[key].validate_python(value)
        except ValidationError:
            log.info("Ignored invalid trip field %s", key)
    return bound_to_trip(clean, original, form.get("destination"), form.get("days"))


def resolve_trip(
    form: dict, arguments: dict | None, defaults: dict | None = None
) -> TravelRequirement:
    values = context_fields(arguments, form)
    values.update(extract_trip_times(form.get("notes") or ""))
    values.update({k: v for k, v in form.items() if k in TravelRequirement.model_fields})
    details = TripDetails.model_validate(form.get("details") or {})
    edits = details.model_dump()
    values = apply_edits(values, edits)
    requirement = TravelRequirement.model_validate(values)
    requirement.check_window(requirement.days)
    if not details.use_preferences or not defaults:
        return requirement
    # A deliberate clear wins over a stored default, even when its value is null.
    inherited = {k: v for k, v in defaults.items() if k not in edits and k not in form}
    return apply_preference_defaults(requirement, inherited)


async def resolve_for_user(
    form: dict,
    arguments: dict | None,
    *,
    user_id: str,
    repository: PreferenceRepository | None = None,
) -> TravelRequirement:
    defaults = {}
    if user_id and (form.get("details") or {}).get("use_preferences", True):
        try:
            if repository is None:
                from app.governance.postgres import PostgresPreferenceRepository

                repository = PostgresPreferenceRepository()
            async with asyncio.timeout(1.5):
                defaults = await resolve_preference_defaults(user_id, repository)
        except Exception as exc:
            # The profile is optional. Never log identifiers, dialogue, or preference values.
            log.warning("Profile unavailable (%s), using current trip only", type(exc).__name__)
    return resolve_trip(form, arguments, defaults)
