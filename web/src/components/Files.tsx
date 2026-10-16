import { AudioLines, Film, Image as ImageIcon, Link2, Loader2, Trash2, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { bytes, cx, duration, modKey } from "../format";
import { useStore } from "../store";
import type { Kind, WorkFile } from "../types";
import { Check, FileThumb, Kbd, Progress } from "./ui";

export const URL_RE = /^https?:\/\/\S+$/i;

/** Hidden <input type=file>, opened from anywhere via `openFilePicker()` (also bound to Ctrl+U). */
let pickerInput: HTMLInputElement | null = null;
export const openFilePicker = () => pickerInput?.click();

export function FilePickerInput() {
  const addFiles = useStore((s) => s.addFiles);
  return (
    <input
      ref={(el) => { pickerInput = el; }}
      type="file" multiple hidden
      accept="video/*,audio/*,image/*,.mkv,.flac,.opus,.avif,.ico"
      onChange={(e) => {
        addFiles(Array.from(e.target.files ?? []));
        e.target.value = "";
      }}
    />
  );
}

/** Drop handling shared by the zone and the window-wide overlay: files upload, text/URLs go to the downloader. */
export function useDropHandler() {
  const { addFiles, go, set } = useStore();
  return (dt: DataTransfer) => {
    const files = Array.from(dt.files);
    if (files.length) return addFiles(files);
    const text = (dt.getData("text/uri-list") || dt.getData("text/plain")).trim().split("\n")[0];
    if (URL_RE.test(text)) {
      set({ pendingUrl: text });
      go("downloader");
    }
  };
}

export function DropZone({ compact, accept }: { compact?: boolean; accept?: Kind[] }) {
  const [over, setOver] = useState(false);
  const onDrop = useDropHandler();
  const depth = useRef(0);
  const what = accept ? accept.map((k) => k).join(", ") : "videos, audio, images or a link";
  return (
    <div
      className={cx("drop", compact && "compact", over && "over")}
      onClick={openFilePicker}
      onDragEnter={(e) => { e.preventDefault(); e.stopPropagation(); depth.current++; setOver(true); }}
      onDragLeave={(e) => { e.stopPropagation(); if (--depth.current <= 0) setOver(false); }}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        e.stopPropagation();
        depth.current = 0;
        setOver(false);
        onDrop(e.dataTransfer);
      }}
    >
      <div className="drop-orb"><Upload size={compact ? 18 : 28} /></div>
      {compact ? (
        <>
          <div>
            <h2>Drop {what}</h2>
            <p className="hint">or click to browse · <Kbd>{modKey} U</Kbd></p>
          </div>
          <span />
        </>
      ) : (
        <>
          <div>
            <h2>{over ? "Release to add" : "Drop files or paste a link"}</h2>
            <p>formatnt detects what you give it and suggests what to do next.</p>
          </div>
          <div className="drop-types">
            <span><Film size={13} /> Video</span>
            <span><AudioLines size={13} /> Audio</span>
            <span><ImageIcon size={13} /> Image</span>
            <span><Link2 size={13} /> URL · <Kbd>{modKey} V</Kbd></span>
          </div>
        </>
      )}
    </div>
  );
}

/** Window-wide drag target so files can be dropped on any page. */
export function GlobalDrop() {
  const [over, setOver] = useState(false);
  const onDrop = useDropHandler();
  useEffect(() => {
    let depth = 0;
    const isExternal = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).some((t) => t === "Files" || t === "text/uri-list");
    const enter = (e: DragEvent) => { if (isExternal(e)) { depth++; setOver(true); } };
    const leave = () => { if (--depth <= 0) { depth = 0; setOver(false); } };
    const overFn = (e: DragEvent) => { if (isExternal(e)) e.preventDefault(); };
    const drop = (e: DragEvent) => {
      depth = 0;
      setOver(false);
      if (e.defaultPrevented || !e.dataTransfer) return;
      e.preventDefault();
      onDrop(e.dataTransfer);
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragleave", leave);
    window.addEventListener("dragover", overFn);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("dragover", overFn);
      window.removeEventListener("drop", drop);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!over) return null;
  return (
    <div className="global-drop">
      <div className="frame">
        <div className="drop-orb" style={{ margin: "0 auto" }}><Upload size={28} /></div>
        <h2>Drop to add to workspace</h2>
        <p className="muted">Files upload instantly · links open in the Downloader</p>
      </div>
    </div>
  );
}

export function fileMeta(f: WorkFile): string[] {
  const i = f.info;
  const m = [bytes(i.size)];
  if (f.kind !== "audio" && i.width) m.push(`${i.width}×${i.height}`);
  if (f.kind !== "image") m.push(duration(i.duration));
  if (i.video_codec && f.kind === "video") m.push(i.video_codec);
  else if (i.audio_codec) m.push(i.audio_codec);
  return m;
}

/** Workspace file list with multi-select. `kinds` filters what's shown; `single` = radio behaviour. */
export function FileList({ kinds, single, value, onPick, empty }: {
  kinds?: Kind[]; single?: boolean; value?: string | null; onPick?: (id: string) => void; empty?: string;
}) {
  const { files, selected, toggleSelect, selectAll, removeFile, uploads } = useStore();
  const shown = files.filter((f) => !kinds || kinds.includes(f.kind));
  const sel = (id: string) => (single ? value === id : selected.includes(id));
  const allOn = shown.length > 0 && shown.every((f) => selected.includes(f.id));
  return (
    <div className="card">
      <header className="card-head">
        <h3>{single ? "Source" : "Files"}</h3>
        <span className="sub">{shown.length} in workspace{!single && ` · ${shown.filter((f) => selected.includes(f.id)).length} selected`}</span>
        {!single && shown.length > 1 && (
          <div className="end">
            <button className="btn sm ghost" onClick={() => selectAll(allOn ? selected.filter((id) => !shown.some((f) => f.id === id)) : [...new Set([...selected, ...shown.map((f) => f.id)])])}>
              {allOn ? "Deselect all" : "Select all"}
            </button>
          </div>
        )}
      </header>
      <div className="files">
        {uploads.map((u) => (
          <div className="upload-row" key={u.key}>
            <Loader2 size={16} className="spin accent" />
            <div>
              <div style={{ fontSize: 13 }}>Uploading {u.name}</div>
              <div style={{ marginTop: 6 }}><Progress value={u.progress} status="running" /></div>
            </div>
            <span className="mono faint">{Math.round(u.progress * 100)}%</span>
          </div>
        ))}
        {!shown.length && !uploads.length && <div className="empty"><span>{empty ?? "No files yet - drop some in."}</span></div>}
        {shown.map((f) => (
          <div key={f.id} className={cx("file", sel(f.id) && "sel")}
            onClick={() => (single ? onPick?.(f.id) : toggleSelect(f.id))}>
            {single ? <span className={cx("check", sel(f.id) && "on")} style={{ borderRadius: 99 }} /> : <Check on={sel(f.id)} />}
            <FileThumb file={f} />
            <div style={{ minWidth: 0 }}>
              <div className="name" title={f.name}>{f.name}</div>
              <div className="meta">{fileMeta(f).map((m, i) => <span key={i}>{m}</span>)}</div>
            </div>
            <div className="acts">
              <button className="icon-btn" title="Remove from workspace" onClick={(e) => { e.stopPropagation(); removeFile(f.id); }}>
                <Trash2 size={14} />
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
