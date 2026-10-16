export type Kind = "video" | "audio" | "image";
export type Page = "workspace" | "downloader" | "converter" | "compressor" | "editor" | "queue" | "settings";

export interface MediaInfo {
  kind: Kind;
  size: number;
  duration: number;
  width: number;
  height: number;
  fps: number;
  video_codec: string | null;
  audio_codec: string | null;
  video_bitrate: number;
  audio_bitrate: number;
  has_audio: boolean;
  format_name: string | null;
}

export interface WorkFile {
  id: string;
  name: string;
  kind: Kind;
  info: MediaInfo;
  added: number;
}

export interface Uploading {
  key: string;
  name: string;
  progress: number;
}

export type JobStatus = "queued" | "running" | "done" | "failed" | "canceled";

export interface JobOutput {
  path: string;
  name: string;
  size: number;
}

export interface Job {
  id: string;
  kind: "download" | "process" | "frame";
  title: string;
  meta: Record<string, any>;
  status: JobStatus;
  progress: number;
  stage: string;
  speed: string | null;
  eta: number | null;
  created: number;
  started: number | null;
  finished: number | null;
  outputs: JobOutput[];
  error: string | null;
  log_size: number;
  log?: string[];
}

export interface Trim { start: number; end?: number | null }
export interface Crop { aspect?: string | null; x?: number; y?: number; w?: number; h?: number }
export interface Resize {
  short_side?: number | null;
  width?: number | null;
  height?: number | null;
  fit?: "max" | "cover" | "pad" | "stretch";
  upscale?: boolean;
}

export type VideoCodec = "auto" | "h264" | "hevc" | "av1" | "vp9" | "prores";

export interface ProcessSpec {
  format: string;
  video_codec?: VideoCodec;
  rate_mode?: "quality" | "target_size";
  quality?: number;
  target_size_mb?: number | null;
  allow_downscale?: boolean;
  audio_bitrate_kbps?: number | null;
  strip_audio?: boolean;
  hw_accel?: boolean | null;
  two_pass?: boolean;
  trim?: Trim | null;
  crop?: Crop | null;
  resize?: Resize | null;
  rotate?: 0 | 90 | 180 | 270;
  flip_h?: boolean;
  flip_v?: boolean;
  speed?: number;
  fps?: number | null;
  gif_fps?: number;
  suffix?: string | null;
}

export interface Preset {
  id: string;
  name: string;
  description: string;
  icon: string;
  category: Kind;
  builtin: boolean;
  spec: ProcessSpec;
}

export interface SizePlan {
  target_bytes: number;
  duration: number;
  video_kbps: number;
  audio_kbps: number;
  width: number;
  height: number;
  fps: number;
  bpp: number;
  quality: "Excellent" | "Good" | "Fair" | "Low";
  downscaled: boolean;
  min_target_mb: number;
  notes: string[];
}

export interface PlanResult {
  kind: Kind;
  width?: number;
  height?: number;
  duration?: number;
  plan?: SizePlan;
  encoder?: string;
  error?: string;
}

export interface HwFamily { id: string; label: string; encoders: Record<string, string> }

export interface SystemInfo {
  version: string;
  ffmpeg: string | null;
  ffmpeg_path: string | null;
  ytdlp: string;
  hardware: { gpus: string[]; families: HwFamily[]; available: Record<string, string[]>; cpu_threads: number };
  output_dir: string;
  formats: Record<Kind, string[]>;
  container_codecs: Record<string, string[]>;
  platform: string;
}

export interface Settings {
  output_dir: string;
  max_workers: number;
  hw_accel: boolean;
  filename_template: string;
  accent: string;
}

export interface PlaylistEntry {
  id: string;
  title: string;
  url: string;
  ie_key: string | null;
  duration: number | null;
  thumbnail: string | null;
  uploader?: string | null;
}

export interface MediaMeta {
  type: "video" | "playlist";
  title: string;
  url: string;
  uploader: string | null;
  extractor: string | null;
  thumbnail: string | null;
  ie_key?: string | null;
  duration?: number | null;
  upload_date?: string | null;
  view_count?: number | null;
  heights?: number[];
  best_audio_kbps?: number;
  subtitles?: string[];
  auto_subtitles?: string[];
  chapters?: number;
  is_live?: boolean;
  entries?: PlaylistEntry[];
}
