import { create } from "zustand";
import { api, connectEvents, uploadFiles, type JobEvent } from "./api";
import type { Job, Page, Preset, Settings, SystemInfo, Uploading, WorkFile } from "./types";

export interface Toast {
  id: number;
  tone: "ok" | "err" | "info";
  title: string;
  body?: string;
  actions?: { label: string; run: () => void }[];
}

const PAGES: Page[] = ["workspace", "downloader", "converter", "compressor", "editor", "queue", "settings"];
const pageFromHash = (): Page => {
  const p = location.hash.replace(/^#\/?/, "") as Page;
  return PAGES.includes(p) ? p : "workspace";
};

interface State {
  page: Page;
  online: boolean;
  system: SystemInfo | null;
  settings: Settings | null;
  presets: Preset[];
  files: WorkFile[];
  selected: string[];
  uploads: Uploading[];
  jobs: Record<string, Job>;
  queueOpen: boolean;
  paletteOpen: boolean;
  toasts: Toast[];
  pendingUrl: string | null;
  pendingPreset: string | null;
  editorFile: string | null;

  init: () => () => void;
  go: (p: Page) => void;
  set: (patch: Partial<State>) => void;
  addFiles: (files: File[]) => Promise<WorkFile[]>;
  removeFile: (id: string) => Promise<void>;
  toggleSelect: (id: string, only?: boolean) => void;
  selectAll: (ids: string[]) => void;
  loadPresets: () => Promise<void>;
  saveSettings: (s: Settings) => Promise<void>;
  toast: (t: Omit<Toast, "id">) => void;
  dismiss: (id: number) => void;
  clearFinished: () => Promise<void>;
}

let toastId = 0;
let uploadKey = 0;

export const useStore = create<State>((set, get) => ({
  page: pageFromHash(),
  online: true,
  system: null,
  settings: null,
  presets: [],
  files: [],
  selected: [],
  uploads: [],
  jobs: {},
  queueOpen: false,
  paletteOpen: false,
  toasts: [],
  pendingUrl: null,
  pendingPreset: null,
  editorFile: null,

  init: () => {
    const onHash = () => set({ page: pageFromHash() });
    window.addEventListener("hashchange", onHash);
    api.system().then((system) => set({ system })).catch(() => set({ online: false }));
    api.settings().then((settings) => {
      set({ settings });
      document.documentElement.dataset.accent = settings.accent;
    });
    api.files().then((files) => set({ files }));
    get().loadPresets();
    const close = connectEvents(
      (e) => applyEvent(e, set, get),
      (online) => set({ online }),
    );
    return () => {
      close();
      window.removeEventListener("hashchange", onHash);
    };
  },

  go: (page) => {
    if (location.hash !== `#/${page}`) location.hash = `/${page}`;
    set({ page, paletteOpen: false });
  },

  set: (patch) => set(patch),

  addFiles: async (files) => {
    if (!files.length) return [];
    const key = `u${++uploadKey}`;
    const name = files.length === 1 ? files[0].name : `${files.length} files`;
    set((s) => ({ uploads: [...s.uploads, { key, name, progress: 0 }] }));
    try {
      const { added, errors } = await uploadFiles(files, (p) =>
        set((s) => ({ uploads: s.uploads.map((u) => (u.key === key ? { ...u, progress: p } : u)) })),
      );
      set((s) => ({ files: [...s.files, ...added], selected: [...new Set([...s.selected, ...added.map((f) => f.id)])] }));
      errors.forEach((body) => get().toast({ tone: "err", title: "Couldn't add a file", body }));
      return added;
    } finally {
      set((s) => ({ uploads: s.uploads.filter((u) => u.key !== key) }));
    }
  },

  removeFile: async (id) => {
    await api.removeFile(id);
    set((s) => ({
      files: s.files.filter((f) => f.id !== id),
      selected: s.selected.filter((x) => x !== id),
      editorFile: s.editorFile === id ? null : s.editorFile,
    }));
  },

  toggleSelect: (id, only) =>
    set((s) => ({
      selected: only ? [id] : s.selected.includes(id) ? s.selected.filter((x) => x !== id) : [...s.selected, id],
    })),

  selectAll: (ids) => set({ selected: ids }),

  loadPresets: async () => set({ presets: await api.presets() }),

  saveSettings: async (s) => {
    const settings = await api.saveSettings(s);
    document.documentElement.dataset.accent = settings.accent;
    set({ settings, system: get().system ? { ...get().system!, output_dir: settings.output_dir } : null });
  },

  toast: (t) => {
    const id = ++toastId;
    set((s) => ({ toasts: [...s.toasts.slice(-2), { ...t, id }] }));
    setTimeout(() => get().dismiss(id), t.tone === "err" ? 9000 : 5000);
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),

  clearFinished: async () => {
    await api.clearJobs();
  },
}));

function applyEvent(e: JobEvent, set: (fn: (s: State) => Partial<State>) => void, get: () => State) {
  if (e.type === "snapshot") {
    set(() => ({ jobs: Object.fromEntries(e.jobs.map((j) => [j.id, j])) }));
    return;
  }
  if (e.type === "removed") {
    set((s) => {
      const jobs = { ...s.jobs };
      e.ids.forEach((id) => delete jobs[id]);
      return { jobs };
    });
    return;
  }
  const prev = get().jobs[e.job.id];
  set((s) => ({ jobs: { ...s.jobs, [e.job.id]: e.job } }));
  const j = e.job;
  const wasActive = !prev || prev.status === "queued" || prev.status === "running";
  if (!wasActive) return;
  if (j.status === "done") {
    const out = j.outputs[0];
    get().toast({
      tone: "ok",
      title: j.kind === "download" ? "Download complete" : j.kind === "frame" ? "Frame saved" : "Export complete",
      body: out ? `${out.name}` : j.title,
      actions: out
        ? [{ label: "Open", run: () => openOutput(j.id) }, { label: "Folder", run: () => api.reveal(j.id, 0) }]
        : undefined,
    });
  } else if (j.status === "failed") {
    get().toast({ tone: "err", title: `Failed · ${j.title}`, body: j.error ?? undefined });
  }
}

/** Open a job's result in its default app; says so if it was moved or deleted since. */
export const openOutput = (id: string, n = 0) =>
  api.open(id, n).catch((e: Error) => useStore.getState().toast({ tone: "err", title: "Couldn't open the file", body: e.message }));

/** Jobs newest-first. */
export const sortedJobs = (jobs: Record<string, Job>) => Object.values(jobs).sort((a, b) => b.created - a.created);
export const isActive = (j: Job) => j.status === "queued" || j.status === "running";
