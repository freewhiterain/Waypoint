"""User-editable travel facts shared by chat, saved slots and planning requests."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

LocalTime = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
Adults = Annotated[int, Field(ge=1, le=30)]
Children = Annotated[int, Field(ge=0, le=20)]
Budget = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Style = Literal["特种兵", "标准", "慢游", "吃货", "亲子", "银发"]


class TripWindow(BaseModel):
    arrival_time: LocalTime | None = None
    departure_time: LocalTime | None = None

    def check_window(self, days: int) -> None:
        if days != 1 or not (self.arrival_time and self.departure_time):
            return
        if self.arrival_time >= self.departure_time:
            raise ValueError("当天往返时，离开时间必须晚于抵达时间。")


class TripDetails(TripWindow):
    """An absent input inherits. A cleared time or budget explicitly removes it."""

    model_config = ConfigDict(extra="forbid", strict=True)
    adults: Adults | None = None
    children: Children | None = None
    budget: Budget | None = None
    style: Style | None = None
    use_preferences: bool = True

    @model_validator(mode="after")
    def check_edits(self) -> Self:
        if "style" in self.model_fields_set and self.style is None:
            raise ValueError("请选择有效的出行风格。")
        if any(
            getattr(self, key) is None for key in self.model_fields_set & {"adults", "children"}
        ):
            raise ValueError("请填写有效的同行人数。")
        return self

    @model_serializer(mode="wrap")
    def changed_values(self, handler):
        return {k: v for k, v in handler(self).items() if k in self.model_fields_set}
