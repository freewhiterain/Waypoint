"""确定性的旅行研究 Planner。"""

from app.schemas.planning import ResearchTask, TravelRequirement


def create_research_plan(requirement: TravelRequirement) -> list[ResearchTask]:
    """Build the route dependencies from the place searches actually requested."""
    city = requirement.destination
    same_day_return = requirement.days == 1 and bool(requirement.departure_time)

    def task(kind: str, query: str, *tools: str, after: list[ResearchTask] | None = None):
        return ResearchTask(
            task_type=kind, query=query, required_tools=list(tools),
            dependencies=[item.id for item in after or ()],
            completion_criteria=["返回结构化候选项", "事实结论附带 Evidence", "缺失实时数据时明确降级"],
        )

    places = [task("attractions", f"研究{city}的景点、文化和适合的游览区域", "hybrid_rag", "search")]
    # Do not route an explicit day trip from a hotel the traveller never visits.
    # An open-ended city leg can still need an overnight stop.
    if not same_day_return:
        places.append(task("hotel", f"研究{city}适合本次行程的住宿区域与住宿类型", "hotel_api", "map"))
    places.append(task("food", f"研究{city}本地美食与用户饮食偏好匹配情况", "hybrid_rag", "search"))

    weather = task("weather", f"查询{city}在{requirement.departure_date}前后的天气与出行条件", "weather_api")
    stops = "景点与餐饮" if same_day_return else "景点、住宿与餐饮"
    route = task("transport", f"计算{city}市内{stops}之间的交通方式和耗时", "route_graph", "map", after=places)
    return [*places, weather, route]


def parallel_groups(tasks: list[ResearchTask]) -> list[list[ResearchTask]]:
    """按依赖关系生成可并行执行的任务组，并检测循环依赖。"""
    remaining = {task.id: task for task in tasks}
    completed: set[str] = set()
    groups: list[list[ResearchTask]] = []

    while remaining:
        ready = [
            task
            for task in remaining.values()
            if set(task.dependencies).issubset(completed)
        ]
        if not ready:
            raise ValueError("研究任务存在循环依赖或引用了不存在的依赖")
        groups.append(ready)
        for task in ready:
            completed.add(task.id)
            remaining.pop(task.id)

    # 没有别的任务依赖它的（天气）推到最后一批：批与批之间要等齐，天气接口慢时（Open-Meteo 常要 6~7 秒）
    # 放在第一批会白白拖住交通。放到最后一批和交通并行，总耗时少一截。
    if len(groups) > 1:
        needed = {dependency for task in tasks for dependency in task.dependencies}
        for group in groups[:-1]:
            leaves = [task for task in group if task.id not in needed]
            if len(leaves) < len(group):
                for task in leaves:
                    group.remove(task)
                    groups[-1].append(task)
    return groups
