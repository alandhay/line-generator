import { useCallback, useEffect, useState } from "react";
import { Autocue } from "./autocue";
import type { Performance, PerformanceIndexEntry } from "./types";
import "./app.css";

// Where the Python `export` command writes its bundles (served from /public).
const INDEX_URL = "performances/index.json";

/**
 * Standalone web data-source. This is the ONLY file that knows performances
 * arrive over HTTP. Swapping this for an MCP entry (data from the host tool
 * result) leaves <Autocue> and the engine untouched.
 */
export default function App() {
  const [entries, setEntries] = useState<PerformanceIndexEntry[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [performance, setPerformance] = useState<Performance | null>(null);
  const [basePath, setBasePath] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(INDEX_URL)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`${r.status}`))))
      .then((data) => {
        const list: PerformanceIndexEntry[] = data.performances ?? [];
        setEntries(list);
        if (list.length) setSelected(list[0].id);
        else setError("No performances found. Run `line-generator export <script>` first.");
      })
      .catch(() => setError(`Could not load ${INDEX_URL}. Has anything been exported yet?`));
  }, []);

  useEffect(() => {
    if (!selected) return;
    const entry = entries.find((e) => e.id === selected);
    if (!entry) return;
    setPerformance(null);
    fetch(entry.path)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`${r.status}`))))
      .then((perf: Performance) => {
        setPerformance(perf);
        setBasePath(entry.path.slice(0, entry.path.lastIndexOf("/") + 1));
      })
      .catch(() => setError(`Could not load ${entry.path}.`));
  }, [selected, entries]);

  const resolveAudioUrl = useCallback(
    (file: string) => `${basePath}${file}`,
    [basePath],
  );

  return (
    <div className="app">
      <header className="app__bar">
        <div className="app__brand">
          line-generator <span className="app__sub">autocue</span>
        </div>
        {performance && (
          <div className="app__meta">
            <strong>{performance.title}</strong>
            {performance.author && <span> · {performance.author}</span>}
          </div>
        )}
        {entries.length > 1 && (
          <select
            className="app__select"
            value={selected ?? ""}
            onChange={(e) => setSelected(e.target.value)}
          >
            {entries.map((e) => (
              <option key={e.id} value={e.id}>
                {e.title}
              </option>
            ))}
          </select>
        )}
      </header>

      <main className="app__stage">
        {error && <div className="app__message">{error}</div>}
        {!error && !performance && <div className="app__message">Loading…</div>}
        {performance && (
          <Autocue
            key={performance.id}
            performance={performance}
            resolveAudioUrl={resolveAudioUrl}
          />
        )}
      </main>
    </div>
  );
}
