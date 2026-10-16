import {
  AppWindow, Archive, AudioLines, Clapperboard, Disc3, Film, Globe, Image, Mail, MessageCircle, Mic, Minimize2,
  Repeat, Smartphone, Sparkles, type LucideIcon,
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

export function Card({ title, sub, end, children, pad = true, className }: {
  title?: ReactNode; sub?: ReactNode; end?: ReactNode; children: ReactNode; pad?: boolean; className?: string;
}) {
  return (
    <section className={cx("card", className)}>
      {title && (
        <header className="card-head">
          <h3>{title}</h3>
          {sub && <span className="sub">{sub}</span>}
          {end && <div className="end">{end}</div>}
        </header>
      )}
      <div className={cx(pad && "card-pad")}>{children}</div>
    </section>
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
