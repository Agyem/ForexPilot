export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";
export const API_KEY = process.env.NEXT_PUBLIC_API_KEY ?? "change-me-local-api-key";

export async function apiGet<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "X-API-Key": API_KEY },
    cache: "no-store",
  });
  if (!response.ok) throw new Error(`API error ${response.status}: ${await response.text()}`);
  return (await response.json()) as T;
}
