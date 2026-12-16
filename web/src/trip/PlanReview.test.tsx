import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PlanReview } from "./PlanReview";

describe("PlanReview", () => {
  it("keeps the itinerary clear when there are no new review notes", () => {
    const {container} = render(<PlanReview />);
    expect(container.childElementCount).toBe(0);
  });

  it("surfaces actionable issues once and releases them after an edit", () => {
    const note = "末日有一段路程用时未知，请核对。";
    const {rerender} = render(<PlanReview notes={[note, note]} />);
    expect(screen.getAllByText(note)).toHaveLength(1);
    expect(screen.getByText(/出发前核对/)).toBeTruthy();
    rerender(<PlanReview notes={[]} />);
    expect(screen.queryByText(note)).toBeNull();
  });
});
