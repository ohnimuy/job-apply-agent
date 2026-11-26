// FastAPI 백엔드와 통신하는 얇은 래퍼. 쿠키 기반 세션 인증이라
// credentials: "include"가 항상 필요하다 (백엔드 CORS도 이 origin을
// allow_credentials=True로 열어둠 - src/api/main.py 참고).

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
export const WS_BASE_URL = API_BASE_URL.replace(/^http/, "ws");

// 세션 만료(401) 시 호출되는 전역 콜백. App.tsx에서 setLoggedIn(false)로 등록한다.
let _onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: () => void) {
  _onUnauthorized = fn;
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(options.headers ?? {}) },
  });
  if (!res.ok) {
    if (res.status === 401) {
      _onUnauthorized?.();
    }
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail.detail ?? `요청 실패 (${res.status})`);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

// request()와 달리 Content-Type을 지정하지 않는다 - 브라우저가 FormData를
// 보고 boundary를 포함한 multipart/form-data 헤더를 자동으로 만든다. 직접
// "multipart/form-data"를 지정하면 boundary가 빠져서 서버가 파싱하지 못한다.
async function requestMultipart<T>(path: string, formData: FormData): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    method: "POST",
    credentials: "include",
    body: formData,
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail.detail ?? `요청 실패 (${res.status})`);
  }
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
    is_current: boolean;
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
  | { type: "text_delta"; text: string }
  | { type: "tool_call"; name: string; input: Record<string, unknown> }
  | { type: "tool_result"; name: string; result: Record<string, unknown> }
  | { type: "done" };

export const api = {
  // 앱 시작 시 기존 쿠키 세션이 유효한지 확인한다.
  // 유효하면 UserOut을 반환, 무효하면 401 → _onUnauthorized 콜백 호출.
  me: () => request<{ id: string; email: string }>("/auth/me"),

  login: (email: string, password: string) =>
    request<{ id: string; email: string }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  register: (email: string, password: string, name?: string) =>
    request<{ id: string; email: string }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password, name: name || undefined }),
    }),
  logout: () => request<{ ok: boolean }>("/auth/logout", { method: "POST" }),

  listQueue: (status?: string) => request<QueueItem[]>(`/queue${status ? `?status=${status}` : ""}`),
  getQueueItem: (id: string) => request<QueueItem>(`/queue/${id}`),
  approveItem: (id: string) => request<QueueItem>(`/queue/${id}/approve`, { method: "POST" }),
  skipItem: (id: string) => request<QueueItem>(`/queue/${id}/skip`, { method: "POST" }),

  createChatSession: () => request<{ id: string }>("/chat/sessions", { method: "POST" }),

  getProfile: () => request<ProfileOut>("/profile"),

  extractAttachmentText: (file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return requestMultipart<{ filename: string; text: string }>("/chat/attachments", formData);
  },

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
