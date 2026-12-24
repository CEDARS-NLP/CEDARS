import { useState, useEffect, useRef, useCallback } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Play,
  Square,
  RotateCcw,
  Clock,
  Loader2,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  SkipForward,
  ChevronRight,
  List,
} from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import type {
  EventConfig,
  PipelineRun,
  PatientTask,
  RunStats,
  BackgroundJobStatus,
} from "@/projects/types";

function statusBadge(status: string) {
  const s = status.toLowerCase();
  const map: Record<string, { variant: "default" | "secondary" | "outline" | "destructive"; className: string }> = {
    queued: { variant: "outline", className: "" },
    running: { variant: "secondary", className: "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300" },
    processing: { variant: "secondary", className: "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300" },
    completed: { variant: "secondary", className: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300" },
    failed: { variant: "destructive", className: "" },
    cancelled: { variant: "outline", className: "text-amber-700 dark:text-amber-400" },
    skipped: { variant: "outline", className: "text-muted-foreground" },
  };
  const style = map[s] || { variant: "outline" as const, className: "" };
  return (
    <Badge variant={style.variant} className={`text-xs ${style.className}`}>
      {s}
    </Badge>
  );
}

function statusIcon(status: string) {
  switch (status.toLowerCase()) {
    case "completed":
      return <CheckCircle2 className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />;
    case "failed":
      return <XCircle className="h-4 w-4 text-destructive" />;
    case "running":
    case "processing":
      return <Loader2 className="h-4 w-4 animate-spin text-amber-600 dark:text-amber-400" />;
    case "cancelled":
      return <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400" />;
    case "skipped":
      return <SkipForward className="h-4 w-4 text-muted-foreground" />;
    default:
      return <Clock className="h-4 w-4 text-muted-foreground" />;
  }
}

export default function RunSection({
  projectId,
  config,
}: {
  projectId: string;
  config: EventConfig;
}) {
  const queryClient = useQueryClient();
  const wsRef = useRef<WebSocket | null>(null);
  const [sampleSize, setSampleSize] = useState("50");
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null);
  const [taskPage, setTaskPage] = useState(0);
  const TASK_LIMIT = 25;

  // Runs for this event config
  const { data: runs } = useQuery<PipelineRun[]>({
    queryKey: ["pipeline-runs", projectId],
    queryFn: () => api.get<PipelineRun[]>(`/projects/${projectId}/pipeline/runs`),
  });

  const configRuns = runs?.filter((r) => r.event_config_id === config.id) || [];
  const activeRun = configRuns.find(
    (r) => r.status.toLowerCase() === "queued" || r.status.toLowerCase() === "running"
  );

  // Stats for active or expanded run
  const watchedRunId = activeRun?.id || expandedRunId;

  const { data: runStats } = useQuery<RunStats>({
    queryKey: ["run-stats", watchedRunId],
    queryFn: () =>
      api.get<RunStats>(`/projects/${projectId}/pipeline/runs/${watchedRunId}/stats`),
    enabled: !!watchedRunId,
    refetchInterval: activeRun ? 3000 : false,
  });

  // Patient tasks for expanded run
  const { data: tasks } = useQuery<PatientTask[]>({
    queryKey: ["run-tasks", expandedRunId, taskPage],
    queryFn: () =>
      api.get<PatientTask[]>(
        `/projects/${projectId}/pipeline/runs/${expandedRunId}/tasks?limit=${TASK_LIMIT}&offset=${taskPage * TASK_LIMIT}`
      ),
    enabled: !!expandedRunId,
  });

  // WebSocket for active run progress
  const activeRunId = activeRun?.id ?? null;
  useEffect(() => {
    if (!activeRunId) return;

    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(
      `${protocol}//${window.location.host}/ws/projects/${projectId}/jobs/${activeRunId}`
    );
    wsRef.current = ws;

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data) as BackgroundJobStatus;
      // Update run stats from WS progress
      if (msg.result_summary) {
        queryClient.setQueryData<RunStats>(
          ["run-stats", activeRunId],
          (old) => {
            if (!old) return old;
            const s = msg.result_summary as Record<string, number>;
            return {
              ...old,
              completed: s.completed ?? old.completed,
              failed: s.failed ?? old.failed,
              progress_pct: msg.progress ?? old.progress_pct,
            };
          }
        );
      }
      if (["completed", "cancelled", "failed"].includes(msg.status.toLowerCase())) {
        queryClient.invalidateQueries({ queryKey: ["pipeline-runs", projectId] });
        queryClient.invalidateQueries({ queryKey: ["run-stats", activeRunId] });
      }
    };

    ws.onerror = () => {
      /* non-fatal */
    };

    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [activeRunId, projectId, queryClient]);


  const runSampleMutation = useMutation({
    mutationFn: () =>
      api.post<PipelineRun>(
        `/projects/${projectId}/pipeline/events/${config.id}/run-sample`,
        { sample_size: parseInt(sampleSize) || 50 }
      ),
    onSuccess: (run) => {
      queryClient.invalidateQueries({ queryKey: ["pipeline-runs", projectId] });
      setExpandedRunId(run.id);
    },
  });

  const runFullMutation = useMutation({
    mutationFn: () =>
      api.post<PipelineRun>(
        `/projects/${projectId}/pipeline/events/${config.id}/run-full`,
        {}
      ),
    onSuccess: (run) => {
      queryClient.invalidateQueries({ queryKey: ["pipeline-runs", projectId] });
      setExpandedRunId(run.id);
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (runId: string) =>
      api.post(`/projects/${projectId}/pipeline/runs/${runId}/cancel`, {}),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["pipeline-runs", projectId] });
    },
  });

  const retryFailedMutation = useMutation({
    mutationFn: (runId: string) =>
      api.post<{ retried_count: number }>(
        `/projects/${projectId}/pipeline/runs/${runId}/retry-failed`,
        {}
      ),
    onSuccess: (_data, runId) => {
      queryClient.invalidateQueries({ queryKey: ["pipeline-runs", projectId] });
      queryClient.invalidateQueries({ queryKey: ["run-stats", runId] });
      queryClient.invalidateQueries({ queryKey: ["run-tasks", runId] });
    },
  });

  const handleToggleExpand = useCallback(
    (runId: string) => {
      setExpandedRunId((prev) => (prev === runId ? null : runId));
      setTaskPage(0);
    },
    []
  );

  const isRunning = !!activeRun;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <Play className="h-4 w-4" />
          Pipeline Runs
          <span className="text-sm font-normal text-muted-foreground">
            — {config.name}
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {/* Run controls */}
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1.5">
            <Label className="text-xs">Sample Size</Label>
            <Input
              type="number"
              min={1}
              max={500}
              value={sampleSize}
              onChange={(e) => setSampleSize(e.target.value)}
              className="w-24 h-8 text-sm"
              disabled={isRunning}
            />
          </div>
          <Button
            variant="outline"
            size="sm"
            className="gap-1.5"
            onClick={() => runSampleMutation.mutate()}
            disabled={isRunning || runSampleMutation.isPending}
          >
            {runSampleMutation.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            Run Sample
          </Button>
          <Button
            size="sm"
            className="gap-1.5"
            onClick={() => runFullMutation.mutate()}
            disabled={isRunning || !config.is_committed || runFullMutation.isPending}
            title={!config.is_committed ? "Commit the config before running full pipeline" : ""}
          >
            {runFullMutation.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            Run Full
          </Button>
          {!config.is_committed && (
            <p className="text-xs text-muted-foreground">
              Commit the config to enable full runs.
            </p>
          )}
        </div>

        {(runSampleMutation.isError || runFullMutation.isError) && (
          <p className="text-xs text-destructive" role="alert">
            {((runSampleMutation.error || runFullMutation.error) as Error)?.message}
          </p>
        )}

        {/* Active run progress */}
        {activeRun && runStats && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 dark:border-amber-500/30 dark:bg-amber-500/10 space-y-3">
            <div className="flex items-center justify-between">
              <div className="space-y-0.5">
                <p className="text-sm font-medium text-amber-900 dark:text-amber-200">
                  {activeRun.run_type === "sample" ? "Sample" : "Full"} run in
                  progress...
                </p>
                <p className="text-xs text-amber-700 dark:text-amber-300">
                  {runStats.completed + runStats.failed}/{runStats.total} patients
                  processed
                </p>
              </div>
              <Button
                variant="outline"
                size="sm"
                className="gap-1.5 border-amber-300 text-amber-800 hover:bg-amber-100 dark:border-amber-500/50 dark:text-amber-200 dark:hover:bg-amber-500/20"
                onClick={() => cancelMutation.mutate(activeRun.id)}
                disabled={cancelMutation.isPending}
              >
                <Square className="h-3 w-3" />
                {cancelMutation.isPending ? "Cancelling..." : "Cancel"}
              </Button>
            </div>
            <Progress value={runStats.progress_pct} className="h-1.5" />
            {/* Stats cards */}
            <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
              {(
                [
                  ["Total", runStats.total, ""],
                  ["Queued", runStats.queued, ""],
                  ["Processing", runStats.processing, "text-amber-700 dark:text-amber-300"],
                  ["Completed", runStats.completed, "text-emerald-700 dark:text-emerald-300"],
                  ["Failed", runStats.failed, "text-destructive"],
                  ["Skipped", runStats.skipped, "text-muted-foreground"],
                ] as const
              ).map(([label, value, color]) => (
                <div key={label} className="text-center">
                  <p className={`text-lg font-semibold ${color}`}>{value}</p>
                  <p className="text-xs text-muted-foreground">{label}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Run history */}
        {configRuns.length > 0 && (
          <div className="space-y-2">
            <p className="text-sm font-medium flex items-center gap-1.5">
              <List className="h-4 w-4" />
              Run History
            </p>
            {configRuns.map((run) => {
              const isExpanded = expandedRunId === run.id;
              const isActive = run.status.toLowerCase() === "queued" || run.status.toLowerCase() === "running";

              return (
                <div key={run.id} className="rounded-lg border border-border">
                  <button
                    className="w-full flex items-center gap-3 px-3 py-2 text-left hover:bg-muted/50 transition-colors"
                    onClick={() => handleToggleExpand(run.id)}
                  >
                    <ChevronRight
                      className={`h-4 w-4 transition-transform ${
                        isExpanded ? "rotate-90" : ""
                      }`}
                    />
                    {statusIcon(run.status)}
                    <span className="text-sm font-medium">
                      {run.run_type === "sample" ? "Sample" : "Full"} Run
                    </span>
                    {statusBadge(run.status)}
                    <span className="text-xs text-muted-foreground ml-auto">
                      {run.total_patients} patients
                      {run.sample_size != null && ` (sample: ${run.sample_size})`}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {new Date(run.created_at).toLocaleString()}
                    </span>
                  </button>

                  {isExpanded && (
                    <div className="border-t border-border px-3 py-3 space-y-3">
                      {/* Run-level stats */}
                      {!isActive && runStats && watchedRunId === run.id && (
                        <div className="grid grid-cols-3 gap-2 sm:grid-cols-6 text-center">
                          {(
                            [
                              ["Total", runStats.total],
                              ["Queued", runStats.queued],
                              ["Processing", runStats.processing],
                              ["Completed", runStats.completed],
                              ["Failed", runStats.failed],
                              ["Skipped", runStats.skipped],
                            ] as const
                          ).map(([label, value]) => (
                            <div key={label}>
                              <p className="text-sm font-semibold">{value}</p>
                              <p className="text-xs text-muted-foreground">{label}</p>
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Error message */}
                      {run.error_message && (
                        <p className="text-xs text-destructive">{run.error_message}</p>
                      )}

                      {/* Action buttons */}
                      {!isActive && (
                        <div className="flex gap-2">
                          {runStats && runStats.failed > 0 && (
                            <Button
                              variant="outline"
                              size="sm"
                              className="gap-1.5"
                              onClick={() => retryFailedMutation.mutate(run.id)}
                              disabled={retryFailedMutation.isPending}
                            >
                              <RotateCcw className="h-3.5 w-3.5" />
                              {retryFailedMutation.isPending
                                ? "Retrying..."
                                : `Retry ${runStats.failed} Failed`}
                            </Button>
                          )}
                        </div>
                      )}

                      {/* Patient tasks table */}
                      {tasks && tasks.length > 0 && (
                        <div className="overflow-x-auto">
                          <table className="w-full text-xs">
                            <thead>
                              <tr className="border-b text-muted-foreground">
                                <th className="py-1.5 px-2 text-left font-medium">
                                  Patient
                                </th>
                                <th className="py-1.5 px-2 text-left font-medium">
                                  Status
                                </th>
                                <th className="py-1.5 px-2 text-left font-medium">
                                  Finding
                                </th>
                                <th className="py-1.5 px-2 text-right font-medium">
                                  Score
                                </th>
                                <th className="py-1.5 px-2 text-right font-medium">
                                  Notes
                                </th>
                                <th className="py-1.5 px-2 text-left font-medium">
                                  Error
                                </th>
                              </tr>
                            </thead>
                            <tbody>
                              {tasks.map((task) => (
                                <tr
                                  key={task.id}
                                  className="border-b last:border-0 hover:bg-muted/30"
                                >
                                  <td className="py-1.5 px-2 font-mono">
                                    {task.patient_id}
                                  </td>
                                  <td className="py-1.5 px-2">
                                    {statusBadge(task.status)}
                                  </td>
                                  <td className="py-1.5 px-2">
                                    {task.finding_label || "—"}
                                  </td>
                                  <td className="py-1.5 px-2 text-right font-mono">
                                    {task.predicted_score != null
                                      ? task.predicted_score.toFixed(2)
                                      : "—"}
                                  </td>
                                  <td className="py-1.5 px-2 text-right">
                                    {task.notes_matched}/{task.notes_searched}
                                  </td>
                                  <td className="py-1.5 px-2 text-destructive max-w-[200px] truncate">
                                    {task.error_message || ""}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                          {/* Pagination */}
                          <div className="flex items-center justify-between pt-2">
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={taskPage === 0}
                              onClick={() => setTaskPage((p) => p - 1)}
                            >
                              Previous
                            </Button>
                            <span className="text-xs text-muted-foreground">
                              Page {taskPage + 1}
                            </span>
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={tasks.length < TASK_LIMIT}
                              onClick={() => setTaskPage((p) => p + 1)}
                            >
                              Next
                            </Button>
                          </div>
                        </div>
                      )}

                      {tasks && tasks.length === 0 && (
                        <p className="text-xs text-muted-foreground">
                          No patient tasks yet.
                        </p>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {configRuns.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No runs yet. Start a sample run to test the pipeline.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
