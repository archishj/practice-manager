import { api } from "./client";

export interface Me {
  username: string;
  first_name: string;
  last_name: string;
  role: string | null;
  timezone: string;
  has_mfa: boolean;
  is_verified: boolean;
}

export type LoginResponse =
  | { mfa_required: true }
  | { enrollment_required: true; secret: string; otpauth_url: string };

export const ensureCsrf = () => api.get<{ detail: string }>("/api/auth/csrf/");
export const login = (username: string, password: string) =>
  api.post<LoginResponse>("/api/auth/login/", { username, password });
export const verifyMfa = (token: string) =>
  api.post<{ verified: boolean; enrolled?: boolean }>("/api/auth/mfa/verify/", { token });
export const logout = () => api.post<void>("/api/auth/logout/", {});
export const fetchMe = () => api.get<Me>("/api/auth/me/");
