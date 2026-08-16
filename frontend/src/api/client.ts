// FastAPI 백엔드와 통신하는 얇은 래퍼. 쿠키 기반 세션 인증이라
// credentials: "include"가 항상 필요하다 (백엔드 CORS도 이 origin을
// allow_credentials=True로 열어둠 - src/api/main.py 참고).

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
export const WS_BASE_URL = API_BASE_URL.replace(/^http/, "ws");

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(options.headers ?? {}) },
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail.detail ?? `요청 실패 (${res.status})`);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export interface QueueItem {
  id: string;
  user_id: string;
  platform: string;
  company: string;
  job_title: string;
  jd_text: string;
  apply_url: string | null;
  fit_score: number;
  reasoning: string;
  matched_strengths: string[];
  gaps: string[];
  draft_resume_summary: string;
  draft_cover_letter: string;
  highlighted_projects: string[];
  status: string;
  created_at: string;
  submitted_at: string | null;
  error: string | null;
}

export interface PlatformStatus {
  platform: string;
  logged_in: boolean;
}

export interface CareerLedger {
  contact: { name: string; email: string; phone: string; links: string[] };
  pitch: string;
  work_experiences: {
    id: string;
    company: string;
    title: string;
    period: string;
    achievements: string[];
    tech_stack: string[];
  }[];
  projects: {
    id: string;
    name: string;
    period: string;
    role: string;
    problem: string;
    actions: string;
    result: string;
  }[];
  skills: { languages: string[]; frameworks_tools: string[]; other: string[] };
  education: { id: string; school: string; degree: string; field: string; period: string; note: string }[];
  preferences: { desired_roles: string[]; salary_range: string; work_style: string; motivation: string };
}

export interface ProfileOut {
  ledger: CareerLedger;
  rendered_text: string;
  gaps: string[];
}

export type ChatEvent =
  | { type: "text"; text: string }
  | { type: "tool_call"; name: string; input: Record<string, unknown> }
  | { type: "tool_result"; name: string; result: Record<string, unknown> }
  | { type: "done" };

export const api = {
  login: (email: string, password: string) =>
    request<{ id: string; email: string }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  logout: () => request<{ ok: boolean }>("/auth/logout", { method: "POST" }),

  listQueue: (status?: string) => request<QueueItem[]>(`/queue${status ? `?status=${status}` : ""}`),
  approveItem: (id: string) => request<QueueItem>(`/queue/${id}/approve`, { method: "POST" }),
  skipItem: (id: string) => request<QueueItem>(`/queue/${id}/skip`, { method: "POST" }),

  createChatSession: () => request<{ id: string }>("/chat/sessions", { method: "POST" }),

  getProfile: () => request<ProfileOut>("/profile"),

  listPlatforms: () => request<PlatformStatus[]>("/platforms"),
  startLogin: (platform: string) =>
    request<{ token: string; login_url: string }>(`/platforms/${platform}/login/start`, {
      method: "POST",
    }),
  confirmLogin: (platform: string, token: string) =>
    request<{ storage_state_path: string }>(`/platforms/${platform}/login/confirm`, {
      method: "POST",
      body: JSON.stringify({ token }),
    }),
};
