import { Film, Radio, Server, Upload, Webcam } from "lucide-react";
import { useRef } from "react";
import type { SourcesOut, SourceType } from "@/api/client";
import { useUpload } from "@/api/hooks";
import { Button, ErrorNote, Input, Label, Select } from "@/components/ui";
import { cn } from "@/lib/utils";

export type SourceChoice = { type: SourceType; ref: string };

const TYPES: { type: SourceType; label: string; icon: typeof Radio }[] = [
  { type: "streamer", label: "Streamer", icon: Server },
  { type: "rtsp", label: "RTSP", icon: Radio },
  { type: "webcam", label: "Webcam", icon: Webcam },
  { type: "upload", label: "Upload", icon: Upload },
  { type: "demo", label: "Demo", icon: Film },
];

export function SourcePicker({
  sources, value, onChange, disabled,
}: { sources?: SourcesOut; value: SourceChoice; onChange: (v: SourceChoice) => void; disabled?: boolean }) {
  const upload = useUpload();
  const fileRef = useRef<HTMLInputElement>(null);
  const set = (p: Partial<SourceChoice>) => onChange({ ...value, ...p });
  const st = sources?.streamer;

  return (
    <fieldset disabled={disabled} className="space-y-3">
      <div className="grid grid-cols-5 gap-1 rounded-md bg-muted p-1" role="tablist" aria-label="Source">
        {TYPES.map(({ type, label, icon: Icon }) => (
          <button key={type} type="button" role="tab" aria-selected={value.type === type}
            onClick={() => onChange({ type, ref: defaultRef(type, sources) })}
            className={cn("flex flex-col items-center gap-0.5 rounded px-1 py-1.5 text-[11px] font-medium transition-colors",
              value.type === type ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}>
            <Icon className="size-4" />{label}
          </button>
        ))}
      </div>

      {value.type === "streamer" && (
        <div className="space-y-1.5">
          <Label>Streamer stream (Laptop S)</Label>
          {!st?.configured ? (
            <p className="text-xs text-muted-foreground">Set <code>STREAMER_API</code> in <code>.env</code> to list the streams of Laptop S.</p>
          ) : !st.reachable ? (
            <p className="text-xs text-destructive">{st.error}</p>
          ) : st.streams.length === 0 ? (
            <p className="text-xs text-muted-foreground">The Streamer has no streams.</p>
          ) : (
            <div className="space-y-1">
              {st.streams.map((s) => (
                <label key={s.name} className={cn("flex cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm",
                  value.ref === s.name ? "border-primary bg-primary/5" : "border-border hover:bg-muted")}>
                  <input type="radio" name="stream" className="sr-only" checked={value.ref === s.name} onChange={() => set({ ref: s.name })} />
                  <span className={cn("size-2 rounded-full", s.ready ? "bg-success" : "bg-muted-foreground")} title={s.ready ? "publishing" : "not ready"} />
                  <span className="font-medium">{s.name}</span>
                  <span className="ml-auto truncate text-xs text-muted-foreground">{s.ready ? "ready" : "not ready"}</span>
                </label>
              ))}
            </div>
          )}
        </div>
      )}

      {value.type === "rtsp" && (
        <div className="space-y-1.5">
          <Label htmlFor="rtsp">RTSP URL</Label>
          <Input id="rtsp" placeholder="rtsp://user:pass@192.168.1.60:8554/cctv" value={value.ref}
            onChange={(e) => set({ ref: e.target.value })} spellCheck={false} />
          <p className="text-[11px] text-muted-foreground">URL-encode special characters in passwords (@ → %40). The password is never stored.</p>
        </div>
      )}

      {value.type === "webcam" && (
        <div className="space-y-1.5">
          <Label htmlFor="cam">Webcam index</Label>
          <Input id="cam" type="number" min={0} max={10} value={value.ref} onChange={(e) => set({ ref: e.target.value })} />
        </div>
      )}

      {value.type === "upload" && (
        <div className="space-y-1.5">
          <Label>Video file</Label>
          {!!sources?.uploads.length && (
            <Select value={value.ref} onChange={(e) => set({ ref: e.target.value })}>
              <option value="">Choose an uploaded video…</option>
              {sources.uploads.map((u) => (
                <option key={u.upload_id} value={u.upload_id}>
                  {u.filename} · {u.frames} frames @ {u.fps} fps
                </option>
              ))}
            </Select>
          )}
          <input ref={fileRef} type="file" accept="video/*,.mkv,.ts" className="hidden"
            onChange={async (e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (!f) return;
              const u = await upload.mutateAsync(f).catch(() => null);
              if (u) set({ ref: u.upload_id });
            }} />
          <Button type="button" variant="outline" size="sm" className="w-full" onClick={() => fileRef.current?.click()} disabled={upload.isPending}>
            <Upload />{upload.isPending ? "Uploading…" : "Upload a video"}
          </Button>
          <ErrorNote error={upload.error} />
        </div>
      )}

      {value.type === "demo" && (
        <p className="text-xs text-muted-foreground">
          {sources?.demo_available ? "The included traffic scene (member1_outputs.zip)." : "member1_outputs.zip is missing."}
        </p>
      )}
    </fieldset>
  );
}

export function defaultRef(type: SourceType, sources?: SourcesOut): string {
  if (type === "webcam") return "0";
  if (type === "streamer") return sources?.streamer.streams.find((s) => s.ready)?.name ?? sources?.streamer.streams[0]?.name ?? "";
  if (type === "upload") return sources?.uploads[0]?.upload_id ?? "";
  return "";
}

export function canStart(v: SourceChoice, sources?: SourcesOut) {
  if (v.type === "demo") return !!sources?.demo_available;
  if (v.type === "webcam") return v.ref !== "";
  return v.ref.trim() !== "";
}
