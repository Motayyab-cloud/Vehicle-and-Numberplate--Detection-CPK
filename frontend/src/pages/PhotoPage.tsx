import { ImageUp, Loader2 } from "lucide-react";
import { useState } from "react";
import { usePhoto } from "@/api/hooks";
import { Badge, Card, CardContent, CardHeader, CardTitle, Empty, ErrorNote, Slider } from "@/components/ui";
import { cn, label, pct } from "@/lib/utils";

export default function PhotoPage() {
  const photo = usePhoto();
  const [vehicleConf, setVehicleConf] = useState(0.25);
  const [plateConf, setPlateConf] = useState(0.15);
  const [save, setSave] = useState(true);
  const [drag, setDrag] = useState(false);
  const [file, setFile] = useState<File | null>(null);

  const analyse = (f: File | null = file) => {
    if (f) photo.mutate({ file: f, vehicle_conf: vehicleConf, plate_conf: plateConf, save });
  };
  const pick = (f: File | undefined) => {
    if (!f) return;
    setFile(f);
    analyse(f);
  };
  const res = photo.data;

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
      <Card className="h-fit">
        <CardHeader><CardTitle>Photo check</CardTitle></CardHeader>
        <CardContent className="space-y-5">
          <p className="text-xs text-muted-foreground">Analyse a single photo: best for testing plate reading on a close-up car.</p>
          <label
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files[0]); }}
            className={cn("flex cursor-pointer flex-col items-center gap-2 rounded-lg border-2 border-dashed px-4 py-8 text-center text-sm transition-colors",
              drag ? "border-primary bg-primary/5" : "border-border hover:bg-muted")}>
            <ImageUp className="size-7 text-muted-foreground" />
            <span>Drop an image or <u>browse</u></span>
            <span className="text-xs text-muted-foreground">JPG, PNG, WebP</span>
            <input type="file" accept="image/*" className="sr-only" onChange={(e) => { pick(e.target.files?.[0]); e.target.value = ""; }} />
          </label>
          {file && <p className="truncate text-xs text-muted-foreground">{file.name}</p>}
          <Slider label="Vehicle" value={vehicleConf} onChange={setVehicleConf} onCommit={() => analyse()} min={0.05} max={0.9} />
          <Slider label="Plate OCR" value={plateConf} onChange={setPlateConf} onCommit={() => analyse()} min={0.05} max={0.9} />
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={save} onChange={(e) => setSave(e.target.checked)} className="accent-[var(--primary)]" />
            Save results to Records (camera KHI-PHOTO)
          </label>
          <ErrorNote error={photo.error} />
        </CardContent>
      </Card>

      <div className="min-w-0 space-y-4">
        {photo.isPending && (
          <div className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="size-4 animate-spin" />Analysing…</div>
        )}
        {!res && !photo.isPending && <Empty>Results appear here.</Empty>}
        {res && (
          <>
            {res.whole_image_fallback && (
              <div className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm text-warning">
                No vehicle detected, so the whole image was analysed as one vehicle.
              </div>
            )}
            <img src={res.annotated_jpeg_url} alt="Annotated photo" className={cn("w-full rounded-lg border border-border", photo.isPending && "opacity-50")} />
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {res.detections.map((d) => (
                <Card key={d.id}>
                  <CardContent className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-medium capitalize">#{d.id} {label(d.type)}</span>
                      <Badge>{pct(d.conf)}</Badge>
                    </div>
                    <div className="font-mono text-lg font-semibold">{d.plate ?? <span className="text-sm font-normal text-muted-foreground">plate not read</span>}</div>
                    <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
                      <dt className="text-muted-foreground">Plate conf</dt><dd className="tabular">{pct(d.plate_conf)}</dd>
                      <dt className="text-muted-foreground">Color</dt><dd>{d.color ?? "—"} {d.color_conf != null && <span className="text-muted-foreground">({pct(d.color_conf)})</span>}</dd>
                      <dt className="text-muted-foreground">Shape</dt><dd>{d.shape ?? "—"}</dd>
                      <dt className="text-muted-foreground">Plate found by</dt><dd>{d.plate_source ?? "—"}</dd>
                    </dl>
                  </CardContent>
                </Card>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
