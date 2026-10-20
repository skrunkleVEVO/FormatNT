import { Ban, FolderOpen, ListChecks, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "../api";
import { JOB_ROW, JobCard } from "../components/Jobs";
import { Card, Paged, Segmented } from "../components/ui";
import { bytes, duration } from "../format";
import { isActive, sortedJobs, useStore } from "../store";

type Filter = "all" | "active" | "done" | "failed";

export default function Queue() {
  const { jobs, settings } = useStore();
  const [filter, setFilter] = useState<Filter>("all");
  const all = sortedJobs(jobs);
  const count = (f: Filter) => all.filter((j) => match(j.status, f)).length;
  const list = all.filter((j) => match(j.status, filter));
  const active = all.filter(isActive);
  const running = all.filter((j) => j.status === "running");
  const done = all.filter((j) => j.status === "done");
  const written = done.reduce((a, j) => a + j.outputs.reduce((b, o) => b + o.size, 0), 0);
  const etaMax = Math.max(0, ...running.map((j) => j.eta ?? 0));

  return (
    <div className="page rows">
      <div className="stats">
        <div className="stat"><div className="k">Running</div><div className="v">{running.length}<small>/ {settings?.max_workers ?? "–"} workers</small></div></div>
        <div className="stat"><div className="k">Queued</div><div className="v">{active.length - running.length}</div></div>
        <div className="stat"><div className="k">Completed</div><div className="v">{done.length}</div></div>
        <div className="stat"><div className="k">Failed</div><div className="v" style={{ color: count("failed") ? "var(--err)" : undefined }}>{count("failed")}</div></div>
        <div className="stat"><div className="k">Written</div><div className="v">{bytes(written)}</div></div>
        <div className="stat"><div className="k">Longest ETA</div><div className="v">{etaMax ? duration(etaMax) : "–"}</div></div>
      </div>

      <div className="row between">
        <Segmented value={filter} onChange={setFilter} options={[
          { value: "all", label: `All ${all.length}` },
          { value: "active", label: `Active ${count("active")}` },
          { value: "done", label: `Done ${count("done")}` },
          { value: "failed", label: `Failed ${count("failed")}` },
        ]} />
        <div className="row">
          <button className="btn sm" onClick={() => api.revealOutputDir()}><FolderOpen size={14} />Output folder</button>
          <button className="btn sm danger" disabled={!active.length} onClick={() => active.forEach((j) => api.cancel(j.id))}><Ban size={14} />Cancel all</button>
          <button className="btn sm" disabled={all.length === active.length} onClick={() => api.clearJobs()}><Trash2 size={14} />Clear finished</button>
        </div>
      </div>

      <Card fill pad={false} className="job-table">
        <Paged items={list} rowH={JOB_ROW} noun="jobs" render={(j) => <JobCard key={j.id} job={j} />}
          empty={
            <div className="empty">
              <ListChecks size={34} />
              <b>{filter === "all" ? "The queue is empty" : `No ${filter} jobs`}</b>
              <span>Downloads, conversions and exports run here in the background - {settings?.max_workers ?? 2} at a time.</span>
            </div>
          } />
      </Card>
    </div>
  );
}

function match(status: string, f: Filter) {
  if (f === "all") return true;
  if (f === "active") return status === "queued" || status === "running";
  if (f === "failed") return status === "failed" || status === "canceled";
  return status === f;
}
