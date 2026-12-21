export async function api<T>(
  path: string,
  body?: object,
  method = "POST",
): Promise<T> {
  const options: RequestInit = { cache: "no-store" };
  if (body) {
    const { csrf } = await api<{ csrf: string }>("/auth/csrf");
    options.method = method;
    options.headers = {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
    };
    options.body = JSON.stringify(body);
  }
  const r = await fetch("/api" + path, options);
  if (!r.ok) {
    if (
      (r.status === 401 && !path.startsWith("/auth/")) ||
      (r.status === 403 && path.startsWith("/admin/"))
    )
      window.dispatchEvent(new Event("kh-expired"));
    throw r.status;
  }
  return r.status === 204 ? (undefined as T) : r.json();
}

export function serviceError(e: unknown, fallback: string) {
  if (e instanceof TypeError) return "网络连接中断，请检查网络后重试。";
  if (typeof e === "number" && e >= 500) return "服务暂时不可用，请稍后重试。";
  return fallback;
}
