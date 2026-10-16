import {
  Ban, CheckCircle2, Clock, Download, ExternalLink, FileOutput, FolderSearch, Image, Loader2, RotateCcw, Terminal, XCircle,
} from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { bytes, cx, duration } from "../format";
import type { Job } from "../types";
import { Progress } from "./ui";

const ICON = { download: Download, process: FileOutput, frame: Image };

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
  const [log, setLog] = useState<string[] | null>(null);
  const running = job.status === "running";
  const now = useNow(running);
  const Icon = job.status === "done" ? CheckCircle2 : job.status === "failed" ? XCircle : job.status === "canceled" ? Ban : ICON[job.kind];
  const elapsed = job.started ? (job.finished ?? now) - job.started : 0;
  const plan = job.meta.plan;

  useEffect(() => {
    if (!log) return;
    api.job(job.id).then((j) => setLog(j.log ?? []));
  }, [job.log_size, job.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const thumb = job.kind === "download" && job.meta.thumbnail && job.status !== "done" && job.status !== "failed";
  return (
    <div className={cx("job", job.status)}>
      <div className="job-top">
        <div className="job-ico" style={thumb ? { backgroundImage: `url(${job.meta.thumbnail})` } : undefined}>
          {!thumb && (running ? <Loader2 size={15} className="spin" /> : job.status === "queued" ? <Clock size={15} /> : <Icon size={15} />)}
        </div>
        <div className="grow">
          <div className="job-title" title={job.title}>{job.title}</div>
          <div className="job-stage">
            {job.meta.label ? `${job.meta.label} · ` : ""}
            {job.stage}
          </div>
        </div>
        {(job.status === "queued" || running) && (
          <button className="icon-btn" title="Cancel" onClick={() => api.cancel(job.id)}><XCircle size={16} /></button>
        )}
        {(job.status === "failed" || job.status === "canceled") && (
          <button className="icon-btn" title="Retry" onClick={() => api.retry(job.id)}><RotateCcw size={15} /></button>
        )}
        {!compact && (
          <button className={cx("icon-btn", log && "on")} title="Log" onClick={() => (log ? setLog(null) : api.job(job.id).then((j) => setLog(j.log ?? [])))}>
            <Terminal size={15} />
          </button>
        )}
      </div>

      {(running || job.status === "queued") && (
        <>
          <Progress value={job.progress} status={job.status} indeterminate={running && job.progress === 0} />
          <div className="job-metrics">
            {job.speed && <span title="Speed">⚡ {job.speed}</span>}
            {job.eta != null && <span title="Time remaining">ETA {duration(job.eta)}</span>}
            {running && <span title="Elapsed">{duration(elapsed)}</span>}
            <span className="pct">{job.status === "queued" ? "queued" : `${Math.round(job.progress * 100)}%`}</span>
          </div>
        </>
      )}

      {job.error && <div className="job-err">{job.error}</div>}

      {job.status === "done" && (
        <div className="job-outs">
          {job.outputs.map((o, i) => (
            <div className="job-out" key={o.path}>
              <span className="grow" title={o.path}>{o.name}</span>
              <span className="mono faint">{bytes(o.size)}</span>
              {job.meta.target_mb && <span className="badge ok">≤ {job.meta.target_mb} MB</span>}
              <a className="icon-btn" style={{ width: 26, height: 26 }} title="Open" href={api.outputUrl(job.id, i)} target="_blank" rel="noreferrer"><ExternalLink size={13} /></a>
              <button className="icon-btn" style={{ width: 26, height: 26 }} title="Show in folder" onClick={() => api.reveal(job.id, i)}><FolderSearch size={13} /></button>
            </div>
          ))}
          {!compact && (
            <div className="job-metrics">
              <span>took {duration(elapsed)}</span>
              {plan && <span>{plan.video_kbps} kbps · {plan.width}×{plan.height}</span>}
            </div>
          )}
        </div>
      )}

      {log && <div className="log">{log.length ? log.join("\n") : "No log output yet."}</div>}
    </div>
  );
}
