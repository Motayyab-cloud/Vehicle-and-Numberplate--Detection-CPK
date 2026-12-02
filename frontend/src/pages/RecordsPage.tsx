import {
  flexRender, getCoreRowModel, useReactTable, type ColumnDef, type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, Download, Trash2 } from "lucide-react";
import { useState } from "react";
import type { SightingOut } from "@/api/client";
import { exportCsvUrl, useDeleteAll, useSightings } from "@/api/hooks";
import { Pager } from "@/components/filters";
import {
  Button, Card, CardContent, CardHeader, CardTitle, Dialog, DialogClose, DialogContent, DialogTrigger,
  Empty, ErrorNote, Input, Label,
} from "@/components/ui";
import { fmtTime, label } from "@/lib/utils";

const num = (v: number | null | undefined) => (v == null ? "—" : v.toFixed(2));

// column id = backend sort key
const columns: ColumnDef<SightingOut>[] = [
  { id: "id", accessorKey: "id", header: "ID" },
  { id: "camera_id", accessorKey: "camera_id", header: "Camera" },
  { id: "track_id", accessorKey: "track_id", header: "Track" },
  { id: "type", accessorKey: "vehicle_type", header: "Type", cell: (c) => <span className="capitalize">{label(c.getValue<string>())}</span> },
  { id: "det_conf", accessorKey: "det_conf", header: "Det conf", cell: (c) => num(c.getValue<number>()) },
  { id: "plate", accessorKey: "plate_text", header: "Plate", cell: (c) => <span className="font-mono font-semibold">{c.getValue<string>() ?? "—"}</span> },
  { id: "plate_conf", accessorKey: "plate_conf", header: "Plate conf", cell: (c) => num(c.getValue<number | null>()) },
  { id: "color", accessorKey: "color", header: "Color", cell: (c) => c.getValue<string>() ?? "—" },
  { id: "shape", accessorKey: "shape", header: "Shape", enableSorting: false, cell: (c) => c.getValue<string>() ?? "—" },
  { id: "first_seen", accessorKey: "first_seen", header: "First seen", cell: (c) => fmtTime(c.getValue<string>()) },
  { id: "last_seen", accessorKey: "last_seen", header: "Last seen", cell: (c) => fmtTime(c.getValue<string>()) },
  { id: "crop", accessorKey: "crop_url", header: "Crop", enableSorting: false,
    cell: (c) => c.getValue<string>() ? <a className="text-accent underline" href={c.getValue<string>()} target="_blank" rel="noreferrer">view</a> : "—" },
];

export default function RecordsPage() {
  const [sorting, setSorting] = useState<SortingState>([{ id: "last_seen", desc: true }]);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const sort = sorting[0] ? `${sorting[0].desc ? "-" : ""}${sorting[0].id}` : undefined;
  const res = useSightings({ sort, page, page_size: pageSize });
  const table = useReactTable({
    data: res.data?.items ?? [], columns, state: { sorting }, manualSorting: true,
    onSortingChange: (u) => { setSorting(u); setPage(1); },
    getCoreRowModel: getCoreRowModel(), getRowId: (r) => String(r.id),
  });

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>All sightings {res.data && <span className="tabular text-muted-foreground">({res.data.total})</span>}</CardTitle>
          <div className="flex items-center gap-2">
            <select aria-label="Rows per page" className="h-8 rounded-md border border-border bg-card px-2 text-xs" value={pageSize}
              onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }}>
              {[25, 50, 100, 250].map((n) => <option key={n} value={n}>{n} / page</option>)}
            </select>
            <Button asChild variant="outline" size="sm"><a href={exportCsvUrl({ sort })} download><Download />CSV</a></Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          <ErrorNote error={res.error} />
          {res.data?.total === 0 ? <Empty>No records yet. Start a live run or check a photo.</Empty> : (
            <div className="overflow-auto rounded-md border border-border">
              <table className="w-full text-sm">
                <thead className="bg-card">
                  {table.getHeaderGroups().map((hg) => (
                    <tr key={hg.id} className="border-b border-border">
                      {hg.headers.map((h) => (
                        <th key={h.id} onClick={h.column.getToggleSortingHandler()}
                          className={`whitespace-nowrap px-3 py-2 text-left text-xs font-medium text-muted-foreground ${h.column.getCanSort() ? "cursor-pointer select-none" : ""}`}>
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
                <tbody className={res.isFetching ? "opacity-70" : ""}>
                  {table.getRowModel().rows.map((r) => (
                    <tr key={r.id} className="border-b border-border/60 last:border-0 hover:bg-muted/40">
                      {r.getVisibleCells().map((c) => <td key={c.id} className="whitespace-nowrap px-3 py-1.5 tabular">{flexRender(c.column.columnDef.cell, c.getContext())}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {res.data && <Pager page={page} pageSize={pageSize} total={res.data.total} onPage={setPage} />}
        </CardContent>
      </Card>
      <DangerZone />
    </div>
  );
}

function DangerZone() {
  const del = useDeleteAll();
  const [typed, setTyped] = useState("");
  const [open, setOpen] = useState(false);
  return (
    <Card className="border-destructive/40">
      <CardHeader><CardTitle className="text-destructive">Danger zone</CardTitle></CardHeader>
      <CardContent className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">Delete every stored sighting and its crop image. This cannot be undone.</p>
        <Dialog open={open} onOpenChange={(o) => { setOpen(o); setTyped(""); del.reset(); }}>
          <DialogTrigger asChild><Button variant="destructive" size="sm"><Trash2 />Delete all records</Button></DialogTrigger>
          <DialogContent title="Delete all records?" description="Every sighting and crop image will be removed permanently.">
            <form className="space-y-3" onSubmit={async (e) => {
              e.preventDefault();
              await del.mutateAsync().then(() => setOpen(false)).catch(() => null);
            }}>
              <Label htmlFor="confirm">Type <b className="font-mono text-foreground">DELETE</b> to confirm</Label>
              <Input id="confirm" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" autoFocus />
              <ErrorNote error={del.error} />
              <div className="flex justify-end gap-2">
                <DialogClose asChild><Button type="button" variant="outline">Cancel</Button></DialogClose>
                <Button type="submit" variant="destructive" disabled={typed !== "DELETE" || del.isPending}>
                  {del.isPending ? "Deleting…" : "Delete everything"}
                </Button>
              </div>
            </form>
          </DialogContent>
        </Dialog>
      </CardContent>
    </Card>
  );
}
