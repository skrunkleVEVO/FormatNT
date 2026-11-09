import {
  CheckCircle2, ChevronRight, Cpu, Download, FolderOpen, Gauge, LayoutGrid, ListChecks, type LucideIcon, Repeat2,
  Scissors, Search, Settings as SettingsIcon, X, XCircle, Zap, PanelRightOpen, PanelRightClose, Info,
} from "lucide-react";
import { api } from "../api";
import { cx, modKey } from "../format";
import { isActive, sortedJobs, useStore } from "../store";
import type { Page } from "../types";
import { JOB_ROW, JobCard } from "./Jobs";
import { Kbd, Paged } from "./ui";

export const NAV: { id: Page; label: string; icon: LucideIcon; desc: string }[] = [
  { id: "workspace", label: "Workspace", icon: LayoutGrid, desc: "Drop anything - formatnt figures out the rest" },
  { id: "downloader", label: "Downloader", icon: Download, desc: "Video, audio & playlists from 1000+ sites" },
  { id: "converter", label: "Converter", icon: Repeat2, desc: "Any format to any format, with presets" },
  { id: "compressor", label: "Compressor", icon: Gauge, desc: "Hit an exact file size, or dial in quality" },
  { id: "editor", label: "Editor / Tools", icon: Scissors, desc: "Trim, crop, rotate, speed & frame grabs" },
  { id: "queue", label: "Batch Queue", icon: ListChecks, desc: "Everything running, queued and finished" },
  { id: "settings", label: "Settings", icon: SettingsIcon, desc: "Output, performance & hardware" },
];

export function Sidebar() {
  const { page, go, jobs, system, online } = useStore();
  const active = Object.values(jobs).filter(isActive).length;
  const hw = system?.hardware.families[0];
  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-mark">f</div>
        <div className="brand-name">format<b>nt</b></div>
      </div>
      {NAV.map((n, i) => (
        <div key={n.id} style={{ display: "contents" }}>
          {i === 1 && <div className="nav-label">Modules</div>}
          {i === 5 && <div className="nav-label">System</div>}
          <button className={cx("nav-item", page === n.id && "active")} onClick={() => go(n.id)} title={n.label}>
            <n.icon size={17} />
            <span className="grow">{n.label}</span>
            {n.id === "queue" && active > 0 ? <span className="nav-count">{active}</span> : <span className="nav-kbd">Alt {i + 1}</span>}
          </button>
        </div>
      ))}
      <div className="sidebar-foot">
        <div className="sys-line">
          <span className={cx("dot", online ? "ok" : "err pulse")} />
          {online ? "Engine online" : "Engine offline"}
        </div>
        <div className="sys-line">
          <span className={cx("dot", system?.ffmpeg ? "ok" : "err")} />
          FFmpeg {system?.ffmpeg?.split("-")[0] ?? "missing"}
        </div>
        <div className="sys-line" title={system?.hardware.gpus.join("\n")}>
          {hw ? <Zap size={12} className="accent" /> : <Cpu size={12} />}
          {hw ? `${hw.label} ready` : "CPU encoding"}
        </div>
      </div>
    </aside>
  );
}

export function Topbar() {
  const { page, set, queueOpen, jobs } = useStore();
  const nav = NAV.find((n) => n.id === page)!;
  const running = Object.values(jobs).filter((j) => j.status === "running");
  const avg = running.length ? running.reduce((a, j) => a + j.progress, 0) / running.length : 0;
  return (
    <header className="topbar">
      <div className="crumb">
        <h1>{nav.label}</h1>
        <span>{nav.desc}</span>
      </div>
      <button className="search-trigger" onClick={() => set({ paletteOpen: true })}>
        <Search size={15} />
        <span className="grow">Search actions, presets…</span>
        <Kbd>{modKey} K</Kbd>
      </button>
      <button className={cx("btn sm", queueOpen && "ghost")} onClick={() => set({ queueOpen: !queueOpen })} title={`Toggle queue (${modKey}+J)`}>
        {queueOpen ? <PanelRightClose size={15} /> : <PanelRightOpen size={15} />}
        {running.length ? <span className="mono">{Math.round(avg * 100)}%</span> : "Queue"}
      </button>
    </header>
  );
}

export function QueueDock() {
  const { jobs, set, go } = useStore();
  const list = sortedJobs(jobs);
  const active = list.filter(isActive);
  // Active first, then the most recent finished ones.
  const shown = [...active, ...list.filter((j) => !isActive(j)).slice(0, 30)];
  return (
    <>
      <div className="dock-scrim" onClick={() => set({ queueOpen: false })} />
      <aside className="dock">
        <div className="dock-head">
          <h3>Active queue</h3>
          <span className="badge">{active.length} active</span>
          <div style={{ marginLeft: "auto", display: "flex", gap: 2 }}>
            <button className="icon-btn" title="Open output folder" onClick={() => api.revealOutputDir()}><FolderOpen size={16} /></button>
            <button className="icon-btn" title="Full queue" onClick={() => { set({ queueOpen: false }); go("queue"); }}><ChevronRight size={16} /></button>
            <button className="icon-btn" title={`Close (${modKey}+J)`} onClick={() => set({ queueOpen: false })}><X size={16} /></button>
          </div>
        </div>
        <div className="dock-body">
          <Paged items={shown} rowH={JOB_ROW} gap={8} noun="jobs" render={(j) => <JobCard key={j.id} job={j} compact />}
            empty={
              <div className="empty">
                <ListChecks size={30} />
                <b>Nothing queued</b>
                <span>Jobs you start appear here with live progress.</span>
              </div>
            } />
        </div>
      </aside>
    </>
  );
}

export function Toasts() {
  const { toasts, dismiss } = useStore();
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => {
        const Icon = t.tone === "ok" ? CheckCircle2 : t.tone === "err" ? XCircle : Info;
        return (
          <div key={t.id} className={cx("toast", t.tone)}>
            <Icon size={18} className="ti" />
            <div className="grow">
              <b>{t.title}</b>
              {t.body && <p title={t.body}>{t.body}</p>}
            </div>
            {t.actions?.map((a) => (
              <button key={a.label} className="btn sm act" onClick={() => { a.run(); dismiss(t.id); }}>{a.label}</button>
            ))}
            <button className="icon-btn" style={{ width: 24, height: 24 }} aria-label="Dismiss" onClick={() => dismiss(t.id)}><X size={14} /></button>
          </div>
        );
      })}
    </div>
  );
}
