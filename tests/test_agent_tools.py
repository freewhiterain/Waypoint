from app.agents.agent_tools import _render_response
from app.schemas.planning import Evidence
from app.schemas.research import Claim, SubagentResponse


def test_weather_rendering_keeps_all_sixteen_forecast_days():
    response = SubagentResponse(
        task_id="weather-task",
        worker="weather",
        status="completed",
        claims=[Claim(text=f"Day {day}: forecast", evidence_ids=[f"ev-{day}"]) for day in range(1, 17)],
        evidence=[Evidence(id=f"ev-{day}", content=f"Day {day}: forecast", source="Open-Meteo") for day in range(1, 17)],
    )

    rendered = _render_response(response)

    assert all(f"Day {day}: forecast" in rendered for day in range(6, 17))
