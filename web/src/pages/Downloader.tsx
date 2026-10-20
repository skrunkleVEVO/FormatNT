import { AlertTriangle, AudioLines, ClipboardPaste, Download, Film, Link2, ListVideo, Loader2, User, Globe, Captions, BookOpen } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { URL_RE } from "../components/Files";
import { Card, Check, Chips, Paged, Segmented, Tabs, Toggle, useTabs } from "../components/ui";
import { cx, duration } from "../format";
import { useStore } from "../store";
import type { MediaMeta } from "../types";

const HEIGHTS = [4320, 2160, 1440, 1080, 720, 480, 360];
const H_LABEL: Record<number, string> = { 4320: "8K", 2160: "4K", 1440: "1440p", 1080: "1080p", 720: "720p", 480: "480p", 360: "360p" };
const AUDIO_FORMATS = ["mp3", "m4a", "aac", "opus", "flac", "wav"] as const;

export default function Downloader() {
  const { pendingUrl, set, toast } = useStore();
  const [url, setUrl] = useState("");
  const [meta, setMeta] = useState<MediaMeta | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const reqId = useRef(0);

  const [mode, setMode] = useState<"video" | "audio">("video");
  const [height, setHeight] = useState<number | null>(null);
  const [container, setContainer] = useState<"mp4" | "mkv" | "webm">("mp4");
  const [compat, setCompat] = useState(true);
  const [audioFmt, setAudioFmt] = useState<(typeof AUDIO_FORMATS)[number]>("mp3");
  const [kbps, setKbps] = useState(192);
  const [subs, setSubs] = useState(false);
  const [langs, setLangs] = useState("en.*");
  const [thumb, setThumb] = useState(true);
  const [metaTags, setMetaTags] = useState(true);
  const [chapters, setChapters] = useState(true);
  const [sponsor, setSponsor] = useState(false);
  const { tab, setTab, tabs } = useTabs([{ value: "format", label: "Format" }, { value: "extras", label: "Extras" }]);

  const inspect = async (u: string) => {
    u = u.trim();
    setUrl(u);
    if (!URL_RE.test(u)) return;
    const id = ++reqId.current;
    setLoading(true);
    setError(null);
    setMeta(null);
    try {
      const m = await api.inspect(u);
      if (id !== reqId.current) return;
      setMeta(m);
      setPicked(new Set(m.entries?.map((_, i) => i) ?? []));
      if (m.heights?.length && height && !m.heights.some((h) => h >= height)) setHeight(null);
    } catch (e) {
      if (id === reqId.current) setError((e as Error).message);
    } finally {
      if (id === reqId.current) setLoading(false);
    }
  };

  useEffect(() => {
    if (pendingUrl) {
      inspect(pendingUrl);
      set({ pendingUrl: null });
    }
  }, [pendingUrl]); // eslint-disable-line react-hooks/exhaustive-deps

  const paste = async () => inspect(await navigator.clipboard.readText().catch(() => ""));

  const start = async () => {
    if (!meta) return;
    const items = meta.type === "playlist"
      ? meta.entries!.filter((_, i) => picked.has(i)).map((e) => ({ url: e.url, title: e.title, ie_key: e.ie_key, thumbnail: e.thumbnail }))
      : [{ url: meta.url, title: meta.title, ie_key: meta.ie_key, thumbnail: meta.thumbnail }];
    try {
      const jobs = await api.download({
        items, folder: meta.type === "playlist" ? meta.title : null, mode, max_height: height, container, compat,
        audio_format: audioFmt, audio_kbps: kbps, subtitles: subs, subtitle_langs: langs.split(",").map((l) => l.trim()).filter(Boolean),
        embed_thumbnail: thumb, embed_metadata: metaTags, embed_chapters: chapters, sponsorblock: sponsor,
      });
      toast({ tone: "info", title: `${jobs.length} download${jobs.length > 1 ? "s" : ""} queued` });
      set({ queueOpen: true });
    } catch (e) {
      toast({ tone: "err", title: "Couldn't start download", body: (e as Error).message });
    }
  };

  const maxH = meta?.heights?.[0];
  const n = meta?.type === "playlist" ? picked.size : 1;
  const lossless = audioFmt === "flac" || audioFmt === "wav";
  const subLangs = [...(meta?.subtitles ?? []), ...(meta?.auto_subtitles?.length ? ["auto"] : [])];
  const playlist = meta?.type === "playlist";

  const badges = meta && (
    <div className="row wrap" style={{ gap: 6 }}>
      {meta.uploader && <span className="badge"><User size={11} />{meta.uploader}</span>}
      {meta.extractor && <span className="badge"><Globe size={11} />{meta.extractor}</span>}
      {playlist && <span className="badge accent"><ListVideo size={11} />{meta.entries!.length} items</span>}
      {maxH && <span className="badge accent">up to {H_LABEL[HEIGHTS.find((h) => h <= maxH) ?? 360] ?? `${maxH}p`}</span>}
      {meta.best_audio_kbps ? <span className="badge">{meta.best_audio_kbps} kbps audio</span> : null}
      {!!meta.chapters && <span className="badge"><BookOpen size={11} />{meta.chapters} chapters</span>}
      {!!subLangs.length && <span className="badge"><Captions size={11} />{meta.subtitles?.length ? `${meta.subtitles.length} subtitle langs` : "auto captions"}</span>}
      {meta.is_live && <span className="badge err">LIVE</span>}
    </div>
  );

  return (
    <div className="page rows">
      <div className="input-wrap">
        <Link2 size={19} />
        <input
          className="input input-xl" autoFocus value={url} spellCheck={false}
          placeholder="Paste a link from YouTube, TikTok, Instagram, X, SoundCloud, Vimeo… (1000+ sites)"
          onChange={(e) => { setUrl(e.target.value); if (URL_RE.test(e.target.value.trim()) && e.nativeEvent instanceof InputEvent && e.nativeEvent.inputType === "insertFromPaste") inspect(e.target.value); }}
          onKeyDown={(e) => e.key === "Enter" && inspect(url)}
        />
        <div className="end">
          {loading && <Loader2 size={17} className="spin accent" style={{ alignSelf: "center" }} />}
          <button className="btn sm" onClick={paste}><ClipboardPaste size={14} />Paste</button>
          <button className="btn sm primary" disabled={!URL_RE.test(url.trim()) || loading} onClick={() => inspect(url)}>Inspect</button>
        </div>
      </div>

      {error && <div className="notice err"><AlertTriangle size={15} /><span className="clamp-2">{error}</span></div>}

      {!meta && (
        <div className="card fill">
          {loading ? (
            <div className="empty grow"><div className="bar indeterminate" style={{ width: 260 }}><i /></div><span className="muted">Reading media info…</span></div>
          ) : (
            <div className="empty grow">
              <Download size={34} />
              <b>Paste a link to get started</b>
              <span>Metadata, formats and playlist items load automatically. You can also drop a link anywhere in the app.</span>
            </div>
          )}
        </div>
      )}

      {meta && (
        <div className="page cols">
          <div className="col">
            {playlist ? (
              <>
                <div className="card media-card">
                  <div className="media-thumb">
                    {meta.thumbnail && <img src={meta.thumbnail} alt="" referrerPolicy="no-referrer" />}
                  </div>
                  <div style={{ minWidth: 0 }}>
                    <h2 className="media-title clamp-2">{meta.title}</h2>
                    {badges}
                  </div>
                </div>
                <Card fill pad={false} title="Playlist items" sub={`${picked.size} of ${meta.entries!.length} selected`} end={
                  <>
                    <button className="btn sm ghost" onClick={() => setPicked(new Set(meta.entries!.map((_, i) => i)))}>All</button>
                    <button className="btn sm ghost" onClick={() => setPicked(new Set())}>None</button>
                  </>
                }>
                  <Paged items={meta.entries!} rowH={56} noun="items" render={(e, i) => (
                    <div key={e.id ?? i} className={cx("pl-item", picked.has(i) && "sel")} onClick={() => {
                      const next = new Set(picked);
                      next.has(i) ? next.delete(i) : next.add(i);
                      setPicked(next);
                    }}>
                      <Check on={picked.has(i)} />
                      <span className="idx">{i + 1}</span>
                      {e.thumbnail ? <img src={e.thumbnail} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <div className="ph" />}
                      <span className="t" title={e.title}>{e.title}</span>
                      <span className="mono faint">{duration(e.duration)}</span>
                    </div>
                  )} />
                </Card>
              </>
            ) : (
              <div className="card fill media-hero">
                <div className="media-hero-img">
                  {meta.thumbnail && <img src={meta.thumbnail} alt="" referrerPolicy="no-referrer" />}
                  {meta.duration ? <span className="dur">{duration(meta.duration)}</span> : null}
                </div>
                <div className="card-pad stack-sm" style={{ paddingTop: 14 }}>
                  <h2 className="media-title clamp-2" style={{ margin: 0 }}>{meta.title}</h2>
                  {badges}
                </div>
              </div>
            )}
          </div>

          <div className="col">
            <Card fill tabs={<Tabs value={tab} onChange={setTab} tabs={tabs} />}>
              {tab === "format" && (
                <div className="stack">
                  <Segmented block value={mode} onChange={setMode} options={[
                    { value: "video", label: "Video", icon: Film }, { value: "audio", label: "Audio only", icon: AudioLines },
                  ]} />
                  {mode === "video" ? (
                    <>
                      <div className="field">
                        <label>Max quality</label>
                        <Chips value={height} onChange={setHeight} options={[
                          { value: null, label: "Best" },
                          ...HEIGHTS.map((h) => ({ value: h as number | null, label: H_LABEL[h], disabled: !!maxH && h > maxH && meta.type === "video" })),
                        ]} />
                      </div>
                      <div className="field">
                        <label>Container</label>
                        <Segmented block value={container} onChange={setContainer} options={[
                          { value: "mp4", label: "MP4" }, { value: "mkv", label: "MKV" }, { value: "webm", label: "WebM" },
                        ]} />
                      </div>
                      {container === "mp4" && (
                        <Toggle checked={compat} onChange={setCompat} title="Max compatibility" sub="Prefer H.264 + AAC so it plays everywhere" />
                      )}
                    </>
                  ) : (
                    <>
                      <div className="field">
                        <label>Format</label>
                        <Segmented block value={audioFmt} onChange={setAudioFmt} options={AUDIO_FORMATS.map((f) => ({ value: f, label: f.toUpperCase() }))} />
                      </div>
                      {!lossless && (
                        <div className="field">
                          <label>Bitrate</label>
                          <Chips value={kbps} onChange={setKbps} options={[128, 192, 256, 320].map((k) => ({ value: k, label: `${k} kbps` }))} />
                        </div>
                      )}
                      {lossless && <span className="hint">Lossless output can't add quality the source didn't have - it avoids a second lossy pass.</span>}
                    </>
                  )}
                </div>
              )}
              {tab === "extras" && (
                <div className="stack">
                  {mode === "video" && (
                    <div className="row" style={{ alignItems: "center" }}>
                      <div className="grow"><Toggle checked={subs} onChange={setSubs} title="Subtitles" sub="Embed subtitles & captions" /></div>
                      {subs && <input className="input mono" style={{ width: 120 }} value={langs} onChange={(e) => setLangs(e.target.value)} placeholder="en.*, de" title="Subtitle languages" />}
                    </div>
                  )}
                  <Toggle checked={thumb} onChange={setThumb} title="Embed thumbnail" sub="Cover art in the file" />
                  <Toggle checked={metaTags} onChange={setMetaTags} title="Embed metadata" sub="Title, artist, date, description" />
                  <Toggle checked={chapters} onChange={setChapters} title="Embed chapters" />
                  <Toggle checked={sponsor} onChange={setSponsor} title="SponsorBlock" sub="Cut sponsor, intro & outro segments (YouTube)" />
                </div>
              )}
            </Card>
            <button className="btn primary lg block" disabled={!n} onClick={start}>
              <Download size={17} />
              Download {n > 1 ? `${n} items` : ""}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
