import { Check, Cpu, FolderOpen, Info, Keyboard, RefreshCw, SlidersHorizontal, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { ACCENTS } from "../components/CommandPalette";
import { Card, Kbd, Slider, Tabs, Toggle, useTabs } from "../components/ui";
import { cx, modKey } from "../format";
import { useStore } from "../store";
import type { Settings as S } from "../types";

const CODEC_LABEL: Record<string, string> = { h264: "H.264", hevc: "HEVC", av1: "AV1", vp9: "VP9", prores: "ProRes" };

export default function Settings() {
  const { settings, saveSettings, system, set, toast } = useStore();
  const [draft, setDraft] = useState<S | null>(settings);
  const [scanning, setScanning] = useState(false);
  const { tab, setTab, tabs } = useTabs([
    { value: "general", label: "General", icon: SlidersHorizontal },
    { value: "hardware", label: "Hardware", icon: Cpu },
    { value: "about", label: "About & keys", icon: Info },
  ]);
  useEffect(() => setDraft(settings), [settings]);
  if (!draft || !system) return null;

  const dirty = JSON.stringify(draft) !== JSON.stringify(settings);
  const patch = (p: Partial<S>) => setDraft({ ...draft, ...p });
  const save = async () => {
    try {
      await saveSettings(draft);
      toast({ tone: "ok", title: "Settings saved" });
    } catch (e) {
      toast({ tone: "err", title: "Couldn't save settings", body: (e as Error).message });
    }
  };
  const rescan = async () => {
    setScanning(true);
    set({ system: await api.system(true) });
    setScanning(false);
  };
  const hw = system.hardware;

  return (
    <div className="page rows">
      <div className="row between">
        <div className="card tab-strip"><Tabs value={tab} onChange={setTab} tabs={tabs} /></div>
        <div className="row">
          {dirty && <span className="hint">Unsaved changes</span>}
          <button className="btn ghost" disabled={!dirty} onClick={() => setDraft(settings)}>Discard</button>
          <button className="btn primary" disabled={!dirty} onClick={save}><Check size={15} />Save settings</button>
        </div>
      </div>

      {tab === "general" && (
        <div className="page cols even">
          <div className="col">
            <Card title="Output">
              <div className="stack">
                <div className="field">
                  <label>Output folder</label>
                  <div className="row">
                    <input className="input mono" value={draft.output_dir} onChange={(e) => patch({ output_dir: e.target.value })} />
                    <button className="btn" onClick={() => api.revealOutputDir()}><FolderOpen size={15} />Open</button>
                  </div>
                </div>
                <div className="field">
                  <label>Download filename template</label>
                  <input className="input mono" value={draft.filename_template} onChange={(e) => patch({ filename_template: e.target.value })} />
                  <span className="hint">yt-dlp output template · e.g. <span className="mono">%(uploader)s - %(title)s.%(ext)s</span></span>
                </div>
              </div>
            </Card>
            <Card title="Appearance">
              <div className="field">
                <label>Accent</label>
                <div className="swatches">
                  {Object.entries(ACCENTS).map(([name, color]) => (
                    <button key={name} title={name} className={cx("swatch", draft.accent === name && "on")}
                      style={{ background: color, color }} onClick={() => patch({ accent: name })} />
                  ))}
                </div>
              </div>
            </Card>
          </div>
          <div className="col">
            <Card title="Performance">
              <div className="stack">
                <Slider label="Parallel jobs" min={1} max={8} value={draft.max_workers} onChange={(v) => patch({ max_workers: v })}
                  display={`${draft.max_workers} worker${draft.max_workers > 1 ? "s" : ""}`} scale={["1 · gentle", `8 · ${hw.cpu_threads} threads available`]} />
                <Toggle checked={draft.hw_accel} onChange={(v) => patch({ hw_accel: v })} title="Prefer GPU encoders"
                  sub="NVENC / AMF / Quick Sync / VideoToolbox when available, with automatic CPU fallback" />
              </div>
            </Card>
          </div>
        </div>
      )}

      {tab === "hardware" && (
        <div className="page cols even">
          <div className="col">
            <Card title="Graphics" end={
              <button className="btn sm ghost" onClick={rescan} disabled={scanning}><RefreshCw size={13} className={scanning ? "spin" : ""} />Re-scan</button>
            }>
              <div className="stack-sm">
                {hw.gpus.map((g) => <div key={g} className="row"><Cpu size={14} className="faint" /><span className="ellipsis" title={g}>{g}</span></div>)}
                {hw.families.length ? (
                  hw.families.map((f) => (
                    <div key={f.id} className="notice accent"><Zap size={15} className="accent" /><div><b>{f.label}</b> verified with a live test encode</div></div>
                  ))
                ) : (
                  <div className="notice warn">No working GPU encoder found - encoding will use the CPU.</div>
                )}
              </div>
            </Card>
          </div>
          <div className="col">
            <Card title="Encoders" sub="fastest first">
              <table className="enc-table">
                <tbody>
                  {Object.entries(hw.available).map(([codec, encs]) => (
                    <tr key={codec}>
                      <td>{CODEC_LABEL[codec] ?? codec}</td>
                      <td className="row wrap" style={{ gap: 4 }}>
                        {encs.map((e) => <span key={e} className={cx("badge", /nvenc|amf|qsv|videotoolbox/.test(e) && "accent")}>{e}</span>)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          </div>
        </div>
      )}

      {tab === "about" && (
        <div className="page cols even">
          <div className="col">
            <Card title="System">
              <dl className="kv">
                <dt>formatnt</dt><dd>{system.version}</dd>
                <dt>FFmpeg</dt><dd className="ellipsis" title={system.ffmpeg ?? undefined}>{system.ffmpeg ?? "not found"}</dd>
                <dt>yt-dlp</dt><dd>{system.ytdlp}</dd>
                <dt>CPU threads</dt><dd>{hw.cpu_threads}</dd>
                <dt>Platform</dt><dd>{system.platform}</dd>
              </dl>
            </Card>
          </div>
          <div className="col">
            <Card title="Keyboard" end={<Keyboard size={15} className="faint" />}>
              <div className="shortcut-list">
                <span>Command palette</span><Kbd>{modKey} K</Kbd>
                <span>Add files</span><Kbd>{modKey} U</Kbd>
                <span>Paste a link (anywhere)</span><Kbd>{modKey} V</Kbd>
                <span>Toggle queue</span><Kbd>{modKey} J</Kbd>
                <span>Switch module</span><Kbd>Alt 1 – 7</Kbd>
                <span>Editor: play / pause</span><Kbd>Space</Kbd>
                <span>Editor: set in / out</span><Kbd>I / O</Kbd>
                <span>Editor: step frame</span><Kbd>← →</Kbd>
              </div>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
