import { AlertTriangle, ArrowRight, Gauge, Info, Loader2, Sliders, Target } from "lucide-react";
import { useMemo, useState } from "react";
import { api } from "../api";
import { FileList } from "../components/Files";
import { Card, Chips, Segmented, Slider, Tabs, Toggle, useTabs } from "../components/ui";
import { bytes, cx, duration } from "../format";
import { useStore } from "../store";
import type { Kind, ProcessSpec, Resize, VideoCodec, WorkFile } from "../types";
import { GpuToggle, ResizePicker, SavePresetButton, usePlan } from "./shared";

const TARGETS = [
  { mb: 8, label: "8 MB" },
  { mb: 10, label: "10 MB · Discord" },
  { mb: 25, label: "25 MB · Email" },
  { mb: 50, label: "50 MB · Nitro" },
  { mb: 100, label: "100 MB" },
  { mb: 500, label: "500 MB" },
];
const QUALITY_WORDS = ["Smallest", "Compact", "Balanced", "High", "Visually lossless"];
const qualityWord = (q: number) => QUALITY_WORDS[Math.min(4, Math.floor(q / 20.01))];
const BAND = { Low: 1, Fair: 2, Good: 3, Excellent: 4 } as const;
const WRITABLE: Record<string, string> = { png: "png", jpg: "jpg", jpeg: "jpg", webp: "webp", avif: "avif", gif: "gif", bmp: "bmp", tif: "tiff", tiff: "tiff", ico: "ico", heic: "jpg" };
/** "Original" keeps each image's own format (HEIC, which can't be written, becomes JPG). */
const sourceFormat = (f: WorkFile) => WRITABLE[f.name.split(".").pop()?.toLowerCase() ?? ""] ?? "webp";

export default function Compressor() {
  const { files, selected, set, toast } = useStore();
  const targets = files.filter((f) => selected.includes(f.id));
  const lead = targets.find((f) => f.kind === "video") ?? targets[0];

  const [mode, setMode] = useState<"target_size" | "quality">("target_size");
  const [mb, setMb] = useState(25);
  const [quality, setQuality] = useState(60);
  const [codec, setCodec] = useState<VideoCodec>("h264");
  const [videoFmt, setVideoFmt] = useState("mp4");
  const [imageFmt, setImageFmt] = useState("source");
  const [audioFmt, setAudioFmt] = useState("mp3");
  const [resize, setResize] = useState<Resize | null>(null);
  const [hw, setHw] = useState<boolean | null>(null);
  const [twoPass, setTwoPass] = useState(true);
  const [downscale, setDownscale] = useState(true);
  const [strip, setStrip] = useState(false);
  const [audioKbps, setAudioKbps] = useState<number | null>(null);

  const specFor = (kind: Kind, file?: WorkFile): ProcessSpec => {
    const image = imageFmt === "source" ? (file ? sourceFormat(file) : "webp") : imageFmt;
    const base: ProcessSpec = {
      format: kind === "video" ? videoFmt : kind === "image" ? image : audioFmt,
      rate_mode: mode, quality, resize: kind === "audio" ? null : resize,
      target_size_mb: mode === "target_size" ? mb : null,
    };
    if (kind === "video") {
      Object.assign(base, {
        video_codec: codec, // kept valid for the container by the container switch below
        hw_accel: hw, two_pass: twoPass, allow_downscale: downscale, strip_audio: strip, audio_bitrate_kbps: audioKbps,
      });
    }
    return base;
  };
  const leadSpec = useMemo(() => (lead ? specFor(lead.kind, lead) : null), [lead?.id, mode, mb, quality, codec, videoFmt, imageFmt, audioFmt, resize, hw, twoPass, downscale, strip, audioKbps]); // eslint-disable-line react-hooks/exhaustive-deps
  const { plan, loading } = usePlan(lead?.id, leadSpec);
  const kinds = new Set(targets.map((f) => f.kind));
  const { tab, setTab, tabs } = useTabs([
    { value: "target", label: "Target" },
    { value: "resize", label: "Resize", hidden: kinds.size > 0 && !kinds.has("video") && !kinds.has("image") },
    { value: "format", label: "Format" },
    { value: "engine", label: "Engine", hidden: !kinds.has("video") },
  ]);

  const run = async () => {
    const groups = new Map<string, WorkFile[]>(); // one request per distinct spec
    targets.forEach((f) => {
      const key = `${f.kind}:${specFor(f.kind, f).format}`;
      groups.set(key, [...(groups.get(key) ?? []), f]);
    });
    try {
      let n = 0;
      for (const fs of groups.values()) n += (await api.process(fs.map((f) => f.id), specFor(fs[0].kind, fs[0]), mode === "target_size" ? `≤ ${mb} MB` : `Quality ${quality}`)).length;
      toast({ tone: "info", title: `${n} compression job${n > 1 ? "s" : ""} queued` });
      set({ queueOpen: true });
    } catch (e) {
      toast({ tone: "err", title: "Couldn't start", body: (e as Error).message });
    }
  };

  const p = plan?.plan;
  const srcSize = lead?.info.size ?? 0;
  const outSize = mode === "target_size" ? Math.min(mb * 1e6, srcSize || mb * 1e6) : null;

  return (
    <div className="page cols">
      <div className="col">
        <FileList empty="Add videos, images or audio to compress." />
        {lead && (
          <Card title="Plan" sub={lead.name} end={loading && <Loader2 size={14} className="spin faint" />}>
            {plan?.error ? (
              <div className="notice err"><AlertTriangle size={15} /><span>{plan.error}</span></div>
            ) : (
              <div className="plan">
                <div className="stack-sm">
                  {outSize != null && (
                    <div>
                      <div className="size-compare">
                        <span className="from">{bytes(srcSize)}</span>
                        <ArrowRight size={18} className="faint" />
                        <span className="to">≤ {bytes(outSize)}</span>
                      </div>
                      <div className="size-bar"><i style={{ width: `${Math.min(100, (outSize / Math.max(srcSize, 1)) * 100)}%` }} /></div>
                      <div className="row between hint" style={{ marginTop: 6 }}>
                        <span>{srcSize > outSize ? `${Math.round((1 - outSize / srcSize) * 100)}% smaller` : "Already under target"}</span>
                        <span className="mono">{lead.kind !== "image" && duration(plan?.duration)}</span>
                      </div>
                    </div>
                  )}
                  {p && (
                    <>
                      <div className="row between">
                        <span className="label">Predicted quality</span>
                        <span className={cx("badge", p.quality === "Low" ? "err" : p.quality === "Fair" ? "warn" : "ok")}>{p.quality}</span>
                      </div>
                      <div className={`meter q${BAND[p.quality]}`}><i /><i /><i /><i /></div>
                    </>
                  )}
                  {!p && outSize == null && <span className="hint">Quality mode keeps the source resolution and picks the bitrate from the slider.</span>}
                </div>
                <dl className="kv">
                  {p && <><dt>Video</dt><dd>{p.video_kbps.toLocaleString()} kbps</dd></>}
                  {p && <><dt>Audio</dt><dd>{p.audio_kbps ? `${p.audio_kbps} kbps` : "none"}</dd></>}
                  {plan?.width && <><dt>Output</dt><dd>{plan.width}×{plan.height}{p ? ` · ${p.fps} fps` : ""}</dd></>}
                  {plan?.encoder && <><dt>Encoder</dt><dd>{plan.encoder}{/nvenc|amf|qsv|videotoolbox/.test(plan.encoder) ? " ⚡" : ""}</dd></>}
                  {p && <><dt>Bits / pixel</dt><dd>{p.bpp}</dd></>}
                </dl>
              </div>
            )}
            {!plan?.error && p?.notes[0] && (
              <div className="notice" style={{ marginTop: 10 }} title={p.notes.join("\n")}>
                <Info size={14} /><span className="ellipsis">{p.notes[0]}{p.notes.length > 1 ? ` (+${p.notes.length - 1} more)` : ""}</span>
              </div>
            )}
          </Card>
        )}
      </div>

      <div className="col">
        <Card fill tabs={<Tabs value={tab} onChange={setTab} tabs={tabs} />}>
          {tab === "target" && (
            <div className="stack">
              <Segmented block value={mode} onChange={setMode} options={[
                { value: "target_size", label: "Target size", icon: Target },
                { value: "quality", label: "Target quality", icon: Sliders },
              ]} />
              {mode === "target_size" ? (
                <>
                  <div className="field">
                    <label>Max output size</label>
                    <div className="num-big">
                      <input type="number" min={0.05} step={0.5} value={mb} onChange={(e) => setMb(Math.max(0.05, Number(e.target.value) || 0))} />
                      <span className="unit">MB</span>
                    </div>
                    <span className="hint">Guaranteed: the result is measured and re-encoded if it ever goes over.</span>
                  </div>
                  <Chips value={mb} onChange={setMb} options={TARGETS.map((t) => ({ value: t.mb, label: t.label }))} />
                </>
              ) : (
                <>
                  <Slider label="Perceptual quality" min={0} max={100} value={quality} onChange={setQuality}
                    display={`${quality} · ${qualityWord(quality)}`} scale={["Smaller file", "Better quality"]} />
                  {kinds.has("video") && (
                    <div className="field">
                      <label>Video codec</label>
                      <Segmented block value={codec} onChange={setCodec} options={[
                        { value: "h264", label: "H.264", disabled: videoFmt === "webm" }, { value: "hevc", label: "HEVC", disabled: videoFmt === "webm" },
                        { value: "av1", label: "AV1" }, { value: "vp9", label: "VP9", disabled: videoFmt === "mp4" },
                      ]} />
                      <span className="hint">HEVC ≈ 35% smaller than H.264, AV1 ≈ 50% smaller (slower, newer players).</span>
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {tab === "resize" && (
            <div className="field">
              <label>Output resolution {plan?.width && <span className="end">{plan.width}×{plan.height}</span>}</label>
              <ResizePicker value={resize} onChange={setResize} kind={lead?.kind} srcW={lead?.info.width} srcH={lead?.info.height} />
            </div>
          )}

          {tab === "format" && (
            <div className="stack">
              {(!kinds.size || kinds.has("video")) && (
                <div className="field">
                  <label>Video container</label>
                  <Segmented block value={videoFmt} onChange={(f) => {
                    setVideoFmt(f);
                    if (f === "webm" && (codec === "h264" || codec === "hevc")) setCodec("vp9");
                    if (f === "mp4" && codec === "vp9") setCodec("h264");
                  }} options={[
                    { value: "mp4", label: "MP4" }, { value: "webm", label: "WebM" }, { value: "mkv", label: "MKV" },
                  ]} />
                </div>
              )}
              {(!kinds.size || kinds.has("image")) && (
                <div className="field">
                  <label>Image format</label>
                  <Segmented block value={imageFmt} onChange={setImageFmt} options={[
                    { value: "source", label: "Original" }, { value: "webp", label: "WebP" }, { value: "avif", label: "AVIF" },
                    { value: "jpg", label: "JPG" }, { value: "png", label: "PNG" }, { value: "gif", label: "GIF" },
                  ]} />
                </div>
              )}
              {(!kinds.size || kinds.has("audio")) && (
                <div className="field">
                  <label>Audio format</label>
                  <Segmented block value={audioFmt} onChange={setAudioFmt} options={[
                    { value: "mp3", label: "MP3" }, { value: "aac", label: "AAC" }, { value: "opus", label: "Opus" }, { value: "ogg", label: "OGG" },
                  ]} />
                </div>
              )}
            </div>
          )}

          {tab === "engine" && (
            <div className="stack">
              <GpuToggle value={hw} onChange={setHw} />
              {mode === "target_size" && (
                <>
                  <Toggle checked={twoPass} onChange={setTwoPass} title="Two-pass encoding" sub="Most accurate size on CPU encoders" />
                  <Toggle checked={downscale} onChange={setDownscale} title="Smart downscale" sub="Lower resolution when the budget is too thin" />
                </>
              )}
              <Toggle checked={strip} onChange={setStrip} title="Remove audio" sub="Spend every bit on the picture" />
              {!strip && (
                <div className="field">
                  <label>Audio bitrate</label>
                  <Chips value={audioKbps} onChange={setAudioKbps} options={[
                    { value: null, label: "Auto" }, { value: 64, label: "64k" }, { value: 96, label: "96k" }, { value: 128, label: "128k" }, { value: 192, label: "192k" },
                  ]} />
                </div>
              )}
            </div>
          )}
        </Card>

        <div className="row">
          {lead && <SavePresetButton spec={specFor(lead.kind, lead)} kind={lead.kind} />}
          <button className="btn primary lg grow" disabled={!targets.length || !!plan?.error} onClick={run}>
            <Gauge size={17} />
            {targets.length ? `Compress ${targets.length} file${targets.length > 1 ? "s" : ""}` : "Select files to compress"}
          </button>
        </div>
      </div>
    </div>
  );
}
