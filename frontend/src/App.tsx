import { Cpu, Database, Image, ListChecks, Search, Video } from "lucide-react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useHealth } from "@/api/hooks";
import { DeviceBadge } from "@/components/live";
import { cn } from "@/lib/utils";
import LivePage from "@/pages/LivePage";
import PhotoPage from "@/pages/PhotoPage";
import RecordsPage from "@/pages/RecordsPage";
import SearchPage from "@/pages/SearchPage";
import SystemPage from "@/pages/SystemPage";

const NAV = [
  { to: "/live", label: "Live", icon: Video },
  { to: "/photo", label: "Photo", icon: Image },
  { to: "/search", label: "Search", icon: Search },
  { to: "/records", label: "Records", icon: ListChecks },
  { to: "/system", label: "System", icon: Cpu },
];

function HealthDots() {
  const { data, isError } = useHealth();
  const dot = (ok: boolean | null, title: string) => (
    <span title={title} className={cn("size-2 rounded-full", ok == null ? "bg-muted-foreground" : ok ? "bg-success" : "bg-destructive")} />
  );
  if (isError) return <span className="text-xs text-destructive">backend unreachable</span>;
  return (
    <div className="flex items-center gap-2 text-xs text-muted-foreground">
      <Database className="size-3.5" />{dot(data ? data.db === "up" : null, `Database: ${data?.db ?? "…"}`)}
      <Cpu className="size-3.5" />{dot(data ? data.models_loaded : null, `Models: ${data?.models_state ?? "…"}`)}
      <Video className="size-3.5" />{dot(!data || data.streamer === "not_configured" ? null : data.streamer === "up", `Streamer: ${data?.streamer ?? "…"}`)}
    </div>
  );
}

export default function App() {
  return (
    <div className="flex min-h-full flex-col">
      <header className="sticky top-0 z-30 border-b border-border bg-background/90 backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] items-center gap-4 px-4 py-2">
          <div className="flex items-center gap-2 font-semibold">
            <span className="flex flex-col gap-0.5 rounded bg-muted px-1 py-1" aria-hidden>
              <span className="size-1.5 rounded-full bg-[#ef4444]" /><span className="size-1.5 rounded-full bg-[#f59e0b]" /><span className="size-1.5 rounded-full bg-[#22c55e]" />
            </span>
            <span className="hidden sm:inline">Karachi Smart Traffic AI</span>
            <span className="sm:hidden">KST</span>
          </div>
          <nav className="flex min-w-0 flex-1 gap-1 overflow-x-auto">
            {NAV.map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to}
                className={({ isActive }) => cn("flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm transition-colors",
                  isActive ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground")}>
                <Icon className="size-4" /><span className="hidden md:inline">{label}</span>
              </NavLink>
            ))}
          </nav>
          <div className="hidden items-center gap-3 lg:flex"><HealthDots /><DeviceBadge /></div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-[1600px] flex-1 px-4 py-4">
        <Routes>
          <Route path="/" element={<Navigate to="/live" replace />} />
          <Route path="/live" element={<LivePage />} />
          <Route path="/photo" element={<PhotoPage />} />
          <Route path="/search" element={<SearchPage />} />
          <Route path="/records" element={<RecordsPage />} />
          <Route path="/system" element={<SystemPage />} />
          <Route path="*" element={<Navigate to="/live" replace />} />
        </Routes>
      </main>
    </div>
  );
}
