/* Live run events over the WebSocket, with auto-reconnect + backoff.
   - stats: latest RunStats (~5x/s)
   - rows:  reading-zone table kept as Map<track id, row>, updated from zone_rows deltas
   - finished: set once the run has ended (the socket is then not reopened) */
import { useEffect, useRef, useState } from "react";
import { runEventsUrl, type RunStats, type RunSummary, type WsMessage, type ZoneRow } from "@/api/client";

export type SocketState = "connecting" | "open" | "closed";

export function useRunSocket(runId: string | null) {
  const [stats, setStats] = useState<RunStats | null>(null);
  const [rows, setRows] = useState<Map<number, ZoneRow>>(new Map());
  const [finished, setFinished] = useState<{ status: RunStats["status"]; summary: RunSummary | null } | null>(null);
  const [socket, setSocket] = useState<SocketState>("closed");
  const done = useRef(false);

  useEffect(() => {
    setStats(null);
    setRows(new Map());
    setFinished(null);
    done.current = false;
    if (!runId) return;

    let ws: WebSocket | null = null;
    let timer: number | undefined;
    let attempt = 0;
    let disposed = false;

    const open = () => {
      if (disposed || done.current) return;
      setSocket("connecting");
      ws = new WebSocket(runEventsUrl(runId));
      ws.onopen = () => {
        attempt = 0;
        setSocket("open");
      };
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data) as WsMessage;
        if (msg.type === "stats") setStats(msg);
        else if (msg.type === "zone_rows") {
          setRows((prev) => {
            const next = msg.full ? new Map<number, ZoneRow>() : new Map(prev);
            for (const r of msg.rows) next.set(r.id, r);
            return next;
          });
        } else if (msg.type === "finished") {
          done.current = true;
          setFinished({ status: msg.status, summary: msg.summary ?? null });
        }
      };
      ws.onclose = (ev) => {
        setSocket("closed");
        if (disposed || done.current || ev.code === 4404) return;
        const delay = Math.min(10_000, 500 * 2 ** attempt++); // 0.5, 1, 2, 4, 8, 10 s
        timer = window.setTimeout(open, delay);
      };
    };
    open();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      ws?.close();
    };
  }, [runId]);

  return { stats, rows, finished, socket };
}
