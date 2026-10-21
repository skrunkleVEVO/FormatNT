import { Repeat2, Sliders, Sparkles, Target, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { FileList } from "../components/Files";
import { Card, Chips, PRESET_ICONS, Paged, Segmented, Slider, Tabs, Toggle, useTabs } from "../components/ui";
import { cx } from "../format";
import { useStore } from "../store";
import type { Kind, ProcessSpec, VideoCodec, WorkFile } from "../types";
import { GpuToggle, ResizePicker, SavePresetButton, usePlan } from "./shared";

const VIDEO = ["mp4", "webm", "mkv", "mov", "avi", "gif"];
const AUDIO = ["mp3", "wav", "flac", "aac", "ogg", "m4a", "opus"];
const IMAGE = ["png", "jpg", "webp", "avif", "svg", "ico", "bmp", "tiff", "gif"];
const FRAME = ["png", "jpg"];
const ANIMATED = [...VIDEO, "webp"]; // WebP from a video = animated WebP
const LOSSLESS_AUDIO = ["wav", "flac"];
const LOSSY_IMAGE = ["jpg", "webp", "avif"];

const NOTE: Record<string, string> = {
  mp4: "universal", webm: "VP9 · web", mkv: "flexible", mov: "Apple / ProRes", avi: "legacy", gif: "animated",
  mp3: "universal", wav: "PCM", flac: "lossless", aac: "ADTS", ogg: "Vorbis", m4a: "AAC", opus: "efficient",
  png: "lossless", jpg: "photo", webp: "web", avif: "smallest", svg: "vector trace", ico: "icon", bmp: "raw", tiff: "print",
};
const CODEC_LABEL: Record<string, string> = { h264: "H.264", hevc: "HEVC", av1: "AV1", vp9: "VP9", prores: "ProRes" };

/** An animated GIF/WebP: an image with a duration. It converts like a video, or to a still of its first frame. */
export const isAnimated = (f: Pick<WorkFile, "kind" | "info">) => f.kind === "image" && f.info.duration > 0;

export function compatible(f: Pick<WorkFile, "kind" | "info">, fmt: string): boolean {
  if (f.kind === "video") return ANIMATED.includes(fmt) || AUDIO.includes(fmt) || FRAME.includes(fmt);
  if (f.kind === "audio") return AUDIO.includes(fmt);
  return IMAGE.includes(fmt) || (isAnimated(f) && VIDEO.includes(fmt));
}

export default function Converter() {
  const { files, selected, presets, pendingPreset, set, toast, system, loadPresets } = useStore();
  const sel = files.filter((f) => selected.includes(f.id));
  const kinds = new Set<Kind>(sel.map((f) => f.kind));
  const anyAnimated = sel.some(isAnimated);
  const [spec, setSpec] = useState<ProcessSpec>({ format: "mp4", quality: 70 });
  const [presetId, setPresetId] = useState<string | null>(null);

  useEffect(() => {
    if (!pendingPreset) return;
    const p = presets.find((x) => x.id === pendingPreset);
    if (p) {
      setSpec(p.spec);
      setPresetId(p.id);
    }
    set({ pendingPreset: null });
  }, [pendingPreset, presets]); // eslint-disable-line react-hooks/exhaustive-deps

  const patch = (p: Partial<ProcessSpec>) => {
    setSpec((s) => ({ ...s, ...p }));
    setPresetId(null);
  };
  const fmt = spec.format;
  const ok = sel.filter((f) => compatible(f, fmt));
  const skipped = sel.length - ok.length;
  const lead = ok[0];
  const { plan } = usePlan(lead?.id, lead ? spec : null);

  const isContainer = !!system?.container_codecs[fmt];
  const codecs = system?.container_codecs[fmt] ?? [];
  const leadIsVideo = lead?.kind === "video" || (!!lead && isAnimated(lead)); // moving picture: codecs, fps, animated WebP
  const shownPresets = presets.filter((p) => !kinds.size || kinds.has(p.category) || (kinds.has("video") && p.category === "audio"));
  const hasRate = (isContainer && leadIsVideo && spec.video_codec !== "prores") || LOSSY_IMAGE.includes(fmt) || (AUDIO.includes(fmt) && !LOSSLESS_AUDIO.includes(fmt));
  const { tab, setTab, tabs } = useTabs([
    { value: "format", label: "Format" },
    { value: "encoding", label: "Encoding" },
    { value: "picture", label: "Picture", hidden: !lead || lead.kind === "audio" || AUDIO.includes(fmt) },
  ]);

  const groups: { title: string; kind: Kind; formats: string[] }[] = [];
  if (!kinds.size || kinds.has("video") || anyAnimated) groups.push({ title: "Video", kind: "video", formats: kinds.has("video") ? ANIMATED : VIDEO });
  if (!kinds.size || kinds.has("video") || kinds.has("audio")) groups.push({ title: kinds.has("video") && !kinds.has("audio") ? "Audio (extract)" : "Audio", kind: "audio", formats: AUDIO });
  if (!kinds.size || kinds.has("image")) groups.push({ title: "Image", kind: "image", formats: IMAGE });
  else if (kinds.has("video")) groups.push({ title: "Still frame", kind: "image", formats: FRAME });

  const run = async () => {
    try {
      const label = presets.find((p) => p.id === presetId)?.name;
      const jobs = await api.process(ok.map((f) => f.id), spec, label);
      toast({ tone: "info", title: `${jobs.length} conversion${jobs.length > 1 ? "s" : ""} queued`, body: skipped ? `${skipped} incompatible file(s) skipped` : undefined });
      set({ queueOpen: true });
    } catch (e) {
      toast({ tone: "err", title: "Couldn't start", body: (e as Error).message });
    }
  };

  return (
    <div className="page cols">
      <div className="col">
        <Card fill title="Presets" sub="One click · save your own with ‘Save as preset’">
          <Paged items={shownPresets} rowH={58} minCol={190} gap={8} noun="presets" render={(p) => {
            const Icon = PRESET_ICONS[p.icon] ?? Sparkles;
            return (
              <button key={p.id} className={cx("preset", presetId === p.id && "on")} onClick={() => { setSpec(p.spec); setPresetId(p.id); }}>
                <span className="ico"><Icon size={15} /></span>
                <div style={{ minWidth: 0 }}>
                  <b>{p.name}</b>
                  <span>{p.description}</span>
                </div>
                {!p.builtin && (
                  <span className="icon-btn del" role="button" title="Delete preset"
                    onClick={async (e) => { e.stopPropagation(); await api.deletePreset(p.id); loadPresets(); }}>
                    <Trash2 size={13} />
                  </span>
                )}
              </button>
            );
          }} />
        </Card>
        <FileList />
      </div>

      <div className="col">
        <Card fill tabs={<Tabs value={tab} onChange={setTab} tabs={tabs} />} end={<span className="badge accent mono">{fmt.toUpperCase()}</span>}>
          {tab === "format" && (
            <div className="stack">
              {groups.map((g) => (
                <div key={g.title}>
                  <div className="section-title">{g.title}</div>
                  <div className="formats">
                    {g.formats.map((f) => (
                      <button key={g.kind + f} className={cx("fmt", fmt === f && "on")}
                        disabled={sel.length > 0 && !sel.some((x) => compatible(x, f))}
                        onClick={() => patch({ format: f, video_codec: "auto" })}>
                        {f.toUpperCase()}
                        <small>{g.kind === "video" && f === "webp" ? "animated" : NOTE[f]}</small>
                      </button>
                    ))}
                  </div>
                </div>
              ))}
              {skipped > 0 && <div className="notice warn">{skipped} selected file{skipped > 1 ? "s" : ""} can't become {fmt.toUpperCase()} and will be skipped.</div>}
            </div>
          )}

          {tab === "encoding" && (
            <div className="stack">
              {isContainer && leadIsVideo && (
                <div className="field">
                  <label>Video codec</label>
                  <Segmented block value={spec.video_codec ?? "auto"} onChange={(c: VideoCodec) => patch({ video_codec: c })}
                    options={[{ value: "auto" as VideoCodec, label: "Auto" }, ...codecs.map((c) => ({ value: c as VideoCodec, label: CODEC_LABEL[c] }))]} />
                </div>
              )}
              {hasRate && (
                <div className="field">
                  <label>Rate control</label>
                  <Segmented block value={spec.rate_mode ?? "quality"} onChange={(m) => patch({ rate_mode: m, target_size_mb: m === "target_size" ? spec.target_size_mb ?? 25 : null })} options={[
                    { value: "quality", label: "Quality", icon: Sliders }, { value: "target_size", label: "Exact size", icon: Target },
                  ]} />
                </div>
              )}
              {spec.rate_mode === "target_size" && (
                <div className="field">
                  <label>Max size per file</label>
                  <div className="row">
                    <input className="input mono" type="number" min={0.05} step={0.5} value={spec.target_size_mb ?? 25}
                      onChange={(e) => patch({ target_size_mb: Math.max(0.05, Number(e.target.value) || 0.05) })} />
                    <span className="mono faint">MB</span>
                  </div>
                  {plan?.plan && <span className="hint">{plan.plan.video_kbps} kbps video · {plan.plan.audio_kbps} kbps audio · {plan.plan.quality.toLowerCase()} quality</span>}
                </div>
              )}
              {spec.rate_mode !== "target_size" && ((isContainer && spec.video_codec !== "prores") || LOSSY_IMAGE.includes(fmt) || (fmt === "webp" && leadIsVideo)) ? (
                <Slider label="Quality" min={0} max={100} value={spec.quality ?? 70} onChange={(q) => patch({ quality: q })}
                  scale={["Smaller", "Better"]} />
              ) : null}
              {AUDIO.includes(fmt) && !LOSSLESS_AUDIO.includes(fmt) && spec.rate_mode !== "target_size" && (
                <div className="field">
                  <label>Audio bitrate</label>
                  <Chips value={spec.audio_bitrate_kbps ?? null} onChange={(v) => patch({ audio_bitrate_kbps: v })} options={[
                    { value: null, label: "Auto" }, ...[96, 128, 192, 256, 320].map((k) => ({ value: k as number | null, label: `${k}k` })),
                  ]} />
                </div>
              )}
              {isContainer && leadIsVideo && (
                <>
                  <GpuToggle value={spec.hw_accel} onChange={(v) => patch({ hw_accel: v })} />
                  <Toggle checked={!!spec.strip_audio} onChange={(v) => patch({ strip_audio: v })} title="Remove audio" />
                </>
              )}
              {!hasRate && !(isContainer && leadIsVideo) && (
                <div className="empty"><span>{lead ? `${fmt.toUpperCase()} has no encoding options.` : "Select a file to see its encoding options."}</span></div>
              )}
            </div>
          )}

          {tab === "picture" && lead && (
            <div className="stack">
              {(fmt === "gif" || (fmt === "webp" && leadIsVideo)) && (
                <Slider label="Frame rate" min={5} max={30} value={spec.gif_fps ?? 15} onChange={(v) => patch({ gif_fps: v })} display={`${spec.gif_fps ?? 15} fps`} />
              )}
              {isContainer && leadIsVideo && (
                <div className="field">
                  <label>Frame rate</label>
                  <Chips value={spec.fps ?? null} onChange={(v) => patch({ fps: v })} options={[
                    { value: null, label: "Source" }, { value: 24, label: "24" }, { value: 30, label: "30" }, { value: 60, label: "60" },
                  ]} />
                </div>
              )}
              <div className="field">
                <label>Resize {plan?.width && <span className="end">{plan.width}×{plan.height}</span>}</label>
                <ResizePicker value={spec.resize} onChange={(r) => patch({ resize: r })} kind={lead.kind} srcW={lead.info.width} srcH={lead.info.height} />
              </div>
            </div>
          )}
          {plan?.error && <div className="notice err" style={{ marginTop: 14 }}>{plan.error}</div>}
        </Card>

        <div className="row">
          <SavePresetButton spec={spec} kind={lead?.kind ?? "video"} />
          <button className="btn primary lg grow" disabled={!ok.length} onClick={run}>
            <Repeat2 size={17} />
            {ok.length ? `Convert ${ok.length} file${ok.length > 1 ? "s" : ""} → ${fmt.toUpperCase()}` : "Select files to convert"}
          </button>
        </div>
      </div>
    </div>
  );
}
