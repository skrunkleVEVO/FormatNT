import {
  Ban, ClipboardPaste, CornerDownLeft, Cpu, FolderOpen, Palette, PanelRight, Search, Sparkles, Trash2, Upload, type LucideIcon,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { cx } from "../format";
import { isActive, useStore } from "../store";
import { openFilePicker, URL_RE } from "./Files";
import { NAV } from "./Shell";
import { Kbd, PRESET_ICONS } from "./ui";

interface Action {
  id: string;
  group: string;
  label: string;
  hint?: string;
  icon: LucideIcon;
  keys?: string;
  run: () => void;
}

/** Subsequence fuzzy match. Returns a score (higher is better) and matched indices, or null. */
export function fuzzy(query: string, text: string): { score: number; hits: number[] } | null {
  const q = query.toLowerCase().replace(/\s+/g, "");
  if (!q) return { score: 0, hits: [] };
  const t = text.toLowerCase();
  const hits: number[] = [];
  let score = 0;
  let last = -1;
  for (const ch of q) {
    const i = t.indexOf(ch, last + 1);
    if (i === -1) return null;
    score += i === last + 1 ? 6 : 1; // consecutive runs
    if (i === 0 || " -/·".includes(t[i - 1])) score += 4; // word starts
    hits.push(i);
    last = i;
  }
  if (score < q.length * 2) return null; // scattered single-letter hits aren't a match
  return { score: score - t.length * 0.05, hits };
}

function Highlight({ text, hits }: { text: string; hits: number[] }) {
  const set = new Set(hits);
  return <>{[...text].map((c, i) => (set.has(i) ? <mark key={i}>{c}</mark> : c))}</>;
}

export const ACCENTS: Record<string, string> = {
  lime: "#c6ff3d", cyan: "#3debff", violet: "#a98bff", amber: "#ffbe3d", pink: "#ff5fb4", mint: "#4dffb4",
};

export function CommandPalette() {
  const store = useStore();
  const { set, go, presets, jobs, settings, saveSettings, toast } = store;
  const [q, setQ] = useState("");
  const [idx, setIdx] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);

  const actions = useMemo<Action[]>(() => {
    const a: Action[] = NAV.map((n, i) => ({
      id: `go-${n.id}`, group: "Navigate", label: `Go to ${n.label}`, hint: n.desc, icon: n.icon, keys: `Alt ${i + 1}`,
      run: () => go(n.id),
    }));
    a.push(
      { id: "upload", group: "Actions", label: "Add files…", icon: Upload, keys: "Ctrl U", run: () => { set({ paletteOpen: false }); openFilePicker(); } },
      {
        id: "paste", group: "Actions", label: "Paste link & download", icon: ClipboardPaste, keys: "Ctrl V",
        run: async () => {
          const text = (await navigator.clipboard.readText().catch(() => "")).trim();
          if (URL_RE.test(text)) set({ pendingUrl: text });
          else toast({ tone: "info", title: "No link on the clipboard", body: "Copy a video or playlist URL first." });
          go("downloader");
        },
      },
      { id: "queue", group: "Actions", label: "Toggle queue panel", icon: PanelRight, keys: "Ctrl J", run: () => set({ queueOpen: !store.queueOpen, paletteOpen: false }) },
      { id: "folder", group: "Actions", label: "Open output folder", icon: FolderOpen, run: () => { api.revealOutputDir(); set({ paletteOpen: false }); } },
      { id: "clear", group: "Actions", label: "Clear finished jobs", icon: Trash2, run: () => { api.clearJobs(); set({ paletteOpen: false }); } },
      {
        id: "cancel-all", group: "Actions", label: "Cancel all active jobs", icon: Ban,
        run: () => { Object.values(jobs).filter(isActive).forEach((j) => api.cancel(j.id)); set({ paletteOpen: false }); },
      },
      {
        id: "rescan", group: "Actions", label: "Re-scan GPU encoders", icon: Cpu,
        run: async () => {
          set({ paletteOpen: false });
          const system = await api.system(true);
          set({ system });
          toast({ tone: "info", title: "Hardware re-scanned", body: system.hardware.families.map((f) => f.label).join(", ") || "No GPU encoders found" });
        },
      },
    );
    for (const p of presets) {
      a.push({
        id: `preset-${p.id}`, group: "Presets", label: p.name, hint: p.description, icon: PRESET_ICONS[p.icon] ?? Sparkles,
        run: () => { set({ pendingPreset: p.id }); go("converter"); },
      });
    }
    if (settings) {
      for (const name of Object.keys(ACCENTS)) {
        a.push({ id: `accent-${name}`, group: "Appearance", label: `Accent: ${name}`, icon: Palette,
          run: () => { saveSettings({ ...settings, accent: name }); set({ paletteOpen: false }); } });
      }
    }
    return a;
  }, [presets, jobs, settings, store.queueOpen]); // eslint-disable-line react-hooks/exhaustive-deps

  const results = useMemo(() => {
    if (!q.trim()) return actions.filter((a) => a.group !== "Appearance").map((a) => ({ a, hits: [] as number[] }));
    return actions
      .map((a) => ({ a, m: fuzzy(q, a.label) ?? (a.hint ? fuzzy(q, a.hint) && { score: -5, hits: [] } : null) }))
      .filter((r): r is { a: Action; m: { score: number; hits: number[] } } => !!r.m)
      .sort((x, y) => y.m.score - x.m.score)
      .map(({ a, m }) => ({ a, hits: m.hits }));
  }, [q, actions]);

  useEffect(() => setIdx(0), [q]);
  useEffect(() => {
    listRef.current?.querySelector(".palette-item.on")?.scrollIntoView({ block: "nearest" });
  }, [idx]);

  const close = () => set({ paletteOpen: false });
  const run = (a?: Action) => a && a.run();

  let lastGroup = "";
  return (
    <>
      <div className="overlay" onClick={close} />
      <div className="palette" role="dialog" aria-label="Command palette">
        <div className="palette-input">
          <Search size={18} className="faint" />
          <input
            autoFocus value={q} placeholder="Type a command or preset…"
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setIdx((i) => Math.min(i + 1, results.length - 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setIdx((i) => Math.max(i - 1, 0)); }
              else if (e.key === "Enter") { e.preventDefault(); run(results[idx]?.a); }
              else if (e.key === "Escape") close();
            }}
          />
          <Kbd>Esc</Kbd>
        </div>
        <div className="palette-list" ref={listRef}>
          {!results.length && <div className="empty">No matching actions</div>}
          {results.map(({ a, hits }, i) => {
            const header = a.group !== lastGroup ? (lastGroup = a.group) : null;
            return (
              <div key={a.id}>
                {header && <div className="palette-group">{header}</div>}
                <div className={cx("palette-item", i === idx && "on")} onMouseMove={() => setIdx(i)} onClick={() => run(a)}>
                  <a.icon size={16} />
                  <span className="grow">
                    <Highlight text={a.label} hits={hits} />
                    {a.hint && <span className="hint">{a.hint}</span>}
                  </span>
                  {a.keys && <Kbd>{a.keys}</Kbd>}
                </div>
              </div>
            );
          })}
        </div>
        <div className="palette-foot">
          <span><Kbd>↑</Kbd><Kbd>↓</Kbd> navigate</span>
          <span><Kbd><CornerDownLeft size={10} /></Kbd> run</span>
          <span style={{ marginLeft: "auto" }}>{results.length} actions</span>
        </div>
      </div>
    </>
  );
}
