import { AlertTriangle, CheckCircle2, Loader2, XCircle } from "lucide-react";
import { useHealth, useSystem } from "@/api/hooks";
import { Badge, Card, CardContent, CardHeader, CardTitle, ErrorNote } from "@/components/ui";
import { label } from "@/lib/utils";

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[140px_minmax(0,1fr)] gap-3 border-b border-border/60 py-2 text-sm last:border-0">
      <dt className="text-muted-foreground">{k}</dt><dd className="min-w-0 break-words">{v}</dd>
    </div>
  );
}

const up = (ok: boolean | undefined, text: string) =>
  <Badge variant={ok ? "success" : ok === false ? "destructive" : "default"}>{text}</Badge>;

export default function SystemPage() {
  const sys = useSystem();
  const health = useHealth();
  const s = sys.data;
  const h = health.data;

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <ErrorNote error={sys.error} />
      <Card>
        <CardHeader><CardTitle>Compute device</CardTitle></CardHeader>
        <CardContent>
          {s && (
            <dl>
              <Row k="PyTorch (detector)" v={s.torch_summary} />
              <Row k="ONNX Runtime" v={<>{s.onnx_summary} {s.onnx_verified && <Badge variant="success">verified</Badge>}</>} />
              <Row k="GPU" v={s.gpu_name ? `${s.gpu_name} · ${s.gpu_mem_gb} GB · ${s.torch_device}` : "none"} />
              <Row k="KST_DEVICE" v={s.forced_device ?? "auto (GPU if usable)"} />
            </dl>
          )}
          {s?.onnx_fallback_reason && s.use_cuda && (
            <div className="mt-3 flex gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm text-warning">
              <AlertTriangle className="size-4 shrink-0" />Plate models are on CPU while the detector is on GPU: {s.onnx_fallback_reason}
            </div>
          )}
          <p className="mt-3 text-xs text-muted-foreground">Set <code>KST_DEVICE=cpu</code> to force CPU; <code>KST_ORT_LOG=1</code> shows ONNX Runtime's own log.</p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Health</CardTitle></CardHeader>
        <CardContent>
          {h && (
            <dl>
              <Row k="Database" v={up(h.db === "up", h.db)} />
              <Row k="Models" v={h.models_state === "loading"
                ? <span className="inline-flex items-center gap-1"><Loader2 className="size-3 animate-spin" />loading…</span>
                : up(h.models_loaded, h.models_state)} />
              <Row k="Streamer" v={up(h.streamer === "not_configured" ? undefined : h.streamer === "up", label(h.streamer))} />
              <Row k="DB writer" v={<span className="tabular font-mono text-xs">
                pending {String(h.db_writer.pending)} · written {String(h.db_writer.written)} · dropped {String(h.db_writer.dropped)}
                {h.db_writer.last_error ? <span className="block text-destructive">{String(h.db_writer.last_error)}</span> : null}
              </span>} />
            </dl>
          )}
          {s?.models_error && <div className="mt-2"><ErrorNote error={`Models failed to load: ${s.models_error}`} /></div>}
          {s?.models_load_seconds != null && <p className="mt-2 text-xs text-muted-foreground">Models loaded + warmed up in {s.models_load_seconds} s.</p>}
        </CardContent>
      </Card>

      <Card className="xl:col-span-2">
        <CardHeader><CardTitle>Models</CardTitle></CardHeader>
        <CardContent className="overflow-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-left text-xs text-muted-foreground">
              <th className="px-2 py-2 font-medium">Stage</th><th className="px-2 py-2 font-medium">Model</th><th className="px-2 py-2 font-medium">Status / provider</th>
            </tr></thead>
            <tbody>
              {s?.models.map((m) => (
                <tr key={m.stage} className="border-b border-border/60 align-top last:border-0">
                  <td className="whitespace-nowrap px-2 py-2 font-medium">{m.stage}</td>
                  <td className="px-2 py-2">
                    <code className="text-xs">{m.model}</code>
                    {!!m.classes?.length && <div className="mt-1 flex flex-wrap gap-1">{m.classes.map((c) => <Badge key={c} className="capitalize">{label(c)}</Badge>)}</div>}
                  </td>
                  <td className="px-2 py-2">
                    <span className="inline-flex items-start gap-1.5">
                      {m.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-destructive" />}
                      {m.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {s?.models_state === "loading" && <p className="mt-2 text-xs text-muted-foreground">Detector and plate models are still loading…</p>}
        </CardContent>
      </Card>

      <Card className="xl:col-span-2">
        <CardHeader><CardTitle>Thresholds and settings</CardTitle></CardHeader>
        <CardContent>
          <dl className="grid gap-x-8 md:grid-cols-2">
            {s && Object.entries(s.config).map(([k, v]) => <Row key={k} k={label(k)} v={<code className="text-xs">{JSON.stringify(v)}</code>} />)}
          </dl>
        </CardContent>
      </Card>
    </div>
  );
}
