"""Resolve structured, user-confirmed preferences without caching across trips."""

from typing import Any

from pydantic import TypeAdapter, ValidationError

from app.memory.service import PreferenceRepository
from app.planning.state import city_key
from app.schemas.planning import TravelRequirement

LIST_PREFERENCE_KEYS = (
    "styles",
    "food_preferences",
    "accommodation_preferences",
    "transport_preferences",
    "special_needs",
)
SCALAR_PREFERENCE_KEYS = ("origin", "budget")
_FIELDS = {
    key: TypeAdapter(TravelRequirement.model_fields[key].rebuild_annotation())
    for key in (*LIST_PREFERENCE_KEYS, *SCALAR_PREFERENCE_KEYS)
}


def _valid(key: str, value: Any) -> Any:
    if key not in _FIELDS or value is None:
        return None
    try:
        value = _FIELDS[key].validate_python(value, strict=True)
    except ValidationError:
        return None
    if key in LIST_PREFERENCE_KEYS:
        return list(dict.fromkeys(s.strip() for s in value if s.strip())) or None
    if key == "origin":
        return value.strip() or None
    return value


async def resolve_preference_defaults(
    user_id: str, repository: PreferenceRepository
) -> dict[str, Any]:
    """Read fresh state. Expired or cleared decisions must never revive older values."""
    newest = {}
    for item in await repository.list(user_id):
        if item.user_id != user_id or item.key not in _FIELDS:
            continue
        prior = newest.get(item.key)
        if prior is None or item.updated_at >= prior.updated_at:
            newest[item.key] = item
    return {k: v for k, item in newest.items() if (v := _valid(k, item.value)) is not None}


def apply_preference_defaults(
    requirement: TravelRequirement,
    defaults: dict[str, Any],
) -> TravelRequirement:
    """Trip choices override profile defaults. A saved origin cannot equal the destination."""
    updates = {}
    for key in _FIELDS:
        if getattr(requirement, key):
            continue
        value = _valid(key, defaults.get(key))
        if value is None or (
            key == "origin" and city_key(value) == city_key(requirement.destination)
        ):
            continue
        updates[key] = value
    if not updates:
        return requirement
    return TravelRequirement.model_validate({**requirement.model_dump(), **updates})
