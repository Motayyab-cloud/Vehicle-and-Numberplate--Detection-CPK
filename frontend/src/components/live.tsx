import {
  flexRender, getCoreRowModel, getSortedRowModel, useReactTable, type ColumnDef, type SortingState,
} from "@tanstack/react-table";
import { AlertTriangle, ArrowDown, ArrowUp, Check, Loader2, Radio, VideoOff } from "lucide-react";
import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { runVideoUrl, type RunStats, type ZoneRow } from "@/api/client";
import { useSystem } from "@/api/hooks";
import { Badge, Empty, Stat } from "@/components/ui";
import { cn, label } from "@/lib/utils";

// ---------------------------------------------------------------- device badge
export function DeviceBadge({ compact }: { compact?: boolean }) {
  const { data } = useSystem();
  if (!data) return <Badge>device …</Badge>;
  const onnxGpu = data.onnx_summary.startsWith("CUDA");
  const variant = data.use_cuda && onnxGpu ? "success" : data.use_cuda ? "warning" : "default";
  const text = data.use_cuda
    ? `${data.gpu_name ?? "GPU"} · ${data.torch_device} FP16`
    : data.forced_device === "cpu" ? "CPU (forced)" : "CPU";
  return (
    <Badge variant={variant} title={`PyTorch: ${data.torch_summary}\nONNX: ${data.onnx_summary}`}>
      <span className="size-1.5 rounded-full bg-current" />
      {compact ? (data.use_cuda ? data.torch_device : "cpu") : text}
      {!compact && <span className="text-muted-foreground">· ONNX {onnxGpu ? "CUDA" : "CPU"}</span>}
    </Badge>
  );
}

// ---------------------------------------------------------------- status
const STATUS_STYLE: Record<RunStats["status"], { cls: string; text: string }> = {
  connecting: { cls: "border-accent/40 bg-accent/10 text-accent", text: "Connecting" },
  running: { cls: "border-success/40 bg-success/10 text-success", text: "Running" },
  reconnecting: { cls: "border-warning/40 bg-warning/10 text-warning", text: "Reconnecting" },
  finished: { cls: "border-border bg-muted text-foreground", text: "Finished" },
  error: { cls: "border-destructive/40 bg-destructive/10 text-destructive", text: "Error" },
};

export function StatusBanner({
  status, text, error, camera,
}: { status: RunStats["status"]; text?: string; error?: string | null; camera?: string }) {
  const s = STATUS_STYLE[status];
  const Icon = status === "error" ? AlertTriangle : status === "finished" ? Check
    : status === "running" ? Radio : Loader2;
  return (
    <div className={cn("flex items-start gap-2 rounded-md border px-3 py-2 text-sm", s.cls)} role="status">
      <Icon className={cn("mt-0.5 size-4 shrink-0", (status === "connecting" || status === "reconnecting") && "animate-spin")} />
      <div className="min-w-0">
        <span className="font-semibold">{s.text}</span>
        {camera && <span className="opacity-80"> · {camera}</span>}
        {text && text !== s.text && <span className="opacity-80"> · {text}</span>}
        {error && <div className="mt-1 text-foreground/90">{error}</div>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- video
export function VideoPanel({ runId, live, stats }: { runId: string; live: boolean; stats: RunStats | null }) {
  const hasFrame = (stats?.frame_no ?? 0) > 0;
  return (
    <div className="relative aspect-video w-full overflow-hidden rounded-lg border border-border bg-black">
      {/* MJPEG: the server always sends the newest annotated frame */}
      {live ? (
        <img key={runId} src={runVideoUrl(runId)} alt="Annotated live video"
          className={cn("h-full w-full object-contain", !hasFrame && "opacity-0")} />
      ) : (
        <img key={`${runId}-last`} src={`/api/runs/${runId}/frame.jpg`} alt="Last analysed frame"
          className="h-full w-full object-contain opacity-80"
          onError={(e) => ((e.target as HTMLImageElement).style.display = "none")} />
      )}
      {live && !hasFrame && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-sm text-white/70">
          <Loader2 className="size-6 animate-spin" />
          {stats?.status_text ?? "Waiting for the first analysed frame…"}
        </div>
      )}
      {stats?.progress && (
        <div className="absolute inset-x-0 bottom-0 h-1 bg-white/10">
          <div className="h-full bg-primary" style={{ width: `${Math.min(100, (100 * stats.progress[0]) / stats.progress[1])}%` }} />
        </div>
      )}
    </div>
  );
}

export function NoRun() {
  return (
    <div className="flex aspect-video w-full flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border text-center text-sm text-muted-foreground">
      <VideoOff className="size-8" />
      <div>Choose a source and press <b className="text-foreground">Start</b>.</div>
      <div className="max-w-sm text-xs">
        Vehicles are counted, and their plate and colour read, inside the reading zone
        (bottom 60% of the frame).
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- stats
export function StatsBar({ stats, isFile }: { stats: RunStats | null; isFile: boolean }) {
  const s = stats;
  const n = (v: number | undefined, d = 1) => (v == null ? "—" : v.toFixed(d));
  return (
    <div className="grid grid-cols-3 gap-2 sm:grid-cols-5 xl:grid-cols-9">
      <Stat label="In frame" value={s?.in_frame ?? "—"} />
      <Stat label="Zone vehicles" value={s?.zone_vehicles ?? "—"} hint="Tracks that entered the reading zone" />
      <Stat label="Read in zone" value={s?.read_in_zone ?? "—"} hint="Zone entries counted" />
      <Stat label="FPS" value={n(s?.fps)} hint="Analysed frames per second" />
      <Stat label="Inference" value={s ? `${s.infer_ms.toFixed(0)} ms` : "—"} />
      <Stat label="Source FPS" value={isFile ? "file" : n(s?.receive_fps)} hint="Frames arriving from the camera" />
      <Stat label="Frame age" value={isFile || !s ? "—" : `${s.frame_age_ms.toFixed(0)} ms`} hint="How old a frame was when inference started" />
      <Stat label="Dropped" value={isFile ? "—" : s?.dropped ?? "—"} hint="Decoded frames skipped because a newer one arrived" />
      <Stat label="Frame #" value={s?.frame_no ?? "—"} />
    </div>
  );
}

export function TypeCounts({ counts }: { counts: Record<string, number> }) {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  if (!entries.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {entries.map(([k, v]) => (
        <Badge key={k}><span className="capitalize">{label(k)}</span><b className="tabular">{v}</b></Badge>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- zone table
const columns: ColumnDef<ZoneRow>[] = [
  { accessorKey: "id", header: "ID", cell: (c) => <span className="font-mono">#{c.getValue<number>()}</span> },
  { accessorKey: "type", header: "Type", cell: (c) => <span className="capitalize">{label(c.getValue<string>())}</span> },
  {
    accessorKey: "conf", header: "Conf",
    cell: (c) => {
      const v = c.getValue<number>();
      return (
        <div className="flex items-center gap-2">
          <div className="h-1.5 w-12 overflow-hidden rounded-full bg-muted">
            <div className="h-full bg-accent" style={{ width: `${v * 100}%` }} />
          </div>
          <span className="tabular font-mono text-xs">{v.toFixed(2)}</span>
        </div>
      );
    },
  },
  { accessorKey: "plate", header: "Plate", cell: (c) => c.getValue<string>() ? <span className="font-mono font-semibold">{c.getValue<string>()}</span> : <span className="text-muted-foreground">—</span> },
  { accessorKey: "color", header: "Color", cell: (c) => c.getValue<string>() || "—" },
  { accessorKey: "shape", header: "Shape", cell: (c) => c.getValue<string>() || "—" },
  { accessorKey: "in_zone", header: "In zone", cell: (c) => c.getValue<boolean>() ? <Badge variant="success">in zone</Badge> : <span className="text-muted-foreground">—</span> },
  { accessorKey: "frame", header: "Frame", cell: (c) => <span className="tabular font-mono">{c.getValue<number>()}</span> },
  { accessorKey: "first_seen", header: "First seen" },
  { accessorKey: "last_seen", header: "Last seen" },
];

export function ZoneTable({ rows, height = 360 }: { rows: ZoneRow[]; height?: number }) {
  const [sorting, setSorting] = useState<SortingState>([{ id: "id", desc: true }]);
  const data = useMemo(() => rows, [rows]);
  const table = useReactTable({
    data, columns, state: { sorting }, onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(), getSortedRowModel: getSortedRowModel(),
    getRowId: (r) => String(r.id),
  });
  if (!rows.length) return <Empty>No vehicles have entered the reading zone yet.</Empty>;
  return (
    <div className="overflow-auto rounded-md border border-border" style={{ maxHeight: height }}>
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-card">
          {table.getHeaderGroups().map((hg) => (
            <tr key={hg.id} className="border-b border-border">
              {hg.headers.map((h) => (
                <th key={h.id} className="cursor-pointer select-none whitespace-nowrap px-3 py-2 text-left text-xs font-medium text-muted-foreground"
                  onClick={h.column.getToggleSortingHandler()}>
                  <span className="inline-flex items-center gap-1">
                    {flexRender(h.column.columnDef.header, h.getContext())}
                    {h.column.getIsSorted() === "asc" && <ArrowUp className="size-3" />}
                    {h.column.getIsSorted() === "desc" && <ArrowDown className="size-3" />}
                  </span>
                </th>
              ))}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((r) => (
            <tr key={r.id} className={cn("border-b border-border/60 last:border-0", r.original.in_zone && "bg-success/5")}>
              {r.getVisibleCells().map((c) => (
                <td key={c.id} className="whitespace-nowrap px-3 py-1.5">{flexRender(c.column.columnDef.cell, c.getContext())}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------- chart
export function CountsChart({ counts }: { counts: Record<string, number> }) {
  const data = Object.entries(counts).map(([k, v]) => ({ type: label(k), vehicles: v }))
    .sort((a, b) => b.vehicles - a.vehicles);
  if (!data.length) return null;
  return (
    <div className="h-56 w-full">
      <ResponsiveContainer>
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -16 }}>
          <CartesianGrid vertical={false} stroke="var(--border)" />
          <XAxis dataKey="type" tick={{ fill: "var(--muted-fg)", fontSize: 12 }} axisLine={false} tickLine={false} />
          <YAxis allowDecimals={false} tick={{ fill: "var(--muted-fg)", fontSize: 12 }} axisLine={false} tickLine={false} />
          <Tooltip cursor={{ fill: "var(--muted)" }}
            contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 6, color: "var(--fg)" }} />
          <Bar dataKey="vehicles" fill="var(--primary)" radius={[4, 4, 0, 0]} maxBarSize={56} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
