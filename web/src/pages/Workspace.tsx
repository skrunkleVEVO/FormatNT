import {
  AudioLines, Clapperboard, Download, FileImage, Gauge, ImageDown, type LucideIcon, MessageCircle, PenTool,
  Repeat, Scissors, Smartphone, Sparkles, Disc3, AppWindow,
} from "lucide-react";
import { api } from "../api";
import { DropZone, FileList } from "../components/Files";
import { Card, Paged } from "../components/ui";
import { bytes } from "../format";
import { useStore } from "../store";
import type { Kind, ProcessSpec } from "../types";

interface Suggestion {
  icon: LucideIcon;
  title: string;
  desc: string;
  run: (ids: string[]) => void;
}

export default function Workspace() {
  const { files, selected, jobs, go, set, toast, system } = useStore();
  const sel = files.filter((f) => selected.includes(f.id));
  const focus = sel.length ? sel : files.slice(-1);
  const kinds = new Set<Kind>(focus.map((f) => f.kind));

  const quick = (spec: ProcessSpec, label: string) => async (ids: string[]) => {
    try {
      const made = await api.process(ids, spec, label);
      toast({ tone: "info", title: `${label} · ${made.length} job${made.length > 1 ? "s" : ""} queued` });
      set({ queueOpen: true });
    } catch (e) {
      toast({ tone: "err", title: label, body: (e as Error).message });
    }
  };
  const openWith = (page: "compressor" | "editor" | "converter", preset?: string) => (ids: string[]) => {
    if (page === "editor") set({ editorFile: ids[0] });
    if (preset) set({ pendingPreset: preset });
    go(page);
  };

  const suggestions: Suggestion[] = [];
  if (kinds.has("video")) {
    suggestions.push(
      { icon: MessageCircle, title: "Fit for Discord", desc: "Exactly under 10 MB, quality-aware", run: quick({ format: "mp4", rate_mode: "target_size", target_size_mb: 10, suffix: "_discord" }, "Discord 10 MB") },
      { icon: Gauge, title: "Compress to a size…", desc: "Pick any target, see the plan live", run: openWith("compressor") },
      { icon: Scissors, title: "Trim & crop", desc: "Visual editor with scrubber", run: openWith("editor") },
      { icon: Smartphone, title: "Make a vertical short", desc: "9:16 · 1080×1920 · 30 fps", run: quick({ format: "mp4", quality: 72, resize: { width: 1080, height: 1920, fit: "cover", upscale: true }, fps: 30, suffix: "_short" }, "Social Short") },
      { icon: Repeat, title: "Convert to GIF", desc: "Palette-optimised, 480px, 15 fps", run: quick({ format: "gif", gif_fps: 15, resize: { width: 480 } }, "GIF") },
      { icon: AudioLines, title: "Extract audio", desc: "MP3 · 192 kbps", run: quick({ format: "mp3", audio_bitrate_kbps: 192 }, "Extract audio") },
    );
  }
  if (kinds.has("audio")) {
    suggestions.push(
      { icon: AudioLines, title: "Convert to MP3", desc: "256 kbps, tags preserved", run: quick({ format: "mp3", audio_bitrate_kbps: 256 }, "MP3") },
      { icon: Disc3, title: "Lossless FLAC", desc: "Archive-grade, bit-perfect", run: quick({ format: "flac" }, "FLAC") },
      { icon: Scissors, title: "Trim audio", desc: "Cut a clip or ringtone", run: openWith("editor") },
    );
  }
  if (kinds.has("image")) {
    suggestions.push(
      { icon: ImageDown, title: "Optimise for web", desc: "WebP, max 1920px", run: quick({ format: "webp", quality: 67, resize: { width: 1920, height: 1920, fit: "max" } }, "Web image") },
      { icon: FileImage, title: "Shrink under 1 MB", desc: "Best JPG quality that fits", run: quick({ format: "jpg", rate_mode: "target_size", target_size_mb: 1 }, "Under 1 MB") },
      { icon: PenTool, title: "Vectorize to SVG", desc: "Trace to real vector paths", run: quick({ format: "svg" }, "SVG trace") },
      { icon: AppWindow, title: "Make an icon", desc: "Multi-size ICO, 16-256px", run: quick({ format: "ico" }, "ICO") },
    );
  }

  const done = Object.values(jobs).filter((j) => j.status === "done");
  const outBytes = done.reduce((a, j) => a + j.outputs.reduce((b, o) => b + o.size, 0), 0);
  return (
    <div className="page cols">
      <div className="col">
        <DropZone />
        <FileList empty="Your workspace is empty. Dropped files stay here for 7 days." />
      </div>
      <div className="col">
        <Card fill title="Suggested" sub={focus.length === 1 ? focus[0].name : focus.length ? `${focus.length} selected files` : undefined}>
          <Paged items={suggestions} rowH={62} minCol={210} gap={8} noun="actions"
            empty={<div className="empty"><Sparkles size={26} /><span>Add or select a file to see what you can do with it.</span></div>}
            render={(s) => (
              <button key={s.title} className="action-card" onClick={() => s.run(focus.map((f) => f.id))}>
                <span className="ico"><s.icon size={17} /></span>
                <div style={{ minWidth: 0 }}>
                  <b>{s.title}</b>
                  <span>{s.desc}</span>
                </div>
              </button>
            )} />
        </Card>
        <div className="stats">
          <div className="stat"><div className="k">Files</div><div className="v">{files.length}</div></div>
          <div className="stat"><div className="k">Exports</div><div className="v">{done.length}</div></div>
          <div className="stat"><div className="k">Written</div><div className="v">{bytes(outBytes)}</div></div>
        </div>
        <div className="card card-pad stack-sm">
          <div className="row">
            <button className="btn grow" onClick={() => go("downloader")}><Download size={15} />Download from a link</button>
            <button className="btn grow" onClick={() => go("converter")}><Clapperboard size={15} />Browse presets</button>
          </div>
          <p className="hint ellipsis" style={{ margin: 0 }} title={system?.output_dir}>Output folder: <span className="mono">{system?.output_dir}</span></p>
        </div>
      </div>
    </div>
  );
}
