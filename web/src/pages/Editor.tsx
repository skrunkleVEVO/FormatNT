import {
  Camera, FlipHorizontal2, FlipVertical2, Pause, Play, RotateCcw, RotateCw, Scissors, SkipBack, SkipForward, Undo2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { api } from "../api";
import { FileList } from "../components/Files";
import { Card, Chips, Segmented, Slider, Tabs, Toggle, useSize, useTabs } from "../components/ui";
import { cx, parseTimecode, timecode } from "../format";
import { useStore } from "../store";
import type { Crop, ProcessSpec, WorkFile } from "../types";

type Rect = { x: number; y: number; w: number; h: number };
const ASPECTS: { value: string | null; label: string }[] = [
  { value: null, label: "Off" }, { value: "free", label: "Free" }, { value: "1:1", label: "1:1 Square" },
  { value: "9:16", label: "9:16 Reel" }, { value: "16:9", label: "16:9 Wide" }, { value: "4:5", label: "4:5 Post" }, { value: "4:3", label: "4:3" },
];
const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];
const ratioOf = (a: string) => { const [x, y] = a.split(":").map(Number); return x / y; };
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

export default function Editor() {
  const { files, editorFile, set } = useStore();
  const file = files.find((f) => f.id === editorFile) ?? [...files].reverse().find((f) => f.kind === "video") ?? files[0];

  return (
    <div className="page cols editor">
      {file ? <EditorBody key={file.id} file={file} /> : (
        <>
          <div className="col">
            <div className="card fill">
              <div className="empty grow">
                <Scissors size={34} />
                <b>Nothing to edit yet</b>
                <span>Drop a video, audio file or image anywhere to open it here.</span>
              </div>
            </div>
          </div>
          <div className="col"><FileList single value={null} onPick={(id) => set({ editorFile: id })} /></div>
        </>
      )}
    </div>
  );
}

function EditorBody({ file }: { file: WorkFile }) {
  const { set, toast, files } = useStore();
  const info = file.info;
  const isImage = file.kind === "image";
  const isAudio = file.kind === "audio";
  const dur = info.duration || 0;
  const W = info.width || 16;
  const H = info.height || 9;

  const media = useRef<HTMLVideoElement & HTMLAudioElement>(null);
  const [stageRef, stage] = useSize<HTMLDivElement>();
  const fit = Math.min(stage.w / W, stage.h / H) || 0; // largest box with the source's aspect that fits the stage
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [fallback, setFallback] = useState(false); // browser can't decode (e.g. MKV/AVI codecs) -> server frames
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(dur);
  const [aspect, setAspect] = useState<string | null>(null);
  const [crop, setCrop] = useState<Rect | null>(null);
  const [rotate, setRotate] = useState<0 | 90 | 180 | 270>(0);
  const [flipH, setFlipH] = useState(false);
  const [flipV, setFlipV] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [mute, setMute] = useState(false);
  const [format, setFormat] = useState(isImage ? "png" : isAudio ? "mp3" : "mp4");
  const [quality, setQuality] = useState(72);

  // ---- playback ------------------------------------------------------- //
  // A <video> can only do one seek at a time. Setting currentTime on every pointer move while scrubbing queues seeks
  // faster than the decoder finishes them, so the picture lagged far behind the playhead or froze. Seeks are
  // coalesced instead: while one is in flight only the latest target is kept, and it is applied on "seeked".
  const pendingSeek = useRef<number | null>(null);
  const scrubbing = useRef(false);
  const resumeAfterScrub = useRef(false);
  const seek = useCallback((v: number) => {
    const c = clamp(v, 0, dur);
    setT(c);
    const m = media.current;
    if (!m || fallback) return;
    if (m.seeking) pendingSeek.current = c;
    else m.currentTime = c;
  }, [dur, fallback]);

  useEffect(() => {
    const m = media.current;
    if (!m) return;
    const onSeeked = () => {
      const next = pendingSeek.current;
      pendingSeek.current = null;
      if (next != null && Math.abs(next - m.currentTime) > 1e-3) m.currentTime = next;
    };
    m.addEventListener("seeked", onSeeked);
    return () => m.removeEventListener("seeked", onSeeked);
  }, [fallback]);

  const scrub = useCallback((on: boolean) => {
    const m = media.current;
    scrubbing.current = on;
    if (!m || fallback) return;
    if (on) { resumeAfterScrub.current = !m.paused; if (!m.paused) m.pause(); }
    else if (resumeAfterScrub.current) { resumeAfterScrub.current = false; void m.play(); }
  }, [fallback]);

  useEffect(() => {
    const m = media.current;
    if (!m) return;
    m.playbackRate = speed;
    let raf = 0;
    const tick = () => {
      // while a seek is in flight currentTime still holds the old position; don't let it yank the playhead back
      if (!scrubbing.current && !m.seeking && pendingSeek.current == null) setT(m.currentTime);
      if (m.currentTime >= end - 0.03) { m.pause(); m.currentTime = start; setT(start); }
      raf = requestAnimationFrame(tick);
    };
    const onPlay = () => { setPlaying(true); cancelAnimationFrame(raf); raf = requestAnimationFrame(tick); };
    const onPause = () => { setPlaying(false); cancelAnimationFrame(raf); };
    m.addEventListener("play", onPlay);
    m.addEventListener("pause", onPause);
    if (!m.paused) onPlay();
    return () => { m.removeEventListener("play", onPlay); m.removeEventListener("pause", onPause); cancelAnimationFrame(raf); };
  }, [speed, start, end]);

  const toggle = () => {
    const m = media.current;
    if (!m || fallback) return;
    if (m.paused) { if (m.currentTime < start || m.currentTime >= end - 0.05) m.currentTime = start; m.play(); } else m.pause();
  };

  const step = 1 / (info.fps || 30);
  useEffect(() => {
    if (isImage) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea, select") || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === " ") { e.preventDefault(); toggle(); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); seek(t - (e.shiftKey ? 1 : step)); }
      else if (e.key === "ArrowRight") { e.preventDefault(); seek(t + (e.shiftKey ? 1 : step)); }
      else if (e.key.toLowerCase() === "i") setStart(clamp(t, 0, end - 0.1));
      else if (e.key.toLowerCase() === "o") setEnd(clamp(t, start + 0.1, dur));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // ---- crop ----------------------------------------------------------- //
  const pickAspect = (a: string | null) => {
    setAspect(a);
    if (!a) return setCrop(null);
    if (a === "free") return setCrop(crop ?? { x: 0.1, y: 0.1, w: 0.8, h: 0.8 });
    const r = ratioOf(a);
    // fractional w/h such that (w*W)/(h*H) = r, as large as fits, centred
    let w = 1, h = (W / H) / r;
    if (h > 1) { h = 1; w = r * H / W; }
    setCrop({ x: (1 - w) / 2, y: (1 - h) / 2, w, h });
  };

  // ---- export --------------------------------------------------------- //
  const trimmed = !isImage && (start > 0.01 || end < dur - 0.01);
  const spec: ProcessSpec = {
    format, quality, suffix: "_edit",
    trim: trimmed ? { start, end: end < dur - 0.01 ? end : null } : null,
    crop: crop ? ({ x: crop.x, y: crop.y, w: crop.w, h: crop.h } as Crop) : null,
    rotate, flip_h: flipH, flip_v: flipV, speed, strip_audio: mute,
  };
  const exportIt = async () => {
    try {
      await api.process([file.id], spec, "Editor export");
      toast({ tone: "info", title: "Export queued", body: `${file.name} → ${format.toUpperCase()}` });
      set({ queueOpen: true });
    } catch (e) {
      toast({ tone: "err", title: "Export failed to start", body: (e as Error).message });
    }
  };
  const grab = async () => {
    await api.frame(file.id, t, "png");
    toast({ tone: "info", title: `Grabbing frame @ ${timecode(t)}` });
  };
  const reset = () => {
    setStart(0); setEnd(dur); pickAspect(null); setRotate(0); setFlipH(false); setFlipV(false); setSpeed(1); setMute(false);
  };

  const formats = isImage ? ["png", "jpg", "webp", "avif"] : isAudio ? ["mp3", "m4a", "opus", "wav", "flac"] : ["mp4", "webm", "mov", "gif", "mp3"];
  const outDims = useMemo(() => {
    if (isAudio) return null;
    let w = crop ? Math.round(crop.w * W) : W;
    let h = crop ? Math.round(crop.h * H) : H;
    if (rotate % 180) [w, h] = [h, w];
    return `${w - (w % 2)}×${h - (h % 2)}`;
  }, [crop, rotate, W, H, isAudio]);

  const { tab, setTab, tabs } = useTabs([
    { value: "trim", label: "Trim & speed", hidden: isImage },
    { value: "frame", label: "Crop & frame", hidden: isAudio },
    { value: "export", label: "Export" },
  ]);

  const previewTransform = !crop ? `rotate(${rotate}deg) scale(${flipH ? -1 : 1}, ${flipV ? -1 : 1})${rotate % 180 ? ` scale(${Math.min(W / H, H / W)})` : ""}` : undefined;

  return (
    <>
      <div className="col">
        <div className="stage" ref={stageRef}>
          {isAudio ? (
            <div style={{ padding: 40, width: "100%" }}>
              <audio ref={media} src={api.rawUrl(file.id)} preload="metadata" style={{ width: "100%" }} controls={false} />
              <div className="empty" style={{ padding: 30 }}><b>{file.name}</b><span className="mono">{timecode(t)} / {timecode(dur)}</span></div>
            </div>
          ) : (
            <div className="stage-media" style={{ width: W * fit, height: H * fit, transform: previewTransform, transition: "transform .3s var(--ease)" }}>
              {isImage ? (
                <img src={api.rawUrl(file.id)} alt="" draggable={false} />
              ) : fallback ? (
                <img src={api.thumbUrl(file.id, Math.round(t * 4) / 4, 1280)} alt="" draggable={false} />
              ) : (
                <video ref={media} src={api.rawUrl(file.id)} preload="auto" playsInline muted={mute}
                  onError={() => setFallback(true)} onClick={toggle} />
              )}
              {crop && <CropBox rect={crop} onChange={setCrop} ratio={aspect && aspect !== "free" ? ratioOf(aspect) * H / W : null} W={W} H={H} />}
            </div>
          )}
        </div>

        {!isImage && (
          <>
            <div className="transport">
              <button className="icon-btn" title="To in-point" onClick={() => seek(start)}><SkipBack size={16} /></button>
              <button className="btn sm primary" style={{ width: 40 }} onClick={toggle} disabled={fallback} title="Play / pause (Space)">
                {playing ? <Pause size={15} /> : <Play size={15} />}
              </button>
              <button className="icon-btn" title="To out-point" onClick={() => seek(end)}><SkipForward size={16} /></button>
              <span className="time">{timecode(t)} <span className="faint">/ {timecode(dur)}</span></span>
              {fallback && <span className="badge warn" title="This format can't play in the preview, so it shows still frames">frame preview</span>}
              <span className="grow" />
              {file.kind === "video" && <button className="icon-btn" onClick={grab} title="Save the current frame as PNG"><Camera size={16} /></button>}
              <button className="btn sm" onClick={() => setStart(clamp(t, 0, end - 0.1))} title="Set the in-point here (I)">In <span className="kbd">I</span></button>
              <button className="btn sm" onClick={() => setEnd(clamp(t, start + 0.1, dur))} title="Set the out-point here (O)">Out <span className="kbd">O</span></button>
            </div>
            <Timeline file={file} dur={dur} t={t} start={start} end={end} onSeek={seek} onScrub={scrub} onStart={setStart} onEnd={setEnd} />
          </>
        )}
      </div>

      <div className="col">
        <div className="field">
          <label>Source</label>
          <select className="select" value={file.id} onChange={(e) => set({ editorFile: e.target.value })}>
            {files.map((f) => <option key={f.id} value={f.id}>{f.kind} · {f.name}</option>)}
          </select>
        </div>
        <Card fill tabs={<Tabs value={tab} onChange={setTab} tabs={tabs} />}>
          {tab === "trim" && (
            <div className="stack">
              <div className="tc-inputs">
                <TimeInput label="Start" value={start} onCommit={(v) => setStart(clamp(v, 0, end - 0.1))} />
                <TimeInput label="End" value={end} onCommit={(v) => setEnd(clamp(v, start + 0.1, dur))} />
                <button className="icon-btn" title="Reset trim" onClick={() => { setStart(0); setEnd(dur); }}><Undo2 size={15} /></button>
              </div>
              <div className="field">
                <label>Speed <span className="end">{speed}×</span></label>
                <Chips value={speed} onChange={setSpeed} options={SPEEDS.map((s) => ({ value: s, label: `${s}×` }))} />
              </div>
              <span className="hint">Output length <span className="mono">{timecode((end - start) / speed)}</span> · drag the timeline handles or press I / O.</span>
            </div>
          )}
          {tab === "frame" && (
            <div className="stack">
              <div className="field">
                <label>Crop {outDims && <span className="end">{outDims}</span>}</label>
                <Chips value={aspect} onChange={pickAspect} options={ASPECTS} />
              </div>
              <div className="tool-grid">
                <button className="tool" onClick={() => setRotate(((rotate + 270) % 360) as 0)}><RotateCcw size={17} />Rotate L</button>
                <button className="tool" onClick={() => setRotate(((rotate + 90) % 360) as 0)}><RotateCw size={17} />Rotate R</button>
                <button className={cx("tool", flipH && "on")} onClick={() => setFlipH(!flipH)}><FlipHorizontal2 size={17} />Flip H</button>
                <button className={cx("tool", flipV && "on")} onClick={() => setFlipV(!flipV)}><FlipVertical2 size={17} />Flip V</button>
              </div>
              {rotate !== 0 && <span className="hint">Rotation {rotate}° is previewed live and applied on export.</span>}
            </div>
          )}
          {tab === "export" && (
            <div className="stack">
              <div className="field">
                <label>Format</label>
                <Segmented block value={format} onChange={setFormat} options={formats.map((f) => ({ value: f, label: f.toUpperCase() }))} />
              </div>
              {!["wav", "flac", "png"].includes(format) && (
                <Slider label="Quality" min={0} max={100} value={quality} onChange={setQuality} scale={["Smaller", "Better"]} />
              )}
              {file.kind === "video" && <Toggle checked={mute} onChange={setMute} title="Strip audio" sub="Export the picture only" />}
            </div>
          )}
        </Card>
        <div className="row">
          <button className="btn" onClick={reset} title="Undo every edit"><Undo2 size={15} />Reset</button>
          <button className="btn primary lg grow" onClick={exportIt}><Scissors size={16} />Export {format.toUpperCase()}</button>
        </div>
      </div>
    </>
  );
}

function TimeInput({ label, value, onCommit }: { label: string; value: number; onCommit: (v: number) => void }) {
  const [text, setText] = useState(timecode(value));
  useEffect(() => setText(timecode(value)), [value]);
  const commit = () => {
    const v = parseTimecode(text);
    if (v == null) setText(timecode(value));
    else onCommit(v);
  };
  return (
    <div className="field">
      <label>{label}</label>
      <input className="input mono" value={text} onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => e.key === "Enter" && commit()} />
    </div>
  );
}

/** A tick spacing that gives roughly 6-10 labelled ticks across `dur`. */
function tickStep(dur: number) {
  const steps = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
  return steps.find((s) => dur / s <= 10) ?? 3600;
}
const shortTime = (s: number, step: number) => {
  const m = Math.floor(s / 60), r = s - m * 60;
  const sec = step < 1 ? r.toFixed(step < 0.5 ? 2 : 1).padStart(step < 0.5 ? 5 : 4, "0") : String(Math.round(r)).padStart(2, "0");
  return `${m}:${sec}`;
};

function Timeline({ file, dur, t, start, end, onSeek, onScrub, onStart, onEnd }: {
  file: WorkFile; dur: number; t: number; start: number; end: number;
  onSeek: (v: number) => void; onScrub: (on: boolean) => void; onStart: (v: number) => void; onEnd: (v: number) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const drag = useRef<"start" | "end" | "head" | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const frames = 12;
  const pos = (v: number) => `${(dur ? v / dur : 0) * 100}%`;
  const timeAt = (clientX: number) => {
    const r = ref.current!.getBoundingClientRect();
    return clamp((clientX - r.left) / r.width, 0, 1) * dur;
  };
  const move = (e: RPointerEvent) => {
    const v = timeAt(e.clientX);
    setHover(v);
    if (!drag.current) return;
    if (drag.current === "start") { const s = clamp(v, 0, end - 0.1); onStart(s); onSeek(s); }
    else if (drag.current === "end") { const s = clamp(v, start + 0.1, dur); onEnd(s); onSeek(s); }
    else onSeek(v);
  };
  const stop = () => {
    if (!drag.current) return;
    drag.current = null;
    setDragging(false);
    onScrub(false);
  };
  const step = tickStep(dur);
  const ticks = dur > 0 ? Array.from({ length: Math.floor(dur / step) + 1 }, (_, i) => i * step) : [];
  // the tooltip frame: snap to ~1/120 of the clip so hovering doesn't ask the server for a new frame every pixel
  const thumbT = hover == null ? 0 : Math.min(dur, Math.round(hover / (dur / 120 || 1)) * (dur / 120 || 1));
  const shown = dragging ? t : hover;
  return (
    <div className="timeline-wrap">
    {shown != null && dur > 0 && (
      <div className="tl-tip" style={{ left: `clamp(48px, ${pos(shown)}, calc(100% - 48px))` }}>
        {file.kind === "video" && !dragging && <img src={api.thumbUrl(file.id, thumbT, 160)} alt="" draggable={false} />}
        <span>{timecode(shown)}</span>
      </div>
    )}
    <div className={cx("timeline", dragging && "dragging")} ref={ref}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        ref.current!.setPointerCapture(e.pointerId);
        const which = (e.target as HTMLElement).dataset.handle as "start" | "end" | undefined;
        drag.current = which ?? "head";
        setDragging(true);
        onScrub(true);
        if (!which) onSeek(timeAt(e.clientX));
      }}
      onPointerMove={move}
      onPointerUp={stop}
      onPointerCancel={stop}
      onLostPointerCapture={stop}
      onPointerLeave={() => !drag.current && setHover(null)}>
      {file.kind === "video" && (
        <div className="filmstrip">
          {Array.from({ length: frames }, (_, i) => (
            <div key={i} style={{ backgroundImage: `url(${api.thumbUrl(file.id, ((i + 0.5) / frames) * dur, 160)})` }} />
          ))}
        </div>
      )}
      {file.kind === "audio" && (
        <div className="filmstrip" style={{ alignItems: "center", gap: 2, padding: "0 4px", opacity: 0.5 }}>
          {Array.from({ length: 90 }, (_, i) => (
            <span key={i} style={{ flex: 1, height: `${20 + 70 * Math.abs(Math.sin(i * 1.7) * Math.cos(i * 0.31))}%`, background: "var(--text-3)", borderRadius: 2 }} />
          ))}
        </div>
      )}
      <div className="tl-out" style={{ left: 0, width: pos(start) }} />
      <div className="tl-out" style={{ left: pos(end), right: 0 }} />
      <div className="tl-range" style={{ left: pos(start), width: `calc(${pos(end)} - ${pos(start)})` }} />
      <div className="tl-handle" data-handle="start" style={{ left: pos(start) }} title="In-point (I)" />
      <div className="tl-handle" data-handle="end" style={{ left: pos(end) }} title="Out-point (O)" />
      {hover != null && !dragging && <div className="tl-hover" style={{ left: pos(hover) }} />}
      <div className="tl-head" style={{ left: pos(t) }} />
    </div>
    <div className="tl-ruler">
      {ticks.map((s) => (
        <span key={s} style={{ left: pos(s) }} className={cx(s === 0 && "first", s > dur - step * 0.6 && s > 0 && "last")}>{shortTime(s, step)}</span>
      ))}
    </div>
    </div>
  );
}

/** Draggable / resizable crop rectangle in fractional (0-1) coords. `ratio` is the lock in fractional units (w/h). */
function CropBox({ rect, onChange, ratio, W, H }: { rect: Rect; onChange: (r: Rect) => void; ratio: number | null; W: number; H: number }) {
  const start = useRef<{ mode: string; x: number; y: number; r: Rect; box: DOMRect } | null>(null);

  const down = (mode: string) => (e: RPointerEvent) => {
    e.stopPropagation();
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
    const box = (e.currentTarget as HTMLElement).closest(".stage-media")!.getBoundingClientRect();
    start.current = { mode, x: e.clientX, y: e.clientY, r: rect, box };
  };
  const move = (e: RPointerEvent) => {
    const s = start.current;
    if (!s) return;
    const dx = (e.clientX - s.x) / s.box.width;
    const dy = (e.clientY - s.y) / s.box.height;
    const r = { ...s.r };
    if (s.mode === "move") {
      r.x = clamp(s.r.x + dx, 0, 1 - r.w);
      r.y = clamp(s.r.y + dy, 0, 1 - r.h);
    } else {
      // anchor the opposite corner
      const left = s.mode.includes("w"), top = s.mode.includes("n");
      const ax = left ? s.r.x + s.r.w : s.r.x;
      const ay = top ? s.r.y + s.r.h : s.r.y;
      let w = clamp(left ? s.r.w - dx : s.r.w + dx, 0.05, left ? ax : 1 - ax);
      let h = clamp(top ? s.r.h - dy : s.r.h + dy, 0.05, top ? ay : 1 - ay);
      if (ratio) {
        h = w / ratio;
        const maxH = top ? ay : 1 - ay;
        if (h > maxH) { h = maxH; w = h * ratio; }
      }
      r.w = w; r.h = h;
      r.x = left ? ax - w : ax;
      r.y = top ? ay - h : ay;
    }
    onChange(r);
  };
  const up = () => (start.current = null);
  return (
    <>
    <div className="crop-shade">
      <i style={{ left: 0, top: 0, right: 0, height: `${rect.y * 100}%` }} />
      <i style={{ left: 0, bottom: 0, right: 0, height: `${(1 - rect.y - rect.h) * 100}%` }} />
      <i style={{ left: 0, top: `${rect.y * 100}%`, width: `${rect.x * 100}%`, height: `${rect.h * 100}%` }} />
      <i style={{ right: 0, top: `${rect.y * 100}%`, width: `${(1 - rect.x - rect.w) * 100}%`, height: `${rect.h * 100}%` }} />
    </div>
    <div className="crop-box" onPointerDown={down("move")} onPointerMove={move} onPointerUp={up}
      style={{ left: `${rect.x * 100}%`, top: `${rect.y * 100}%`, width: `${rect.w * 100}%`, height: `${rect.h * 100}%` }}>
      <span className="dims">{Math.round(rect.w * W)}×{Math.round(rect.h * H)}</span>
      {["nw", "ne", "sw", "se"].map((c) => (
        <span key={c} className={`h ${c}`} onPointerDown={down(c)} onPointerMove={move} onPointerUp={up} />
      ))}
    </div>
    </>
  );
}
