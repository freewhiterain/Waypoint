import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { CostCard } from "@/components/PlanPanel";
import { day, plan, slot } from "@/test/fixtures";

afterEach(cleanup);

it("当天往返不展示住宿估算，跨日保留房费说明", () => {
  const first = day(1, [slot("morning", "成都大熊猫繁育研究基地", 55)]);
  const view = render(<CostCard plan={plan([first], { adults: 2 })} />);
  expect(screen.getByText("门票")).toBeTruthy();
  expect(screen.queryByText(/住宿/)).toBeNull();
  view.rerender(<CostCard plan={plan([first, day(2, [])], { adults: 2 })} />);
  expect(screen.getByText("住宿 · 1 晚")).toBeTruthy();
  expect(screen.getByText(/住宿按一间房/)).toBeTruthy();
});
