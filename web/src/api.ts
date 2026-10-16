import type { Job, MediaMeta, PlanResult, Preset, ProcessSpec, Settings, SystemInfo, WorkFile } from "./types";

export class ApiError extends Error {}

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      const d = data.detail;
      msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((e) => e.msg?.replace(/^Value error, /, "")).join("; ") : msg;
    } catch {
      /* not JSON */
    }
    throw new ApiError(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  system: (refresh = false) => req<SystemInfo>("GET", `/api/system${refresh ? "?refresh=true" : ""}`),
  settings: () => req<Settings>("GET", "/api/settings"),
  saveSettings: (s: Settings) => req<Settings>("PUT", "/api/settings", s),

  files: () => req<WorkFile[]>("GET", "/api/files"),
  removeFile: (id: string) => req("DELETE", `/api/files/${id}`),
  rawUrl: (id: string) => `/api/files/${id}/raw`,
  thumbUrl: (id: string, t = 0, w = 480) => `/api/files/${id}/thumb?t=${t.toFixed(2)}&w=${w}`,

  plan: (file_id: string, spec: ProcessSpec) => req<PlanResult>("POST", "/api/plan", { file_id, spec }),
  process: (file_ids: string[], spec: ProcessSpec, label?: string) =>
    req<Job[]>("POST", "/api/jobs/process", { file_ids, spec, label }),
  frame: (file_id: string, time: number, format = "png") => req<Job>("POST", "/api/jobs/frame", { file_id, time, format }),

  inspect: (url: string) => req<MediaMeta>("POST", "/api/inspect", { url }),
  download: (body: unknown) => req<Job[]>("POST", "/api/jobs/download", body),

  job: (id: string) => req<Job>("GET", `/api/jobs/${id}`),
  cancel: (id: string) => req<Job>("POST", `/api/jobs/${id}/cancel`),
  retry: (id: string) => req<Job>("POST", `/api/jobs/${id}/retry`),
  clearJobs: () => req<{ removed: string[] }>("POST", "/api/jobs/clear"),
  outputUrl: (id: string, n: number) => `/api/jobs/${id}/outputs/${n}`,
  reveal: (id: string, n: number) => req("POST", `/api/jobs/${id}/outputs/${n}/reveal`),
  revealOutputDir: () => req("POST", "/api/reveal-output-dir"),

  presets: () => req<Preset[]>("GET", "/api/presets"),
  savePreset: (p: Partial<Preset>) => req<Preset>("POST", "/api/presets", p),
  deletePreset: (id: string) => req("DELETE", `/api/presets/${id}`),
};

/** Multipart upload via XHR so we get real upload progress (fetch can't report it). */
export function uploadFiles(files: File[], onProgress: (frac: number) => void): Promise<WorkFile[]> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f, f.name));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/files");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) return resolve(JSON.parse(xhr.responseText));
      let msg = `Upload failed (${xhr.status})`;
      try {
        msg = JSON.parse(xhr.responseText).detail ?? msg;
      } catch {
        /* ignore */
      }
      reject(new ApiError(msg));
    };
    xhr.onerror = () => reject(new ApiError("Upload failed - is formatnt still running?"));
    xhr.send(form);
  });
}

export type JobEvent =
  | { type: "snapshot"; jobs: Job[] }
  | { type: "job"; job: Job }
  | { type: "removed"; ids: string[] };

/** Live job stream (Server-Sent Events). EventSource reconnects automatically. */
export function connectEvents(onEvent: (e: JobEvent) => void, onStatus: (online: boolean) => void): () => void {
  const es = new EventSource("/api/events");
  es.onopen = () => onStatus(true);
  es.onerror = () => onStatus(false);
  es.onmessage = (m) => onEvent(JSON.parse(m.data));
  return () => es.close();
}
