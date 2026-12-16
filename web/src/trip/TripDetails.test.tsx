import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { TripCard } from "@/components/TripCard";
import { useChat, type TripCall } from "@/store/chat";
import * as client from "@/api/client";

const init = useChat.getState();
const trip: TripCall = {
  callId: "hangzhou", status: "pending", askFields: [], revisions: [], isRevision: false,
  values: { destination: "杭州", departure_date: "2099-12-23", days: "2" },
  recommendation: "", suggestions: [], error: "",
  details: { adults: 2, budget: 2000, arrival_time: "10:00", departure_time: "17:00", styles: ["节奏轻松"] },
};

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  useChat.setState(init, true);
});

describe("出行条件数据流", () => {
  it("表单可回显、修改并提交本次条件，不会改写长期偏好", () => {
    const submitTrip = vi.fn();
    useChat.setState({ submitTrip, busy: false });
    render(<TripCard messageId="m" trip={trip} interactive />);
    expect(screen.getByText(/10:00 抵达/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "慢游" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: /调整出行条件/ }));
    fireEvent.change(screen.getByLabelText("最后一天离开"), { target: { value: "16:15" } });
    fireEvent.change(screen.getByLabelText("成人"), { target: { value: "3" } });
    fireEvent.click(screen.getByLabelText("本次忽略长期偏好"));
    fireEvent.click(screen.getByRole("button", { name: "开始规划" }));
    expect(submitTrip).toHaveBeenCalledWith("m", trip.values, "", {
      adults: 3, departure_time: "16:15", use_preferences: false,
    });
  });

  it("选择新风格只提交结构化字段，恢复原风格后不附加同义标签", () => {
    const submitTrip = vi.fn();
    useChat.setState({ submitTrip, busy: false });
    render(<TripCard messageId="m" trip={{ ...trip, revisions: ["节奏轻松", "必去 西湖"] }} interactive />);
    fireEvent.change(screen.getByPlaceholderText(/想去的地方/), { target: { value: "  不吃辣  " } });
    fireEvent.click(screen.getByRole("button", { name: "特种兵" }));
    expect(screen.queryByText("节奏轻松")).toBeNull();
    expect(screen.getByText("必去 西湖")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "开始规划" }));
    expect(submitTrip).toHaveBeenLastCalledWith("m", trip.values, "不吃辣", { style: "特种兵" });
    fireEvent.click(screen.getByRole("button", { name: "慢游" }));
    fireEvent.click(screen.getByRole("button", { name: "开始规划" }));
    expect(submitTrip).toHaveBeenLastCalledWith("m", trip.values, "不吃辣");
  });

  it("缺省时沿用偏好，只有手动点选标准才覆盖偏好", () => {
    const submitTrip = vi.fn();
    useChat.setState({ submitTrip, busy: false });
    render(<TripCard messageId="m" trip={{ ...trip, details: undefined }} interactive />);
    const standard = screen.getByRole("button", { name: "标准" });
    expect(standard.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(screen.getByRole("button", { name: "开始规划" }));
    expect(submitTrip).toHaveBeenLastCalledWith("m", trip.values, "");
    fireEvent.click(standard);
    fireEvent.click(screen.getByRole("button", { name: "开始规划" }));
    expect(submitTrip).toHaveBeenLastCalledWith("m", trip.values, "", { style: "标准" });
  });

  it("同日时间冲突时不提交，恢复后可提交", () => {
    const submitTrip = vi.fn();
    useChat.setState({ submitTrip, busy: false });
    render(<TripCard messageId="m" trip={{ ...trip, values: { ...trip.values, days: "1" } }} interactive />);
    fireEvent.click(screen.getByRole("button", { name: /调整出行条件/ }));
    const time = screen.getByLabelText("首日抵达");
    fireEvent.change(time, { target: { value: "17:00" } });
    expect(screen.getByRole("alert").textContent).toContain("离开");
    expect(screen.getByRole("button", { name: /收起出行条件.*总预算 ¥2,000/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "开始规划" }));
    expect(submitTrip).not.toHaveBeenCalled();
    fireEvent.change(time, { target: { value: "13:00" } });
    fireEvent.click(screen.getByRole("button", { name: "开始规划" }));
    expect(submitTrip).toHaveBeenCalledOnce();
  });

  it("规划请求按条件分别序列化有变化和无变化的确认信息", async () => {
    const stream = vi.spyOn(client, "streamPost").mockResolvedValue(undefined);
    const details = { departure_time: null, adults: 4, style: "亲子" } as const;
    for (const patch of [details, undefined]) {
      useChat.setState({ currentId: "conversation", messages: [
        { id: "m", role: "assistant", content: "", activities: [], trip },
      ], busy: false });
      await useChat.getState().submitTrip("m", trip.values, "", patch);
      const post = stream.mock.calls[stream.mock.calls.length - 1]?.[1] as { result: Record<string, unknown> };
      expect(post.result).toMatchObject({ destination: "杭州", days: 2 });
      if (patch) expect(post.result.details).toEqual(details);
      else expect(post.result).not.toHaveProperty("details");
    }
  });
});

const call = {
  call_id: "h1",
  tool: "collect_trip_requirements",
  arguments: {
    initial_values: { destination: "杭州", departure_date: "2099-12-23", days: 2 },
    requirement_context: {
      arrival_time: "10:00", departure_time: "17:00", budget: 2000, adults: 2,
      styles: ["节奏轻松"], must_visit: ["西湖"],
    },
  },
};
const conversation = {
  id: "conversation", title: "去杭州", status: "active",
  created_at: "2099-10-04T00:00:00", updated_at: "2099-10-04T00:00:00",
};

describe("旅行条件回放", () => {
  it("实时收卡和重新打开会话得到同一份条件，修改预算时不重复显示旧数字", async () => {
    vi.spyOn(client.api, "listConversations").mockResolvedValue([conversation]);
    vi.spyOn(client.api, "history").mockResolvedValue({
      conversation, messages: [{
        id: "c", role: "assistant", created_at: conversation.created_at,
        content: "正在收集旅行需求。", extra_info: { action: call.tool, tool_call: call },
      }],
    });
    vi.spyOn(client, "streamPost").mockImplementation(async (_path, _params, onEvent) => {
      onEvent({ type: "tool_call", ...call, payload: call });
      onEvent({ type: "done" });
    });
    useChat.setState({ currentId: "conversation", busy: false, conversations: [conversation] });
    await useChat.getState().send("杭州双人两日游");
    const live = useChat.getState().messages.find((m) => m.trip)?.trip;
    expect(live?.details).toMatchObject(trip.details!);
    useChat.setState({ currentId: null, messages: [] });
    await useChat.getState().selectConversation("conversation");
    const saved = useChat.getState().messages.find((m) => m.trip)?.trip;
    expect(saved?.details).toEqual(live?.details);
    render(<TripCard messageId="c" trip={saved!} interactive />);
    fireEvent.click(screen.getByRole("button", { name: /调整出行条件/ }));
    fireEvent.change(screen.getByLabelText(/同行总预算/), { target: { value: "1800" } });
    expect(screen.queryByText(/2,000/)).toBeNull();
    expect(screen.getByText(/1,800/)).toBeTruthy();
    expect(screen.getByText(/西湖/)).toBeTruthy();
  });
});

it("重新进入已确认的会话时以最新时间与人数展示，去掉旧的预算", async () => {
  vi.spyOn(client.api, "history").mockResolvedValue({
    conversation,
    messages: [{
      id: "form", role: "assistant", created_at: conversation.created_at,
      content: "正在收集旅行需求。", extra_info: { action: call.tool, tool_call: call },
    }, {
      id: "answered", role: "user", created_at: conversation.updated_at, content: "已确认",
      extra_info: { tool_result: {
        tool: call.tool, call_id: call.call_id, status: "completed",
        result: { ...call.arguments.initial_values, details: { departure_time: "16:15", adults: 3, budget: null, style: "标准" } },
      } },
    }],
  });
  useChat.setState({ currentId: null, messages: [], busy: false });
  await useChat.getState().selectConversation(conversation.id);
  const saved = useChat.getState().messages.find((m) => m.trip)?.trip;
  expect(saved?.status).toBe("completed");
  render(<TripCard messageId="form" trip={saved!} interactive={false} />);
  expect(screen.getByText(/16:15 离开/)).toBeTruthy();
  expect(screen.getByText(/3 位成人/)).toBeTruthy();
  expect(screen.queryByText(/2,000/)).toBeNull();
  expect(screen.getByText(/标准/)).toBeTruthy();
  expect(screen.queryByText(/节奏轻松/)).toBeNull();
  expect(screen.getByText(/西湖/)).toBeTruthy();
});
