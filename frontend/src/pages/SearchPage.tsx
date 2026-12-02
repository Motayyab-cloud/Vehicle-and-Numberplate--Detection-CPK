import { Car, Search } from "lucide-react";
import { useEffect, useState } from "react";
import type { SightingOut } from "@/api/client";
import { useFacets, useSightings, useSystem } from "@/api/hooks";
import { ChipSelect, Pager, useDebounced } from "@/components/filters";
import { Badge, Card, CardContent, Empty, ErrorNote, Input, Label, Slider } from "@/components/ui";
import { fmtTime, label, pct } from "@/lib/utils";

const PAGE_SIZE = 24;

export default function SearchPage() {
  const system = useSystem();
  const facets = useFacets();
  const [plate, setPlate] = useState("");
  const [strictness, setStrictness] = useState(0.6);
  const [types, setTypes] = useState<string[]>([]);
  const [colors, setColors] = useState<string[]>([]);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const q = {
    plate: useDebounced(plate), strictness: useDebounced(strictness, 200), types, colors,
    from: from ? new Date(from).toISOString() : undefined, to: to ? new Date(to).toISOString() : undefined,
    page, page_size: PAGE_SIZE,
  };
  useEffect(() => setPage(1), [q.plate, q.strictness, types, colors, from, to]);
  const res = useSightings(q);

  const typeOptions = [...new Set([...(system.data?.vehicle_types ?? []), ...(facets.data?.types ?? [])])];
  const colorOptions = system.data?.color_names ?? facets.data?.colors ?? [];

  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="grid gap-4 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <div className="space-y-1.5">
            <Label htmlFor="plate">Plate number (partial OK, e.g. BKA 492, KHI, 492)</Label>
            <div className="relative">
              <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input id="plate" className="pl-9 font-mono uppercase" value={plate} onChange={(e) => setPlate(e.target.value)} placeholder="BKA 492" autoFocus />
            </div>
          </div>
          <div>
            <Slider label="Plate match strictness" value={strictness} onChange={setStrictness} min={0.3} max={1} />
            <p className="mt-1 text-[11px] text-muted-foreground">Lower finds more OCR-garbled plates. O/0, B/8, S/5, I/1, Z/2, G/6 are treated alike.</p>
          </div>
          <ChipSelect title="Vehicle type" options={typeOptions} value={types} onChange={setTypes} />
          <ChipSelect title="Color" options={colorOptions} value={colors} onChange={setColors} />
          <div className="grid grid-cols-2 gap-3 md:col-span-2 md:max-w-md">
            <div className="space-y-1.5"><Label htmlFor="from">From</Label><Input id="from" type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
            <div className="space-y-1.5"><Label htmlFor="to">To</Label><Input id="to" type="datetime-local" value={to} onChange={(e) => setTo(e.target.value)} /></div>
          </div>
        </CardContent>
      </Card>

      <ErrorNote error={res.error} />
      {res.data && (
        <>
          <div className="text-sm"><b className="tabular">{res.data.total}</b> matching sightings</div>
          {res.data.items.length === 0 ? <Empty>No sightings match.</Empty> : (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {res.data.items.map((s) => <SightingCard key={s.id} s={s} />)}
            </div>
          )}
          <Pager page={page} pageSize={PAGE_SIZE} total={res.data.total} onPage={setPage} />
        </>
      )}
    </div>
  );
}

function SightingCard({ s }: { s: SightingOut }) {
  return (
    <Card className="overflow-hidden">
      <div className="flex gap-3 p-3">
        <div className="flex h-24 w-32 shrink-0 items-center justify-center overflow-hidden rounded-md bg-muted">
          {s.crop_url ? <img src={s.crop_url} alt={`Vehicle ${s.track_id}`} loading="lazy" className="h-full w-full object-cover" /> : <Car className="size-6 text-muted-foreground" />}
        </div>
        <div className="min-w-0 flex-1 space-y-1 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="truncate font-mono text-base font-semibold">{s.plate_text ?? <span className="text-sm font-normal text-muted-foreground">unread</span>}</span>
            {s.match != null && <Badge variant={s.match >= 0.999 ? "success" : "accent"}>match {pct(s.match)}</Badge>}
          </div>
          <div><span className="capitalize">{label(s.vehicle_type)}</span> ({pct(s.det_conf)}) · {s.color ?? "—"} · {s.shape ?? "—"}</div>
          <div className="text-muted-foreground">{s.camera_id} · track #{s.track_id}</div>
          <div className="text-muted-foreground">last seen {fmtTime(s.last_seen)}</div>
        </div>
      </div>
    </Card>
  );
}
