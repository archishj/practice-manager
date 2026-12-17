// Thin fetch wrapper. Session cookies ride along (credentials: "include");
// same-origin in dev via the Vite proxy and in prod via the Django-served SPA.
//
// CSRF: Django's SessionAuthentication enforces CSRF on unsafe methods once a
// session exists. The SPA reads the csrftoken cookie (set by /api/auth/csrf/)
// and echoes it back in the X-CSRFToken header.

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function csrfToken(): string | undefined {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match?.[1];
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...(init?.headers as Record<string, string> | undefined),
  };
  if (method !== "GET" && method !== "HEAD") {
    const token = csrfToken();
    if (token) headers["X-CSRFToken"] = token;
    if (init?.body !== undefined && !(init.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
    }
  }

  const res = await fetch(path, { credentials: "include", ...init, method, headers });
  if (!res.ok) {
    // Carry the server's structured detail (e.g. "Conflicts with …'s session at 17:00.")
    let message = `Request failed: ${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body && typeof body.detail === "string") message = body.detail;
    } catch {
      // not JSON — keep the generic message
    }
    throw new ApiError(res.status, message);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body: unknown) =>
    request<T>(path, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  postForm: <T>(path: string, formData: FormData) =>
    request<T>(path, {
      method: "POST",
      body: formData,
    }),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  delete: <T>(path: string) =>
    request<T>(path, {
      method: "DELETE",
    }),
};
