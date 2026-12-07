import * as SecureStore from 'expo-secure-store';

export const BASE_URL = process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8000/api/v1';

// Covers the moment in setToken when the stored copy is being replaced.
let writing: string | null = null;

export async function getToken(): Promise<string | null> {
  if (writing) return writing;
  return SecureStore.getItemAsync('auth_token');
}

export async function setToken(token: string) {
  // Delete first: overwriting keeps the old accessibility class. After-first-unlock
  // lets the background geofence refresh sign its request on a locked phone.
  writing = token;
  try {
    await SecureStore.deleteItemAsync('auth_token');
    await SecureStore.setItemAsync('auth_token', token, { keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK });
  } finally {
    writing = null;
  }
}

export async function clearToken() {
  await SecureStore.deleteItemAsync('auth_token');
}

// Set by AuthProvider so a 401 from anywhere in the app can trigger sign-out +
// redirect to Login, instead of leaving the user stuck on a dead screen.
let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: (() => void) | null) {
  onUnauthorized = fn;
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  auth = true,
): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (auth) {
    const token = await getToken();
    if (token) headers['Authorization'] = `Bearer ${token}`;
  }
  const res = await fetch(`${BASE_URL}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    if (res.status === 401 && auth) {
      await clearToken();
      onUnauthorized?.();
    }
    throw Object.assign(new Error(err.detail || 'Request failed'), { status: res.status, body: err });
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export const api = {
  get:    <T>(path: string) => request<T>('GET', path),
  post:   <T>(path: string, body?: unknown, auth = true) => request<T>('POST', path, body, auth),
  put:    <T>(path: string, body?: unknown) => request<T>('PUT', path, body),
  patch:  <T>(path: string, body?: unknown) => request<T>('PATCH', path, body),
  delete: <T>(path: string, body?: unknown) => request<T>('DELETE', path, body),
};
