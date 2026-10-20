import { Link2, Link2Off, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api";
import { Chips, Segmented, Toggle } from "../components/ui";
import { useStore } from "../store";
import type { Kind, PlanResult, ProcessSpec, Resize } from "../types";

/** Ask the backend what a spec will produce (dims, bitrates, encoder) - debounced, cancels stale calls. */
export function usePlan(fileId: string | null | undefined, spec: ProcessSpec | null): { plan: PlanResult | null; loading: boolean } {
  const [plan, setPlan] = useState<PlanResult | null>(null);
  const [loading, setLoading] = useState(false);
  const key = JSON.stringify(spec);
  useEffect(() => {
    if (!fileId || !spec) return setPlan(null);
    let stale = false;
    setLoading(true);
    const t = setTimeout(() => {
      api.plan(fileId, spec)
        .then((p) => !stale && setPlan(p))
        .catch((e) => !stale && setPlan({ kind: "video", error: e.message }))
        .finally(() => !stale && setLoading(false));
    }, 180);
    return () => { stale = true; clearTimeout(t); };
  }, [fileId, key]); // eslint-disable-line react-hooks/exhaustive-deps
  return { plan, loading };
}

type ResizeKey = "orig" | "2160" | "1440" | "1080" | "720" | "480" | "1:1" | "9:16" | "16:9" | "custom";

const EXPRESS: Record<Exclude<ResizeKey, "orig" | "custom">, Resize> = {
  "2160": { short_side: 2160 },
  "1440": { short_side: 1440 },
  "1080": { short_side: 1080 },
  "720": { short_side: 720 },
  "480": { short_side: 480 },
  "1:1": { width: 1080, height: 1080, fit: "cover", upscale: true },
  "9:16": { width: 1080, height: 1920, fit: "cover", upscale: true },
  "16:9": { width: 1920, height: 1080, fit: "cover", upscale: true },
};

const norm = (r: Resize) => JSON.stringify(Object.fromEntries(Object.entries(r).filter(([, v]) => v != null).sort()));

function keyOf(r: Resize | null | undefined): ResizeKey {
  if (!r) return "orig";
  const hit = Object.entries(EXPRESS).find(([, v]) => norm(v) === norm(r));
  return (hit?.[0] as ResizeKey) ?? "custom";
}

export function ResizePicker({ value, onChange, kind, srcW, srcH }: {
  value: Resize | null | undefined; onChange: (r: Resize | null) => void; kind?: Kind; srcW?: number; srcH?: number;
}) {
  const [mode, setMode] = useState<ResizeKey>(keyOf(value));
  const [w, setW] = useState<number | "">(value?.width ?? "");
  const [h, setH] = useState<number | "">(value?.height ?? "");
  const [lock, setLock] = useState(value?.fit ? value.fit === "max" : true);
  const [fit, setFit] = useState<"cover" | "pad" | "stretch">(value?.fit && value.fit !== "max" ? value.fit : "cover");
  const ratio = srcW && srcH ? srcW / srcH : null;

  useEffect(() => setMode(keyOf(value)), [JSON.stringify(value)]); // eslint-disable-line react-hooks/exhaustive-deps

  const pick = (k: ResizeKey) => {
    setMode(k);
    if (k === "orig") onChange(null);
    else if (k !== "custom") onChange(EXPRESS[k]);
    else emit(w, h, lock, fit);
  };
  const emit = (W: number | "", H: number | "", L: boolean, F: typeof fit) => {
    if (!W && !H) return onChange(null);
    onChange(L ? { width: W || null, height: H || null, fit: "max", upscale: true } : { width: W || null, height: H || null, fit: W && H ? F : "max", upscale: true });
  };
  const setDim = (which: "w" | "h", raw: string) => {
    const v = raw === "" ? "" : Math.max(0, Math.round(Number(raw)));
    let W = which === "w" ? v : w;
    let H = which === "h" ? v : h;
    if (lock && ratio && v) {
      if (which === "w") H = Math.round(Number(v) / ratio / 2) * 2;
      else W = Math.round(Number(v) * ratio / 2) * 2;
    }
    setW(W);
    setH(H);
    emit(W, H, lock, fit);
  };

  const opts: { value: ResizeKey; label: string }[] = [
    { value: "orig", label: "Original" },
    { value: "2160", label: "4K" },
    { value: "1440", label: "1440p" },
    { value: "1080", label: "1080p" },
    { value: "720", label: "720p" },
    { value: "480", label: "480p" },
    { value: "1:1", label: "1:1" },
    { value: "9:16", label: "9:16" },
    { value: "16:9", label: "16:9" },
    { value: "custom", label: "Custom" },
  ];
  return (
    <div className="stack-sm">
      <Chips value={mode} onChange={pick} options={opts.map((o) => ({
        ...o,
        title: kind === "image" && /^\d+$/.test(o.value) ? `Short side ${o.value}px` : undefined,
      }))} />
      {mode === "custom" && (
        <div className="row" style={{ alignItems: "flex-end" }}>
          <div className="field grow">
            <label>Width</label>
            <input className="input mono" type="number" min={16} placeholder="auto" value={w} onChange={(e) => setDim("w", e.target.value)} />
          </div>
          <button className={`icon-btn ${lock ? "on" : ""}`} style={{ marginBottom: 3 }} title="Maintain aspect ratio"
            onClick={() => { setLock(!lock); emit(w, h, !lock, fit); }}>
            {lock ? <Link2 size={15} /> : <Link2Off size={15} />}
          </button>
          <div className="field grow">
            <label>Height</label>
            <input className="input mono" type="number" min={16} placeholder="auto" value={h} onChange={(e) => setDim("h", e.target.value)} />
          </div>
        </div>
      )}
      {mode === "custom" && !lock && w && h && (
        <Segmented block value={fit} onChange={(f) => { setFit(f); emit(w, h, lock, f); }} options={[
          { value: "cover", label: "Fill (crop)" }, { value: "pad", label: "Fit (letterbox)" }, { value: "stretch", label: "Stretch" },
        ]} />
      )}
    </div>
  );
}

export function SavePresetButton({ spec, kind }: { spec: ProcessSpec; kind: Kind }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const { loadPresets, toast } = useStore();
  const save = async () => {
    try {
      await api.savePreset({ name: name.trim(), description: desc.trim(), category: kind, icon: "sparkles", spec });
      await loadPresets();
      toast({ tone: "ok", title: "Preset saved", body: `"${name}" is now in your presets and the command palette.` });
      setOpen(false);
      setName("");
      setDesc("");
    } catch (e) {
      toast({ tone: "err", title: "Couldn't save preset", body: (e as Error).message });
    }
  };
  return (
    <>
      <button className="btn" onClick={() => setOpen(true)}><Save size={15} />Save as preset</button>
      {open && createPortal(
        <>
          <div className="overlay" onClick={() => setOpen(false)} />
          <div className="modal">
            <h3>Save workflow as preset</h3>
            <div className="stack-sm">
              <div className="field">
                <label>Name</label>
                <input className="input" autoFocus value={name} maxLength={60} placeholder="e.g. Export for TikTok"
                  onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && name.trim() && save()} />
              </div>
              <div className="field">
                <label>Description</label>
                <input className="input" value={desc} maxLength={200} placeholder="1080×1920, MP4, under 50 MB" onChange={(e) => setDesc(e.target.value)} />
              </div>
              <pre className="log" style={{ maxHeight: 160 }}>{JSON.stringify(spec, null, 2)}</pre>
              <div className="row" style={{ justifyContent: "flex-end" }}>
                <button className="btn ghost" onClick={() => setOpen(false)}>Cancel</button>
                <button className="btn primary" disabled={!name.trim()} onClick={save}><Save size={15} />Save preset</button>
              </div>
            </div>
          </div>
        </>,
        document.body,
      )}
    </>
  );
}

export function GpuToggle({ value, onChange }: { value: boolean | null | undefined; onChange: (v: boolean) => void }) {
  const { system, settings } = useStore();
  const fam = system?.hardware.families[0];
  const on = value ?? settings?.hw_accel ?? true;
  return (
    <Toggle checked={on && !!fam} onChange={onChange} title="GPU acceleration"
      sub={fam ? `${fam.label} · ${Object.values(fam.encoders).join(", ")}` : "No supported GPU encoder detected"} />
  );
}
