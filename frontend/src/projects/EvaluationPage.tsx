import { useState } from "react";
import { useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import WorkflowBreadcrumb from "@/components/WorkflowBreadcrumb";
import RunSelector from "@/projects/evaluation/RunSelector";
import PatientReview from "@/projects/evaluation/PatientReview";
import ReviewMetrics from "@/projects/evaluation/ReviewMetrics";
import type { EventConfig } from "@/projects/types";

export default function EvaluationPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const [selectedConfigId, setSelectedConfigId] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);

  const { data: configs } = useQuery<EventConfig[]>({
    queryKey: ["event-configs", projectId],
    queryFn: () => api.get<EventConfig[]>(`/projects/${projectId}/pipeline/events`),
  });

  const selectedConfig = configs?.find((c) => c.id === selectedConfigId);

  return (
    <div className="space-y-6">
      <WorkflowBreadcrumb currentStep="evaluation" projectId={projectId!} />

      <div>
        <h2 className="text-lg font-semibold text-foreground">Review Predictions</h2>
        <p className="text-sm text-muted-foreground">
          Review pipeline predictions, confirm or reject findings, and calibrate the confidence threshold.
        </p>
      </div>

      <RunSelector
        projectId={projectId!}
        selectedConfigId={selectedConfigId}
        onSelectConfig={(id) => setSelectedConfigId(id)}
        selectedRunId={selectedRunId}
        onSelectRun={(id) => setSelectedRunId(id)}
      />

      {selectedRunId && (
        <>
          <PatientReview projectId={projectId!} runId={selectedRunId} />

          <ReviewMetrics
            projectId={projectId!}
            runId={selectedRunId}
            config={selectedConfig}
          />
        </>
      )}
    </div>
  );
}
