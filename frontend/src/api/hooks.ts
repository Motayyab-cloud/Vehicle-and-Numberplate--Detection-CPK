import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  api, postForm, unwrap, type PhotoOut, type RunOut, type SourceType, type UploadOut,
} from "./client";

export const useHealth = () =>
  useQuery({
    queryKey: ["health"],
    queryFn: () => unwrap(api.GET("/api/health")),
    refetchInterval: 5000,
  });

export const useSystem = () =>
  useQuery({
    queryKey: ["system"],
    queryFn: () => unwrap(api.GET("/api/system")),
    // models load in the background after startup: poll until ready
    refetchInterval: (q) => (q.state.data?.models_state === "ready" ? false : 3000),
  });

export const useSources = () =>
  useQuery({
    queryKey: ["sources"],
    queryFn: () => unwrap(api.GET("/api/sources")),
    refetchInterval: 5000, // Streamer "ready" dots
  });

export const useRuns = () =>
  useQuery({ queryKey: ["runs"], queryFn: () => unwrap(api.GET("/api/runs")), refetchInterval: 4000 });

export function useStartRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      source: { type: SourceType; ref?: string | null };
      vehicle_conf: number; plate_conf: number; skip?: number | null;
    }) => unwrap(api.POST("/api/runs", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["runs"] }),
  });
}

export function useStopRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/api/runs/{run_id}", { params: { path: { run_id: id } } })),
    onSuccess: (run: RunOut) => {
      qc.setQueryData(["run", run.id], run);
      qc.invalidateQueries({ queryKey: ["runs"] });
      qc.invalidateQueries({ queryKey: ["sightings"] });
    },
  });
}

export const usePatchRun = () =>
  useMutation({
    mutationFn: ({ id, ...body }: { id: string; vehicle_conf?: number; plate_conf?: number }) =>
      unwrap(api.PATCH("/api/runs/{run_id}", { params: { path: { run_id: id } }, body })),
  });

export const useRun = (id: string | null, poll: boolean) =>
  useQuery({
    queryKey: ["run", id],
    enabled: !!id,
    queryFn: () => unwrap(api.GET("/api/runs/{run_id}", { params: { path: { run_id: id! } } })),
    refetchInterval: (q) =>
      poll && !["finished", "error"].includes(q.state.data?.status ?? "") ? 2000 : false,
  });

export function useUpload() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const f = new FormData();
      f.append("file", file);
      return postForm<UploadOut>("/api/uploads", f);
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sources"] }),
  });
}

export function usePhoto() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { file: File; vehicle_conf: number; plate_conf: number; save: boolean }) => {
      const f = new FormData();
      f.append("file", v.file);
      f.append("vehicle_conf", String(v.vehicle_conf));
      f.append("plate_conf", String(v.plate_conf));
      f.append("save", String(v.save));
      return postForm<PhotoOut>("/api/photo", f);
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sightings"] }),
  });
}

export type SightingQuery = {
  plate?: string; strictness?: number; types?: string[]; colors?: string[];
  camera_id?: string; from?: string; to?: string; sort?: string; page?: number; page_size?: number;
};

export function cleanQuery(q: SightingQuery) {
  return Object.fromEntries(
    Object.entries(q).filter(([, v]) => v !== "" && v != null && !(Array.isArray(v) && !v.length)),
  ) as SightingQuery;
}

export const useSightings = (q: SightingQuery) =>
  useQuery({
    queryKey: ["sightings", q],
    queryFn: () => unwrap(api.GET("/api/sightings", { params: { query: cleanQuery(q) } })),
    placeholderData: keepPreviousData,
  });

export const useFacets = () =>
  useQuery({ queryKey: ["sightings", "facets"], queryFn: () => unwrap(api.GET("/api/sightings/facets")) });

export function useDeleteAll() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/sightings", { body: { confirm: "DELETE" } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sightings"] }),
  });
}

export function exportCsvUrl(q: SightingQuery) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(cleanQuery({ ...q, page: undefined, page_size: undefined }))) {
    if (Array.isArray(v)) v.forEach((x) => p.append(k, x));
    else p.set(k, String(v));
  }
  const s = p.toString();
  return `/api/sightings/export.csv${s ? `?${s}` : ""}`;
}
