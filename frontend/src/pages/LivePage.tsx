import { Play, Square } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { RunOut } from "@/api/client";
import { usePatchRun, useRun, useRuns, useSources, useStartRun, useStopRun } from "@/api/hooks";
import {
  CountsChart, DeviceBadge, NoRun, StatsBar, StatusBanner, TypeCounts, VideoPanel, ZoneTable,
} from "@/components/live";
import { canStart, SourcePicker, type SourceChoice } from "@/components/SourcePicker";
import { Button, Card, CardContent, CardHeader, CardTitle, ErrorNote, Label, Slider } from "@/components/ui";
import { useRunSocket } from "@/lib/useRunSocket";

const ACTIVE = new Set(["connecting", "running", "reconnecting"]);
const STORE_KEY = "kst.live.source";

function loadSource(): SourceChoice {
  try {
    const v = JSON.parse(localStorage.getItem(STORE_KEY) ?? "null");
    if (v?.type) return v;
  } catch { /* storage blocked */ }
  return { type: "demo", ref: "" };
}

export default function LivePage() {
  const sources = useSources();
  const runs = useRuns();
  const start = useStartRun();
  const stop = useStopRun();
  const patch = usePatchRun();

  const [source, setSource] = useState<SourceChoice>(loadSource);
  const [vehicleConf, setVehicleConf] = useState(0.25);
  const [plateConf, setPlateConf] = useState(0.15);
  const [skip, setSkip] = useState<number | null>(null);
  const [runId, setRunId] = useState<string | null>(null);

  useEffect(() => {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(source)); } catch { /* ignore */ }
  }, [source]);
  useEffect(() => {          // device-dependent defaults from the backend
    const s = sources.data;
    if (s && skip === null) {
      setSkip(s.default_skip);
      setVehicleConf(s.default_vehicle_conf);
      setPlateConf(s.default_plate_conf);
    }
  }, [sources.data, skip]);
  // After a page reload: re-attach to a run that is still active
  useEffect(() => {
    if (!runId && runs.data) {
      const active = runs.data.find((r) => ACTIVE.has(r.status));
      if (active) {
        setRunId(active.id);
        setVehicleConf(active.settings.vehicle_conf as number);
        setPlateConf(active.settings.plate_conf as number);
        if (active.settings.skip != null) setSkip(active.settings.skip as number);
        setSource((s) => (s.type === active.source_type ? s : { type: active.source_type, ref: "" }));
      }
    }
  }, [runs.data, runId]);

  const runQ = useRun(runId, true);
  const run: RunOut | undefined = runQ.data;
  const { stats: wsStats, rows, finished, socket } = useRunSocket(runId);
  const stats = finished ? run?.stats ?? wsStats : wsStats ?? run?.stats ?? null;
  const status = finished?.status ?? stats?.status ?? run?.status ?? "connecting";
  const live = !!runId && ACTIVE.has(status);
  const summary = finished?.summary ?? run?.summary ?? null;
  const rowList = useMemo(() => [...rows.values()], [rows]);
  const isFile = source.type === "upload" || source.type === "demo" || !!run?.is_file;

  async function onStart() {
    const res = await start.mutateAsync({
      source: { type: source.type, ref: source.ref || null },
      vehicle_conf: vehicleConf, plate_conf: plateConf,
      skip: isFile ? skip : null,
    }).catch(() => null);
    if (res) setRunId(res.run_id);
  }
  const commit = (field: "vehicle_conf" | "plate_conf") => (v: number) => {
    if (runId && live) patch.mutate({ id: runId, [field]: v });
  };

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
      {/* ------------------------------------------------ controls */}
      <Card className="h-fit">
        <CardHeader><CardTitle>Source</CardTitle><DeviceBadge compact /></CardHeader>
        <CardContent className="space-y-5">
          <SourcePicker sources={sources.data} value={source} onChange={setSource} disabled={live} />
          {isFile && skip !== null && (
            <Slider label="Frames to skip after each analysed frame" value={skip} onChange={setSkip}
              min={0} max={30} step={1} format={(v) => String(v)} disabled={live} />
          )}
          <div className="space-y-4 border-t border-border pt-4">
            <div>
              <Label className="text-foreground">Confidence thresholds</Label>
              <p className="text-[11px] text-muted-foreground">Low on purpose (recall over precision). Changes apply while running.</p>
            </div>
            <Slider label="Vehicle" value={vehicleConf} onChange={setVehicleConf} onCommit={commit("vehicle_conf")} min={0.05} max={0.9} />
            <Slider label="Plate OCR" value={plateConf} onChange={setPlateConf} onCommit={commit("plate_conf")} min={0.05} max={0.9} />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <Button onClick={onStart} disabled={live || start.isPending || !canStart(source, sources.data)}>
              <Play />{start.isPending ? "Starting…" : "Start"}
            </Button>
            <Button variant="outline" onClick={() => runId && stop.mutate(runId)} disabled={!live || stop.isPending}>
              <Square />{stop.isPending ? "Stopping…" : "Stop"}
            </Button>
          </div>
          <ErrorNote error={start.error ?? stop.error ?? patch.error} />
        </CardContent>
      </Card>

      {/* ------------------------------------------------ live view */}
      <div className="min-w-0 space-y-4">
        {runId && run && (
          <StatusBanner status={status} camera={run.camera_id}
            text={socket !== "open" && live ? `${stats?.status_text ?? ""} (live updates ${socket})` : stats?.status_text}
            error={status === "error" || status === "finished" ? summary?.error ?? run.error : run.error} />
        )}
        {runId ? <VideoPanel runId={runId} live={live} stats={stats} /> : <NoRun />}
        {runId && (
          <>
            <StatsBar stats={stats} isFile={isFile} />
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
              <TypeCounts counts={stats?.type_counts ?? {}} />
              {run && (
                <span>
                  {run.source_ref} · {run.device}{run.hw_decode ? " · HW decode" : ""}
                  {isFile && run.settings.skip != null ? ` · 1 analysed, ${run.settings.skip} skipped` : " · newest frame"}
                </span>
              )}
            </div>
          </>
        )}

        {summary && !live && (
          <Card>
            <CardHeader>
              <CardTitle>{summary.reason} · {summary.camera_id}</CardTitle>
              <span className="text-xs text-muted-foreground">Saved to Search / Records</span>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-sm">
                <b className="tabular">{summary.read_in_zone}</b> vehicles passed the reading zone
                (<span className="tabular">{summary.tracks}</span> tracked in total, {summary.frames} frames analysed).
              </p>
              <CountsChart counts={summary.counts} />
            </CardContent>
          </Card>
        )}

        {runId && (
          <Card>
            <CardHeader>
              <CardTitle>
                {live ? "Reading-zone vehicle entries" : "Vehicles that entered the reading zone"} ({live || !summary ? rowList.length : summary.rows.length})
              </CardTitle>
              {stats && <span className="text-xs text-muted-foreground">through analysed frame {stats.frame_no}</span>}
            </CardHeader>
            <CardContent><ZoneTable rows={live || !summary ? rowList : summary.rows} /></CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}
