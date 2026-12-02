import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, Label } from "@/components/ui";
import { cn, label } from "@/lib/utils";

export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function ChipSelect({
  title, options, value, onChange,
}: { title: string; options: string[]; value: string[]; onChange: (v: string[]) => void }) {
  const toggle = (o: string) => onChange(value.includes(o) ? value.filter((x) => x !== o) : [...value, o]);
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between">
        <Label>{title}</Label>
        {!!value.length && <button className="text-[11px] text-muted-foreground hover:text-foreground" onClick={() => onChange([])}>clear</button>}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {options.map((o) => (
          <button key={o} type="button" onClick={() => toggle(o)} aria-pressed={value.includes(o)}
            className={cn("rounded-full border px-2.5 py-1 text-xs capitalize transition-colors",
              value.includes(o) ? "border-primary bg-primary/15 text-foreground" : "border-border text-muted-foreground hover:text-foreground")}>
            {label(o)}
          </button>
        ))}
        {!options.length && <span className="text-xs text-muted-foreground">—</span>}
      </div>
    </div>
  );
}

export function Pager({
  page, pageSize, total, onPage,
}: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
      <span className="tabular">
        {total ? `${(page - 1) * pageSize + 1}–${Math.min(total, page * pageSize)} of ${total}` : "0 results"}
      </span>
      <div className="flex items-center gap-1">
        <Button variant="outline" size="icon" className="h-8 w-8" disabled={page <= 1} onClick={() => onPage(page - 1)} aria-label="Previous page"><ChevronLeft /></Button>
        <span className="tabular px-2">{page} / {pages}</span>
        <Button variant="outline" size="icon" className="h-8 w-8" disabled={page >= pages} onClick={() => onPage(page + 1)} aria-label="Next page"><ChevronRight /></Button>
      </div>
    </div>
  );
}
