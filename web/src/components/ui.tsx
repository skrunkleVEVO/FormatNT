import {
  AppWindow, Archive, AudioLines, ChevronLeft, ChevronRight, Clapperboard, Disc3, Film, Globe, Image, Mail, MessageCircle,
  Mic, Minimize2, Repeat, Smartphone, Sparkles, type LucideIcon,
} from "lucide-react";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api";
import { cx } from "../format";
import type { Kind, WorkFile } from "../types";

export const PRESET_ICONS: Record<string, LucideIcon> = {
  globe: Globe, "message-circle": MessageCircle, smartphone: Smartphone, clapperboard: Clapperboard, archive: Archive,
  "minimize-2": Minimize2, repeat: Repeat, mic: Mic, "disc-3": Disc3, image: Image, mail: Mail,
  "app-window": AppWindow, sparkles: Sparkles,
};

export const KIND_ICON: Record<Kind, LucideIcon> = { video: Film, audio: AudioLines, image: Image };

export function Segmented<T extends string | number>({
  value, options, onChange, block,
}: {
  value: T;
  options: { value: T; label: ReactNode; icon?: LucideIcon; disabled?: boolean }[];
  onChange: (v: T) => void;
  block?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [thumb, setThumb] = useState<{ left: number; width: number } | null>(null);
  useLayoutEffect(() => {
    const el = ref.current?.querySelector<HTMLButtonElement>("button.on");
    setThumb(el ? { left: el.offsetLeft, width: el.offsetWidth } : null);
  }, [value, options.length]);
  return (
    <div className={cx("seg", block && "block")} ref={ref} role="radiogroup">
      {thumb && <span className="thumb" style={thumb} />}
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          className={cx(o.value === value && "on")}
          disabled={o.disabled}
          onClick={() => onChange(o.value)}
        >
          {o.icon && <o.icon size={14} />}
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Toggle({ checked, onChange, title, sub }: {
  checked: boolean; onChange: (v: boolean) => void; title: ReactNode; sub?: ReactNode;
}) {
  return (
    <label className="toggle">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="track" />
      <span className="t-text">
        <span className="t-title">{title}</span>
        {sub && <span className="t-sub">{sub}</span>}
      </span>
    </label>
  );
}

export function Slider({ value, min, max, step = 1, onChange, label, display, scale }: {
  value: number; min: number; max: number; step?: number; onChange: (v: number) => void;
  label?: ReactNode; display?: ReactNode; scale?: [string, string];
}) {
  const pct = ((value - min) / (max - min)) * 100;
  return (
    <div className="field">
      {label && (
        <div className="label">
          {label}
          <span className="end">{display ?? value}</span>
        </div>
      )}
      <input
        className="range" type="range" min={min} max={max} step={step} value={value}
        style={{ ["--pct" as string]: `${pct}%` }}
        onChange={(e) => onChange(Number(e.target.value))}
      />
      {scale && <div className="range-scale"><span>{scale[0]}</span><span>{scale[1]}</span></div>}
    </div>
  );
}

export function Chips<T extends string | number | null>({ value, options, onChange }: {
  value: T; options: { value: T; label: ReactNode; disabled?: boolean; title?: string }[]; onChange: (v: T) => void;
}) {
  return (
    <div className="chips">
      {options.map((o) => (
        <button key={String(o.value)} type="button" title={o.title} disabled={o.disabled}
          className={cx("chip", o.value === value && "on")} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Progress({ value, status, indeterminate }: { value: number; status?: string; indeterminate?: boolean }) {
  return (
    <div className={cx("bar", status, indeterminate && "indeterminate")}>
      <i style={{ width: `${Math.max(value * 100, status === "running" ? 2 : 0)}%` }} />
    </div>
  );
}

export const Kbd = ({ children }: { children: ReactNode }) => <span className="kbd">{children}</span>;

/** `fill` stretches the card to the space its column leaves; `tabs` replaces the title; `foot` is pinned to the bottom. */
export function Card({ title, sub, end, tabs, foot, children, pad = true, fill, className }: {
  title?: ReactNode; sub?: ReactNode; end?: ReactNode; tabs?: ReactNode; foot?: ReactNode; children: ReactNode;
  pad?: boolean; fill?: boolean; className?: string;
}) {
  return (
    <section className={cx("card", fill && "fill", className)}>
      {(title || tabs) && (
        <header className={cx("card-head", !!tabs && "has-tabs")}>
          {tabs ?? <h3>{title}</h3>}
          {sub && <span className="sub">{sub}</span>}
          {end && <div className="end">{end}</div>}
        </header>
      )}
      <div className={cx("card-body", pad && "card-pad")}>{children}</div>
      {foot && <footer className="card-foot">{foot}</footer>}
    </section>
  );
}

export interface TabDef<T extends string> { value: T; label: ReactNode; icon?: LucideIcon; hidden?: boolean }

/** Tab state that falls back to the first visible tab when the current one gets hidden. */
export function useTabs<T extends string>(all: TabDef<T>[]) {
  const tabs = all.filter((t) => !t.hidden);
  const [tab, setTab] = useState<T>(tabs[0].value);
  return { tab: tabs.some((t) => t.value === tab) ? tab : tabs[0].value, setTab, tabs };
}

export function Tabs<T extends string>({ value, onChange, tabs }: { value: T; onChange: (v: T) => void; tabs: TabDef<T>[] }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.value} type="button" role="tab" aria-selected={t.value === value}
          className={cx("tab", t.value === value && "on")} onClick={() => onChange(t.value)}>
          {t.icon && <t.icon size={14} />}
          {t.label}
        </button>
      ))}
    </div>
  );
}

/** Live client size of an element, so lists can fit their rows to the space they get. */
export function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const read = () => setSize((s) => (s.w === el.clientWidth && s.h === el.clientHeight ? s : { w: el.clientWidth, h: el.clientHeight }));
    read();
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, size] as const;
}

/**
 * Shows as many fixed-height rows as fit (a grid when `minCol` is set) and pages through the rest
 * with buttons or the mouse wheel - nothing in the app scrolls.
 */
export function Paged<T>({ items, rowH, minCol = 0, gap = 0, render, empty, noun = "items" }: {
  items: T[]; rowH: number; minCol?: number; gap?: number; render: (item: T, index: number) => ReactNode;
  empty?: ReactNode; noun?: string;
}) {
  const [ref, { w, h }] = useSize<HTMLDivElement>();
  const [page, setPage] = useState(0);
  const lastWheel = useRef(0);
  const cols = minCol ? Math.max(1, Math.floor((w + gap) / (minCol + gap))) : 1;
  const per = cols * Math.max(1, Math.floor((h + gap) / (rowH + gap)));
  const pages = Math.max(1, Math.ceil(items.length / per));
  const p = Math.min(page, pages - 1);
  const flip = (d: number) => setPage(Math.max(0, Math.min(pages - 1, p + d)));
  return (
    <div className="paged">
      <div ref={ref} className="paged-body" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gridAutoRows: rowH, gap }}
        onWheel={(e) => {
          if (pages < 2 || Math.abs(e.deltaY) < 2 || Date.now() - lastWheel.current < 300) return;
          lastWheel.current = Date.now();
          flip(Math.sign(e.deltaY));
        }}>
        {items.length ? items.slice(p * per, (p + 1) * per).map((it, i) => render(it, p * per + i)) : <div className="paged-empty">{empty}</div>}
      </div>
      {pages > 1 && (
        <div className="pager">
          <span className="faint">{p * per + 1}–{Math.min(items.length, (p + 1) * per)} of {items.length} {noun}</span>
          <button className="icon-btn" disabled={p === 0} onClick={() => flip(-1)} title="Previous page"><ChevronLeft size={16} /></button>
          <span className="mono">{p + 1} / {pages}</span>
          <button className="icon-btn" disabled={p >= pages - 1} onClick={() => flip(1)} title="Next page"><ChevronRight size={16} /></button>
        </div>
      )}
    </div>
  );
}

export function FileThumb({ file, className = "thumb" }: { file: WorkFile; className?: string }) {
  const Icon = KIND_ICON[file.kind];
  const t = file.kind === "video" ? Math.min(file.info.duration * 0.2, 5) : 0;
  return file.kind === "audio" ? (
    <div className={className}><Icon size={16} /></div>
  ) : (
    <div className={className} style={{ backgroundImage: `url(${api.thumbUrl(file.id, t, 160)})` }} />
  );
}

export function Check({ on }: { on: boolean }) {
  return (
    <span className={cx("check", on && "on")}>
      {on && (
        <svg width="11" height="11" viewBox="0 0 12 12"><path d="M2.5 6.5 5 9l4.5-6" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>
      )}
    </span>
  );
}
