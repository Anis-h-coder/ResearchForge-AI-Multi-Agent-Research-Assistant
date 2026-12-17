
// Centralized API client for ResearchForge AI.
const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ||
  "https://researchforge-ai-backend.onrender.com"
).replace(/\/$/, "");

async function apiRequest(path, options = {}) {
  let response;

  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers: {
        Accept: "application/json",
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...options.headers,
      },
    });
  } catch (error) {
    console.error("ResearchForge API connection error:", error);
    throw new Error(
      "Unable to connect to ResearchForge AI. Check whether the backend is running."
    );
  }

  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json")
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    const detail = typeof data === "object" && data !== null ? data.detail : data;
    const message =
      typeof detail === "string"
        ? detail
        : detail?.message || detail?.error || `Request failed (${response.status}).`;
    throw new Error(message);
  }

  return data;
}

export function checkBackendHealth() {
  return apiRequest("/api/health");
}

export function runResearch(requestConfig) {
  return apiRequest("/api/research/run", {
    method: "POST",
    body: JSON.stringify(requestConfig),
  });
}

export function getResearchHistory({ limit = 20, offset = 0 } = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  return apiRequest(`/api/research/history?${params.toString()}`);
}

export function getResearchHistoryDetail(runId) {
  if (!runId) {
    throw new Error("A research run ID is required to load its details.");
  }
  return apiRequest(`/api/research/history/${encodeURIComponent(runId)}`);
}

export function deleteResearchHistory(runId) {
  if (!runId) {
    throw new Error("A research run ID is required to delete its history.");
  }
  return apiRequest(`/api/research/history/${encodeURIComponent(runId)}`, {
    method: "DELETE",
  });
}

export { API_BASE_URL };
