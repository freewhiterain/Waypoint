import { verify } from "./verification";
import type { Conversation, HistoryMessage, StreamEvent, TravelPlanDraft, User } from "./types";

const TOKEN_KEY = "waypoint.token";
const USER_KEY = "waypoint.user";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

export function loadSession(): { token: string; user: User | null } {
  try {
    const token = localStorage.getItem(TOKEN_KEY) || "";
    const raw = localStorage.getItem(USER_KEY);
    return { token, user: raw ? (JSON.parse(raw) as User) : null };
  } catch {
    return { token: "", user: null };
  }
}

export function saveSession(token: string, user: User | null) {
  try {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
      localStorage.setItem(USER_KEY, JSON.stringify(user));
    } else {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
    }
  } catch {
    /* 隐私模式下 localStorage 可能不可用，会话只在内存里保持 */
  }
}

let authToken = loadSession().token;
let onUnauthorized: () => void = () => {};

export function setAuthToken(token: string) {
  authToken = token;
}

export function setUnauthorizedHandler(handler: () => void) {
  onUnauthorized = handler;
}

function headers(json = true): HeadersInit {
  const result: Record<string, string> = {};
  if (json) result["Content-Type"] = "application/json";
  if (authToken) result.Authorization = `Bearer ${authToken}`;
  return result;
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail) && body.detail[0]?.msg) return body.detail[0].msg;
  } catch {
    /* 非 JSON 错误体 */
  }
  return `请求失败（${response.status}）`;
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const send = (extra: Record<string, string> = {}) => fetch(path, {
    method,
    headers: { ...headers(body !== undefined), ...extra },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let response = await send();
  if (response.status === 428 && ["/api/v1/users/login", "/api/v1/users/register"].includes(path)) {
    const email = path.endsWith("/register") ? (body as { email: string }).email : undefined;
    response = await send(await verify("/api/v1", email));
  }
  if (response.status === 401) onUnauthorized();
  if (!response.ok) throw new ApiError(await errorMessage(response), response.status);
  return (await response.json()) as T;
}

interface TokenResponse {
  access_token: string;
  user: User;
}

export interface MapTileConfig {
  url: string;
  attribution: string;
  subdomains: string[];
}

export interface MapRoutePoint {
  lat: number;
  lng: number;
}

export interface MapRouteResult {
  polyline: [number, number][];
  source: "amap" | "straight";
}

export interface MapNearbyPlace {
  name: string;
  address: string;
  lat: number;
  lng: number;
  distance_m: number;
  category: string;
}

export interface PlanVariantResult {
  variant: TravelPlanDraft;
  label: string;
}

export interface TripShare {
  token: string;
  title: string;
  plan: TravelPlanDraft;
  created_at: string;
}

export interface CreatedTripShare {
  token: string;
  share_url: string;
  created_at: string;
}

export interface ApprovalRecord {
  id: string;
  task_id: string;
  user_id: string;
  action: string;
  payload: Record<string, unknown>;
  status: string;
}

export interface SavedItinerary {
  id: string;
  user_id: string;
  conversation_id: string;
  version: number;
  title: string;
  content: TravelPlanDraft;
  updated_at: string;
}

export interface PreferenceRecord {
  id: string;
  user_id: string;
  key: string;
  value: unknown;
  source: string;
  confirmed_at: string;
  updated_at: string;
}

export interface GuideImportResult {
  destination: string | null;
  must_visit: string[];
  food_preferences: string[];
  styles: string[];
  suggested_prompt: string;
}

export interface BookingImportResult {
  origin: string | null;
  destination: string | null;
  departure_date: string | null;
  days: number;
  arrival_time: string | null;
  departure_time: string | null;
  hotel_name: string | null;
  transport_note: string | null;
  suggested_prompt: string;
}

export interface FootprintsResult {
  total_trips: number;
  total_cities: number;
  cities: { name: string; count: number; lat: number | null; lng: number | null; latest_date: string | null; titles: string[] }[];
}

export interface MultiCityRequest {
  legs: { destination: string; days: number; origin?: string | null }[];
  departure_date: string;
  base_requirement: TravelPlanDraft["requirement"];
  conversation_id?: string | null;
}

export const api = {
  mapTiles: () => request<MapTileConfig>("GET", "/api/v1/map/tiles"),
  mapRoute: (points: MapRoutePoint[], mode: "driving" | "walking" = "driving") =>
    request<MapRouteResult>("POST", "/api/v1/map/route", { points, mode }),
  mapNearby: (lat: number, lng: number, keyword: string, city: string, radius = 1000) => {
    const params = new URLSearchParams({ lat: String(lat), lng: String(lng), keyword, city, radius: String(radius) });
    return request<MapNearbyPlace[]>("GET", `/api/v1/map/nearby?${params.toString()}`);
  },
  mutatePlan: (plan: TravelPlanDraft, action: string, payload: Record<string, unknown>, conversation_id?: string | null) =>
    request<TravelPlanDraft>("POST", "/api/v1/drafts/mutate", { plan, action, payload, conversation_id }),
  planVariant: (plan: TravelPlanDraft, mode: "budget" | "relaxed") =>
    request<PlanVariantResult>("POST", "/api/v1/drafts/variant", { plan, mode }),
  createShare: (data: { title: string; plan: TravelPlanDraft; conversation_id?: string | null }) =>
    request<CreatedTripShare>("POST", "/api/v1/shares", data),
  getShare: (token: string) => request<TripShare>("GET", `/api/v1/shares/${encodeURIComponent(token)}`),
  deleteShare: (token: string) => request<{ message: string }>("DELETE", `/api/v1/shares/${encodeURIComponent(token)}`),
  listItineraries: () => request<{ items: SavedItinerary[] }>("GET", "/api/v1/itineraries"),
  requestItinerarySave: (conversationId: string, data: { task_id: string; title: string; content: TravelPlanDraft }) =>
    request<ApprovalRecord>("POST", `/api/v1/itineraries/${encodeURIComponent(conversationId)}/save`, data),
  decideApproval: (id: string, decision: "approve" | "edit" | "reject", payload?: Record<string, unknown>) =>
    request<{ approval: ApprovalRecord; applied: Record<string, unknown> | null }>("POST", `/api/v1/approvals/${encodeURIComponent(id)}/decision`, { decision, payload }),
  listPreferences: () => request<{ items: PreferenceRecord[] }>("GET", "/api/v1/preferences"),
  proposePreference: (data: { task_id: string; key: string; value: unknown }) =>
    request<ApprovalRecord>("POST", "/api/v1/preferences/proposals", data),
  deletePreference: (key: string) => request<{ deleted: boolean }>("DELETE", `/api/v1/preferences/${encodeURIComponent(key)}`),
  importGuide: (text: string, destination?: string) =>
    request<GuideImportResult>("POST", "/api/v1/import/guide", { text, destination }),
  importBooking: (text: string) =>
    request<BookingImportResult>("POST", "/api/v1/import/booking", { text }),
  planMultiCity: (data: MultiCityRequest) =>
    request<{ draft: TravelPlanDraft; draft_version: number | null }>("POST", "/api/v1/tasks/multi-city", data),
  getFootprints: () => request<FootprintsResult>("GET", "/api/v1/footprints"),
  login: (username: string, password: string) =>
    request<TokenResponse>("POST", "/api/v1/users/login", { username, password }),
  register: (username: string, email: string, password: string) =>
    request<TokenResponse>("POST", "/api/v1/users/register", { username, email, password }),
  listConversations: () => request<Conversation[]>("GET", "/api/v1/conversations"),
  createConversation: (title = "新的旅程") =>
    request<Conversation & { initial_message: HistoryMessage }>("POST", "/api/v1/conversations", { title }),
  renameConversation: (id: string, title: string) =>
    request<Conversation>("PATCH", `/api/v1/conversations/${id}`, { title }),
  deleteConversation: (id: string) => request<unknown>("DELETE", `/api/v1/conversations/${id}`),
  history: (id: string) =>
    request<{ conversation: Conversation; messages: HistoryMessage[] }>("GET", `/api/v1/chat/history/${id}`),
};

/**
 * 读取 POST 返回的 SSE 流。帧可能被网络切成任意片段，按空行分帧后再解析。
 */
export async function streamPost(
  path: string,
  body: unknown,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(path, {
    method: "POST",
    headers: headers(true),
    body: JSON.stringify(body),
    signal,
  });
  if (response.status === 401) onUnauthorized();
  if (!response.ok || !response.body) throw new ApiError(await errorMessage(response), response.status);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const data = frame
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trimStart())
        .join("\n");
      if (data) {
        let event: StreamEvent | undefined;
        try {
          event = JSON.parse(data) as StreamEvent;
        } catch {
          /* 忽略无法解析的帧 */
        }
        // 回调里抛出的错误（比如规划流里的 error 事件）要传给调用方，不能当成坏帧吞掉。
        if (event) onEvent(event);
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
}
