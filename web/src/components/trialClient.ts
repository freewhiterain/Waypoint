import { request } from "@/api/client";

export function trialCall<T>(path: string, body?: unknown) {
  return request<T>(body ? "POST" : "GET", "/api/v1/users/trial" + path, body);
}

export const money = (value: number) => "¥" + (value / 1000000).toLocaleString("zh-CN", {
  minimumFractionDigits: 2, maximumFractionDigits: 6,
});
