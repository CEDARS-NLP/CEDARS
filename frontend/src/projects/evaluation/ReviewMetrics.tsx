import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, Target, Lock } from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { EventConfig, RunMetrics } from "@/projects/types";

function pct(value: number | null): string {
  if (value == null) return "\u2014";
  return `${(value * 100).toFixed(1)}%`;
}

function metricColor(value: number | null): string {
  if (value == null) return "text-muted-foreground";
  if (value >= 0.8) return "text-emerald-600 dark:text-emerald-400";
  if (value >= 0.5) return "text-amber-600 dark:text-amber-400";
  return "text-red-600 dark:text-red-400";
}

export default function ReviewMetrics({
  projectId,
  runId,
  config,
}: {
  projectId: string;
  runId: string;
  config: EventConfig;
}) {
  const queryClient = useQueryClient();

  const { data: metrics, isLoading } = useQuery<RunMetrics>({
    queryKey: ["run-metrics", runId],
    queryFn: () =>
      api.get<RunMetrics>(
        `/projects/${projectId}/pipeline/runs/${runId}/metrics`
      ),
  });

  const applyThresholdMutation = useMutation({
    mutationFn: (threshold: number) =>
      api
        .put<EventConfig>(
          `/projects/${projectId}/pipeline/events/${config.id}`,
          { confidence_threshold: threshold }
        )
        .then(() =>
          api.post<EventConfig>(
            `/projects/${projectId}/pipeline/events/${config.id}/commit`,
            {}
          )
        ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["event-configs", projectId] });
    },
  });

  if (isLoading) {
    return (
      <Card>
        <CardContent className="py-6">
          <p className="text-sm text-muted-foreground">Loading metrics...</p>
        </CardContent>
      </Card>
    );
  }

  if (!metrics) return null;

  if (metrics.total_reviewed === 0) {
    return (
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-base">
            <BarChart3 className="h-4 w-4" />
            Review Metrics
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground">
            Review annotations above to see metrics here.
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <BarChart3 className="h-4 w-4" />
          Review Metrics
          <span className="text-sm font-normal text-muted-foreground">
            — {metrics.total_reviewed} annotations reviewed
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        {/* Precision / Recall / F1 */}
        <div className="grid grid-cols-3 gap-4">
          {(
            [
              ["Precision", metrics.precision],
              ["Recall", metrics.recall],
              ["F1 Score", metrics.f1],
            ] as const
          ).map(([label, value]) => (
            <div key={label} className="text-center">
              <p className={`text-2xl font-bold ${metricColor(value)}`}>
                {pct(value)}
              </p>
              <p className="text-xs text-muted-foreground">{label}</p>
            </div>
          ))}
        </div>

        {/* Confusion matrix */}
        <div className="space-y-2">
          <p className="text-sm font-medium">Confusion Matrix</p>
          <p className="text-xs text-muted-foreground">
            {metrics.total_reviewed} annotations reviewed
          </p>
          <div className="grid grid-cols-2 gap-1 max-w-[300px]">
            {/* TP */}
            <div className="rounded-tl-lg border border-emerald-200 bg-emerald-50 dark:border-emerald-500/30 dark:bg-emerald-500/10 p-3 text-center">
              <p className="text-lg font-bold text-emerald-700 dark:text-emerald-300">
                {metrics.tp}
              </p>
              <p className="text-xs text-emerald-600 dark:text-emerald-400">
                True Pos
              </p>
            </div>
            {/* FP */}
            <div className="rounded-tr-lg border border-red-200 bg-red-50 dark:border-red-500/30 dark:bg-red-500/10 p-3 text-center">
              <p className="text-lg font-bold text-red-700 dark:text-red-300">
                {metrics.fp}
              </p>
              <p className="text-xs text-red-600 dark:text-red-400">
                False Pos
              </p>
            </div>
            {/* FN */}
            <div className="rounded-bl-lg border border-amber-200 bg-amber-50 dark:border-amber-500/30 dark:bg-amber-500/10 p-3 text-center">
              <p className="text-lg font-bold text-amber-700 dark:text-amber-300">
                {metrics.fn}
              </p>
              <p className="text-xs text-amber-600 dark:text-amber-400">
                False Neg
              </p>
            </div>
            {/* TN */}
            <div className="rounded-br-lg border border-emerald-200 bg-emerald-50 dark:border-emerald-500/30 dark:bg-emerald-500/10 p-3 text-center">
              <p className="text-lg font-bold text-emerald-700 dark:text-emerald-300">
                {metrics.tn}
              </p>
              <p className="text-xs text-emerald-600 dark:text-emerald-400">
                True Neg
              </p>
            </div>
          </div>
        </div>

        {/* Suggested threshold */}
        {metrics.suggested_threshold != null && (
          <div className="rounded-lg border border-accent/30 bg-accent/5 px-4 py-3 space-y-2">
            <div className="flex items-center gap-2">
              <Target className="h-4 w-4 text-accent" />
              <p className="text-sm font-medium">
                Suggested Confidence Threshold:{" "}
                <span className="text-accent">
                  {metrics.suggested_threshold.toFixed(2)}
                </span>
              </p>
            </div>
            {!config.is_committed && (
              <Button
                size="sm"
                className="gap-1.5"
                onClick={() =>
                  applyThresholdMutation.mutate(metrics.suggested_threshold!)
                }
                disabled={applyThresholdMutation.isPending}
              >
                <Lock className="h-3.5 w-3.5" />
                {applyThresholdMutation.isPending
                  ? "Applying..."
                  : "Apply Threshold & Commit"}
              </Button>
            )}
            {config.is_committed && (
              <p className="text-xs text-muted-foreground">
                Config already committed with threshold{" "}
                {config.confidence_threshold ?? "none"}.
              </p>
            )}
            {applyThresholdMutation.isError && (
              <p className="text-xs text-destructive" role="alert">
                {(applyThresholdMutation.error as Error).message}
              </p>
            )}
          </div>
        )}

        {/* Score distribution */}
        {metrics.score_distribution.length > 0 && (
          <div className="space-y-2">
            <p className="text-sm font-medium">Score Distribution</p>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b text-muted-foreground">
                    <th className="py-1.5 px-2 text-right font-medium">Score</th>
                    <th className="py-1.5 px-2 text-left font-medium">Predicted</th>
                    <th className="py-1.5 px-2 text-left font-medium">Actual</th>
                  </tr>
                </thead>
                <tbody>
                  {metrics.score_distribution.map((row, i) => (
                    <tr key={i} className="border-b last:border-0">
                      <td className="py-1.5 px-2 text-right font-mono">
                        {row.score.toFixed(2)}
                      </td>
                      <td className="py-1.5 px-2">{row.predicted}</td>
                      <td className="py-1.5 px-2">{row.actual}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
