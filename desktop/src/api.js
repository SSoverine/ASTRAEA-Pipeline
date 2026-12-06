const API_BASE =
  (typeof window !== "undefined" && window.observatory?.apiBaseUrl) ||
  "http://127.0.0.1:8765";

export function apiUrl(path) {
  return `${API_BASE}${path}`;
}

export async function apiGet(path) {
  const res = await fetch(apiUrl(path));
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`API ${res.status}: ${text || res.statusText}`);
  }
  return res.json();
}

export async function apiPost(path, body = {}) {
  const res = await fetch(apiUrl(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`API ${res.status}: ${text || res.statusText}`);
  }
  return res.json();
}

export function openExternalUrl(url) {
  if (window.observatory?.openExternal) {
    window.observatory.openExternal(url);
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}
