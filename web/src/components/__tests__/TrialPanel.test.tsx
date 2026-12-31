// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import TrialPanel from "../TrialPanel";

afterEach(()=>{cleanup();vi.unstubAllGlobals();});

it("loads on demand, redeems once and displays the new balance", async()=>{
  const state = {enabled: true, owner: false, balance: null};
  const submit = vi.fn()
    .mockResolvedValueOnce(Response.json(state))
    .mockResolvedValueOnce(Response.json({...state,balance:{
      total:3000000,remaining:2050000,left:2,tasks:3,today:1000000,expires:1900000000,
    }}));
  vi.stubGlobal("fetch",submit);
  render(<TrialPanel />);
  expect(submit).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("AI 体验额度"));
  const box = await screen.findByLabelText("体验邀请码");
  fireEvent.change(box,{target:{value:"test-invitation-code"}});
  fireEvent.click(screen.getByRole("button",{name:"兑换"}));
  await waitFor(()=>expect(screen.getByText("¥2.05")).toBeTruthy());
  expect(submit).toHaveBeenCalledTimes(2);
  expect(submit.mock.calls[1][0]).toMatch(/\/trial\/redeem$/);
  expect(screen.queryByLabelText("体验邀请码")).toBeNull();
});