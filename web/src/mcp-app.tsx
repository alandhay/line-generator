import { StrictMode, useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { useApp } from "@modelcontextprotocol/ext-apps/react";
import {
  applyDocumentTheme,
  applyHostFonts,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";
import { Autocue } from "./autocue";
import type { Performance } from "./types";
import "./index.css";
import "./mcp-app.css";

interface Payload {
  performance: Performance;
  audio: Record<string, string>;
}

/**
 * MCP host data-source for the autocue. This is the MCP counterpart of the
 * standalone App.tsx: it obtains the performance from the host (the model calls
 * `perform_scene`, the view pulls the data via the app-only `get_performance`
 * tool) and hands it to the unchanged <Autocue> component. Audio arrives inline
 * as data URIs, so the sandbox needs no network access.
 */
function McpAutocue() {
  const [payload, setPayload] = useState<Payload | null>(null);
  const [status, setStatus] = useState("Connecting to host…");
  const [safeArea, setSafeArea] = useState<Record<string, number> | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [canFullscreen, setCanFullscreen] = useState(false);

  const appRef = useRef<any>(null);
  const sceneRef = useRef<string | null>(null);

  const loadScene = useCallback(async (scene?: string) => {
    const app = appRef.current;
    if (!app || !scene || sceneRef.current === scene) return;
    sceneRef.current = scene;
    setStatus(`Loading “${scene}”…`);
    try {
      const res = await app.callServerTool({
        name: "get_performance",
        arguments: { scene },
      });
      const data = JSON.parse(res.content[0].text);
      if (data.error) {
        setStatus(String(data.error));
        return;
      }
      setPayload(data as Payload);
    } catch (err) {
      setStatus("Could not load the performance.");
    }
  }, []);

  const applyHost = useCallback((ctx: any) => {
    if (!ctx) return;
    if (ctx.theme) applyDocumentTheme(ctx.theme);
    if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
    if (ctx.styles?.css?.fonts) applyHostFonts(ctx.styles.css.fonts);
    if (ctx.safeAreaInsets) setSafeArea(ctx.safeAreaInsets);
    if (ctx.availableDisplayModes) {
      setCanFullscreen(ctx.availableDisplayModes.includes("fullscreen"));
    }
    if (ctx.displayMode) setFullscreen(ctx.displayMode === "fullscreen");
  }, []);

  const { app, error } = useApp({
    appInfo: { name: "Line Generator Autocue", version: "1.0.0" },
    capabilities: {},
    onAppCreated: (app: any) => {
      appRef.current = app;
      app.ontoolinput = (params: any) => loadScene(params?.arguments?.scene);
      app.ontoolresult = (params: any) =>
        loadScene(params?.content?.[0]?._meta?.scene);
      app.onhostcontextchanged = (ctx: any) => applyHost(ctx);
    },
  });

  // Pick up context (and any tool input the host already delivered) once ready.
  useEffect(() => {
    if (!app) return;
    const ctx: any = app.getHostContext?.();
    applyHost(ctx);
    const initialScene = ctx?.toolInput?.arguments?.scene;
    if (initialScene) loadScene(initialScene);
    else if (!sceneRef.current) setStatus("Waiting for a scene… call perform_scene.");
  }, [app, applyHost, loadScene]);

  const toggleFullscreen = useCallback(async () => {
    const app = appRef.current;
    if (!app?.requestDisplayMode) return;
    try {
      const res = await app.requestDisplayMode({
        mode: fullscreen ? "inline" : "fullscreen",
      });
      setFullscreen(res.mode === "fullscreen");
    } catch {
      /* host declined */
    }
  }, [fullscreen]);

  if (error) return <div className="mcp-msg">Error: {error.message}</div>;

  const wrap: React.CSSProperties = {
    height: fullscreen ? "100vh" : "min(72vh, 640px)",
    minHeight: 360,
    paddingTop: safeArea?.top,
    paddingRight: safeArea?.right,
    paddingBottom: safeArea?.bottom,
    paddingLeft: safeArea?.left,
  };

  return (
    <div className="mcp-wrap" style={wrap}>
      {canFullscreen && payload && (
        <button className="mcp-fs" onClick={toggleFullscreen} title="Toggle fullscreen">
          {fullscreen ? "⤢ Exit" : "⤢ Fullscreen"}
        </button>
      )}
      {payload ? (
        <Autocue
          key={payload.performance.id}
          performance={payload.performance}
          resolveAudioUrl={(file) => payload.audio[file] ?? ""}
          showControls
        />
      ) : (
        <div className="mcp-msg">{status}</div>
      )}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <McpAutocue />
  </StrictMode>,
);
