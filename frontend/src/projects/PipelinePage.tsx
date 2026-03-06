import { useState } from "react";
import { useParams, Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import WorkflowBreadcrumb from "@/components/WorkflowBreadcrumb";
import EventConfigSection from "@/projects/pipeline/EventConfigSection";
import RunSection from "@/projects/pipeline/RunSection";
import type { EventConfig, PipelineRun } from "@/projects/types";

export default function PipelinePage() {
  const { projectId } = useParams<{ projectId: string }>();
  const [selectedConfigId, setSelectedConfigId] = useState<string | null>(null);

  const { data: configs } = useQuery<EventConfig[]>({
    queryKey: ["event-configs", projectId],
    queryFn: () => api.get<EventConfig[]>(`/projects/${projectId}/pipeline/events`),
  });

  const { data: runs } = useQuery<PipelineRun[]>({
    queryKey: ["pipeline-runs", projectId],
    queryFn: () => api.get<PipelineRun[]>(`/projects/${projectId}/pipeline/runs`),
  });

  const selectedConfig = configs?.find((c) => c.id === selectedConfigId);

  // Find latest completed run for the selected config (for metrics)
  const completedRun = runs
    ?.filter(
      (r) => r.event_config_id === selectedConfigId && r.status.toLowerCase() === "completed"
    )
    .sort(
      (a, b) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    )[0];

  return (
    <div className="space-y-8">
      <WorkflowBreadcrumb currentStep="pipeline" projectId={projectId!} />

      <div>
        <h2 className="text-lg font-semibold text-foreground">
          Agentic Pipeline
        </h2>
        <p className="text-sm text-muted-foreground">
          Define clinical events, generate search patterns, run the pipeline on
          patient data, and review metrics.
        </p>
      </div>

      {/* 1. Event Configurations — always visible */}
      <EventConfigSection
        projectId={projectId!}
        selectedConfigId={selectedConfigId}
        onSelectConfig={setSelectedConfigId}
      />

      {/* 2. Run Section — visible when a config is selected */}
      {selectedConfig && (
        <>
          <hr className="border-border" />
          <RunSection projectId={projectId!} config={selectedConfig} />
        </>
      )}

      {/* 3. Link to review — visible when a completed run exists */}
      {selectedConfig && completedRun && (
        <>
          <hr className="border-border" />
          <div className="flex items-center gap-3">
            <p className="text-sm text-muted-foreground">
              Run completed with {completedRun.total_patients} patients.
            </p>
            <Link
              to={`/projects/${projectId}/evaluation`}
              className="text-sm font-medium text-primary hover:underline"
            >
              Review Results →
            </Link>
          </div>
        </>
      )}
    </div>
  );
}
