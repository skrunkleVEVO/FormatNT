import {
  Ban, CheckCircle2, Clock, Download, ExternalLink, FileOutput, FolderSearch, Image, Loader2, RotateCcw, Terminal, X, XCircle,
} from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api";
import { bytes, cx, duration } from "../format";
import { openOutput } from "../store";
import type { Job } from "../types";
import { Progress } from "./ui";

const ICON = { download: Download, process: FileOutput, frame: Image };

/** Every job row is this tall (three lines), so lists can page them exactly. */
export const JOB_ROW = 74;

function useNow(active: boolean) {
  const [now, setNow] = useState(Date.now() / 1000);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, [active]);
  return now;
}

export function JobCard({ job, compact }: { job: Job; compact?: boolean }) {
  const [logOpen, setLogOpen] = useState(false);
  const running = job.status === "running";
  const active = running || job.status === "queued";
  const now = useNow(running);
  const Icon = job.status === "done" ? CheckCircle2 : job.status === "failed" ? XCircle : job.status === "canceled" ? Ban : ICON[job.kind];
  const elapsed = job.started ? (job.finished ?? now) - job.started : 0;
  const plan = job.meta.plan;
  const out = job.outputs[0];
  const thumb = job.kind === "download" && job.meta.thumbnail && job.status !== "done" && job.status !== "failed";

  return (
    <div className={cx("job", job.status)} style={{ height: JOB_ROW }}>
      <div className="job-ico" style={thumb ? { backgroundImage: `url(${job.meta.thumbnail})` } : undefined}>
        {!thumb && (running ? <Loader2 size={15} className="spin" /> : job.status === "queued" ? <Clock size={15} /> : <Icon size={15} />)}
      </div>
      <div className="job-main">
        <div className="job-title" title={job.title}>{job.title}</div>
        <div className="job-stage">
          {job.meta.label ? `${job.meta.label} · ` : ""}
          {job.stage}
          {!active && elapsed > 0 && ` · took ${duration(elapsed)}`}
          {!compact && job.status === "done" && plan && ` · ${plan.video_kbps} kbps · ${plan.width}×${plan.height}`}
        </div>
        <div className="job-line">
          {active ? (
            <>
              <Progress value={job.progress} status={job.status} indeterminate={running && job.progress === 0} />
              {!compact && job.speed && <span title="Speed">⚡ {job.speed}</span>}
              {job.eta != null && <span title="Time remaining">ETA {duration(job.eta)}</span>}
              {!compact && running && <span title="Elapsed">{duration(elapsed)}</span>}
              <span className="pct">{job.status === "queued" ? "queued" : `${Math.round(job.progress * 100)}%`}</span>
            </>
          ) : job.status === "done" ? (
            <>
              <span className="out-name" title={out?.path}>{out?.name ?? "No output"}</span>
              {job.outputs.length > 1 && <span className="badge">+{job.outputs.length - 1}</span>}
              {out && <span className="faint">{bytes(out.size)}</span>}
              {job.meta.target_mb && <span className="badge ok">≤ {job.meta.target_mb} MB</span>}
            </>
          ) : (
            <span className="job-err" title={job.error ?? undefined}>{job.error ?? "Canceled"}</span>
          )}
        </div>
      </div>
      <div className="job-acts">
        {active && <button className="icon-btn" title="Cancel" onClick={() => api.cancel(job.id)}><XCircle size={16} /></button>}
        {(job.status === "failed" || job.status === "canceled") && (
          <button className="icon-btn" title="Retry" onClick={() => api.retry(job.id)}><RotateCcw size={15} /></button>
        )}
        {out && (
          <>
            <button className="icon-btn" title="Open" onClick={() => openOutput(job.id)}><ExternalLink size={15} /></button>
            <button className="icon-btn" title="Show in folder" onClick={() => api.reveal(job.id, 0)}><FolderSearch size={15} /></button>
          </>
        )}
        {!compact && <button className="icon-btn" title="Log" onClick={() => setLogOpen(true)}><Terminal size={15} /></button>}
      </div>
      {logOpen && <LogModal job={job} onClose={() => setLogOpen(false)} />}
    </div>
  );
}

/** The job's log, newest lines at the bottom (older ones are cut off at the top instead of scrolling). */
function LogModal({ job, onClose }: { job: Job; onClose: () => void }) {
  const [log, setLog] = useState<string[] | null>(null);
  useEffect(() => {
    api.job(job.id).then((j) => setLog(j.log ?? []));
  }, [job.id, job.log_size, job.status]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return createPortal(
    <>
      <div className="overlay" onClick={onClose} />
      <div className="modal wide">
        <div className="row" style={{ marginBottom: 12 }}>
          <h3 className="grow" style={{ margin: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{job.title}</h3>
          <button className="icon-btn" title="Close (Esc)" onClick={onClose}><X size={16} /></button>
        </div>
        {job.error && <div className="notice err" style={{ marginBottom: 10 }}>{job.error}</div>}
        <div className="log tail"><div>{log == null ? "Loading…" : log.length ? log.join("\n") : "No log output yet."}</div></div>
      </div>
    </>,
    document.body,
  );
}
