import { useQuery } from "@tanstack/react-query";
import { Activity, ChevronDown } from "lucide-react";
import { api } from "@/api/client";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Badge } from "@/components/ui/badge";
import type {
  EventConfig,
  PipelineRun,
  ReviewProgress,
} from "@/projects/types";

export default function RunSelector({
  projectId,
  selectedConfigId,
  onSelectConfig,
  selectedRunId,
  onSelectRun,
}: {
  projectId: string;
  selectedConfigId: string | null;
  onSelectConfig: (id: string | null) => void;
  selectedRunId: string | null;
  onSelectRun: (id: string | null) => void;
}) {
  const { data: configs } = useQuery<EventConfig[]>({
    queryKey: ["event-configs", projectId],
    queryFn: () =>
      api.get<EventConfig[]>(`/projects/${projectId}/pipeline/events`),
  });

  const { data: runs } = useQuery<PipelineRun[]>({
    queryKey: ["pipeline-runs", projectId],
    queryFn: () =>
      api.get<PipelineRun[]>(`/projects/${projectId}/pipeline/runs`),
  });

  const completedRuns =
    runs?.filter(
      (r) =>
        r.event_config_id === selectedConfigId &&
        r.status.toLowerCase() === "completed"
    ) || [];

  const { data: progress } = useQuery<ReviewProgress>({
    queryKey: ["review-progress", selectedRunId],
    queryFn: () =>
      api.get<ReviewProgress>(
        `/projects/${projectId}/pipeline/runs/${selectedRunId}/review/progress`
      ),
    enabled: !!selectedRunId,
  });

  const handleConfigChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const value = e.target.value || null;
    onSelectConfig(value);
    onSelectRun(null);
  };

  const handleRunChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const value = e.target.value || null;
    onSelectRun(value);
  };

  const progressPct =
    progress && progress.total > 0
      ? (progress.reviewed / progress.total) * 100
      : 0;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <Activity className="h-4 w-4" />
          Review Pipeline Run
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          {/* Event config selector */}
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">
              Event Configuration
            </label>
            <div className="relative">
              <select
                value={selectedConfigId || ""}
                onChange={handleConfigChange}
                className="w-full appearance-none rounded-md border border-input bg-background px-3 py-2 pr-8 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              >
                <option value="">Select an event config...</option>
                {configs?.map((cfg) => (
                  <option key={cfg.id} value={cfg.id}>
                    {cfg.name}
                    {cfg.is_committed ? " (committed)" : " (draft)"}
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            </div>
          </div>

          {/* Run selector */}
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">
              Completed Run
            </label>
            <div className="relative">
              <select
                value={selectedRunId || ""}
                onChange={handleRunChange}
                disabled={!selectedConfigId}
                className="w-full appearance-none rounded-md border border-input bg-background px-3 py-2 pr-8 text-sm focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
              >
                <option value="">
                  {selectedConfigId
                    ? completedRuns.length === 0
                      ? "No completed runs"
                      : "Select a run..."
                    : "Select a config first"}
                </option>
                {completedRuns.map((run) => (
                  <option key={run.id} value={run.id}>
                    {run.run_type === "sample" ? "Sample" : "Full"} —{" "}
                    {run.total_patients} patients —{" "}
                    {new Date(run.created_at).toLocaleDateString()}
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            </div>
          </div>
        </div>

        {/* Review progress */}
        {selectedRunId && progress && (
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <p className="text-sm font-medium">Review Progress</p>
              <div className="flex items-center gap-2">
                <Badge variant="secondary" className="text-xs">
                  {progress.reviewed}/{progress.total} reviewed
                </Badge>
                {progress.pending > 0 && (
                  <Badge variant="outline" className="text-xs">
                    {progress.pending} pending
                  </Badge>
                )}
                {progress.skipped > 0 && (
                  <Badge variant="outline" className="text-xs text-muted-foreground">
                    {progress.skipped} skipped
                  </Badge>
                )}
              </div>
            </div>
            <Progress value={progressPct} className="h-2" />
          </div>
        )}
      </CardContent>
    </Card>
  );
}
