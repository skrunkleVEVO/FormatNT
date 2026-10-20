import { useEffect } from "react";
import { CommandPalette } from "./components/CommandPalette";
import { FilePickerInput, GlobalDrop, openFilePicker, URL_RE } from "./components/Files";
import { NAV, QueueDock, Sidebar, Toasts, Topbar } from "./components/Shell";
import Compressor from "./pages/Compressor";
import Converter from "./pages/Converter";
import Downloader from "./pages/Downloader";
import Editor from "./pages/Editor";
import Queue from "./pages/Queue";
import Settings from "./pages/Settings";
import Workspace from "./pages/Workspace";
import { useStore } from "./store";

const PAGES = { workspace: Workspace, downloader: Downloader, converter: Converter, compressor: Compressor, editor: Editor, queue: Queue, settings: Settings };

export default function App() {
  const { page, paletteOpen, queueOpen, init, set, go } = useStore();

  useEffect(() => init(), [init]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      const k = e.key.toLowerCase();
      if (mod && k === "k") {
        e.preventDefault();
        set({ paletteOpen: !useStore.getState().paletteOpen });
      } else if (mod && k === "u") {
        e.preventDefault();
        openFilePicker();
      } else if (mod && k === "j") {
        e.preventDefault();
        set({ queueOpen: !useStore.getState().queueOpen });
      } else if (e.altKey && /^[1-7]$/.test(e.key)) {
        e.preventDefault();
        go(NAV[Number(e.key) - 1].id);
      } else if (e.key === "Escape" && useStore.getState().paletteOpen) {
        set({ paletteOpen: false });
      }
    };
    // Paste a link anywhere (outside text fields) -> Downloader.
    const onPaste = (e: ClipboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea, [contenteditable]")) return;
      const files = Array.from(e.clipboardData?.files ?? []);
      if (files.length) return void useStore.getState().addFiles(files);
      const text = e.clipboardData?.getData("text").trim() ?? "";
      if (URL_RE.test(text)) {
        set({ pendingUrl: text });
        go("downloader");
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("paste", onPaste);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("paste", onPaste);
    };
  }, [set, go]);

  const PageView = PAGES[page];
  return (
    <div className="shell">
      <Sidebar />
      <main className="main">
        <Topbar />
        <div className="content">
          <div className="content-inner" key={page}>
            <PageView />
          </div>
        </div>
        {queueOpen && <QueueDock />}
      </main>
      {paletteOpen && <CommandPalette />}
      <GlobalDrop />
      <Toasts />
      <FilePickerInput />
    </div>
  );
}
