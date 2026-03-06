import { useState, useEffect, useCallback } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  XCircle,
  SkipForward,
  Loader2,
  FileText,
  ChevronDown,
  ChevronUp,
  PartyPopper,
  User,
} from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import type { EvidenceDetail, ReviewNextResponse } from "@/projects/types";

function highlightEvidence(
  fullText: string,
  evidences: EvidenceDetail[]
): JSX.Element {
  // Sort by start_pos to process in order
  const sorted = [...evidences]
    .filter((e) => e.start_pos >= 0 && e.end_pos <= fullText.length)
    .sort((a, b) => a.start_pos - b.start_pos);

  if (sorted.length === 0) {
    return <span>{fullText}</span>;
  }

  const parts: JSX.Element[] = [];
  let lastEnd = 0;

  sorted.forEach((ev, i) => {
    // Avoid overlapping highlights
    const start = Math.max(ev.start_pos, lastEnd);
    if (start > lastEnd) {
      parts.push(
        <span key={`text-${i}`}>{fullText.slice(lastEnd, start)}</span>
      );
    }
    if (start < ev.end_pos) {
      parts.push(
        <mark
          key={`mark-${i}`}
          className="bg-yellow-200 dark:bg-yellow-500/30 rounded px-0.5"
        >
          {fullText.slice(start, ev.end_pos)}
        </mark>
      );
      lastEnd = ev.end_pos;
    }
  });

  if (lastEnd < fullText.length) {
    parts.push(<span key="text-end">{fullText.slice(lastEnd)}</span>);
  }

  return <>{parts}</>;
}

function labelBadge(label: string | null) {
  if (!label) return <Badge variant="outline">Unknown</Badge>;
  const l = label.toLowerCase();
  if (l === "positive" || l === "yes" || l === "1") {
    return (
      <Badge className="bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300">
        {label}
      </Badge>
    );
  }
  if (l === "negative" || l === "no" || l === "0") {
    return (
      <Badge className="bg-red-100 text-red-800 dark:bg-red-500/20 dark:text-red-300">
        {label}
      </Badge>
    );
  }
  return <Badge variant="secondary">{label}</Badge>;
}

export default function PatientReview({
  projectId,
  runId,
}: {
  projectId: string;
  runId: string;
}) {
  const queryClient = useQueryClient();
  const [expandedNotes, setExpandedNotes] = useState<Set<string>>(new Set());

  const {
    data,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<ReviewNextResponse>({
    queryKey: ["review-next", runId],
    queryFn: () =>
      api.get<ReviewNextResponse>(
        `/projects/${projectId}/pipeline/runs/${runId}/review/next`
      ),
  });

  const reviewMutation = useMutation({
    mutationFn: ({
      annotationId,
      action,
    }: {
      annotationId: string;
      action: "confirm" | "reject" | "skip";
    }) =>
      api.post(
        `/projects/${projectId}/pipeline/runs/${runId}/review/${annotationId}`,
        { action }
      ),
    onSuccess: () => {
      setExpandedNotes(new Set());
      queryClient.invalidateQueries({ queryKey: ["review-progress", runId] });
      queryClient.invalidateQueries({ queryKey: ["run-metrics", runId] });
      refetch();
    },
  });

  const handleAction = useCallback(
    (action: "confirm" | "reject" | "skip") => {
      if (!data?.annotation) return;
      reviewMutation.mutate({ annotationId: data.annotation.id, action });
    },
    [data?.annotation, reviewMutation]
  );

  // Keyboard shortcuts
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (
        target.tagName === "INPUT" ||
        target.tagName === "TEXTAREA" ||
        target.tagName === "SELECT" ||
        target.isContentEditable
      ) {
        return;
      }
      if (reviewMutation.isPending) return;

      switch (e.key) {
        case "1":
          handleAction("confirm");
          break;
        case "2":
          handleAction("reject");
          break;
        case "3":
          handleAction("skip");
          break;
      }
    };

    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [handleAction, reviewMutation.isPending]);

  const toggleNote = (noteId: string) => {
    setExpandedNotes((prev) => {
      const next = new Set(prev);
      if (next.has(noteId)) {
        next.delete(noteId);
      } else {
        next.add(noteId);
      }
      return next;
    });
  };

  if (isLoading) {
    return (
      <Card>
        <CardContent className="flex items-center justify-center py-12">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          <span className="ml-2 text-sm text-muted-foreground">
            Loading next annotation...
          </span>
        </CardContent>
      </Card>
    );
  }

  // All reviewed (404 or empty response)
  if (isError || !data?.annotation) {
    const isAllDone =
      isError &&
      error instanceof Error &&
      (error.message.includes("404") || error.message.includes("No"));

    if (isAllDone || !data?.annotation) {
      return (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-12 space-y-3">
            <PartyPopper className="h-10 w-10 text-emerald-500" />
            <p className="text-lg font-semibold">All annotations reviewed!</p>
            <p className="text-sm text-muted-foreground">
              Check the metrics below for results.
            </p>
          </CardContent>
        </Card>
      );
    }

    return (
      <Card>
        <CardContent className="py-6">
          <p className="text-sm text-destructive">
            Error loading annotation: {(error as Error)?.message}
          </p>
        </CardContent>
      </Card>
    );
  }

  const { annotation, evidence, progress } = data;

  // Group evidence by note_id
  const noteGroups = new Map<string, EvidenceDetail[]>();
  for (const ev of evidence) {
    const key = ev.note_id;
    if (!noteGroups.has(key)) {
      noteGroups.set(key, []);
    }
    noteGroups.get(key)!.push(ev);
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center justify-between text-base">
          <div className="flex items-center gap-2">
            <User className="h-4 w-4" />
            Patient Review
            <span className="text-sm font-normal text-muted-foreground">
              {progress.reviewed + 1} of {progress.total}
            </span>
          </div>
          <div className="flex items-center gap-1.5 text-xs font-normal text-muted-foreground">
            <span>1=Confirm</span>
            <span>2=Reject</span>
            <span>3=Skip</span>
          </div>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        {/* Annotation summary */}
        <div className="rounded-lg border border-border p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <span className="text-sm font-medium font-mono">
                {annotation.patient_id}
              </span>
              {labelBadge(annotation.predicted_label)}
              {annotation.predicted_score != null && (
                <span className="text-sm text-muted-foreground font-mono">
                  Score: {annotation.predicted_score.toFixed(3)}
                </span>
              )}
            </div>
          </div>

          {annotation.predicted_reasoning && (
            <div className="rounded bg-muted/50 px-3 py-2">
              <p className="text-xs font-medium text-muted-foreground mb-1">
                LLM Reasoning
              </p>
              <p className="text-sm whitespace-pre-wrap">
                {annotation.predicted_reasoning}
              </p>
            </div>
          )}
        </div>

        {/* Evidence by note */}
        {noteGroups.size > 0 && (
          <div className="space-y-3">
            <p className="text-sm font-medium flex items-center gap-1.5">
              <FileText className="h-4 w-4" />
              Evidence ({evidence.length} excerpt
              {evidence.length !== 1 ? "s" : ""} from {noteGroups.size} note
              {noteGroups.size !== 1 ? "s" : ""})
            </p>

            {Array.from(noteGroups.entries()).map(([noteId, excerpts]) => {
              const isExpanded = expandedNotes.has(noteId);
              const firstExcerpt = excerpts[0];
              const hasFullText = firstExcerpt?.full_note_text != null;

              return (
                <div
                  key={noteId}
                  className="rounded-lg border border-border overflow-hidden"
                >
                  <div className="px-3 py-2 bg-muted/30">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <FileText className="h-3.5 w-3.5 text-muted-foreground" />
                        <span className="text-xs font-mono text-muted-foreground">
                          {firstExcerpt?.note_text_id || noteId}
                        </span>
                        {firstExcerpt?.note_date && (
                          <span className="text-xs text-muted-foreground">
                            {new Date(firstExcerpt.note_date).toLocaleDateString()}
                          </span>
                        )}
                      </div>
                      {hasFullText && (
                        <button
                          className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
                          onClick={() => toggleNote(noteId)}
                        >
                          {isExpanded ? (
                            <>
                              <ChevronUp className="h-3.5 w-3.5" />
                              Hide full note
                            </>
                          ) : (
                            <>
                              <ChevronDown className="h-3.5 w-3.5" />
                              View full note
                            </>
                          )}
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="px-3 py-2 space-y-2">
                    {/* Evidence excerpts */}
                    {excerpts.map((ev, i) => (
                      <div key={i} className="space-y-1">
                        <div className="flex items-center gap-2">
                          <Badge variant="outline" className="text-[10px]">
                            {ev.match_source}
                          </Badge>
                          {ev.match_pattern && (
                            <span className="text-[10px] font-mono text-muted-foreground">
                              {ev.match_pattern}
                            </span>
                          )}
                        </div>
                        <p className="text-sm bg-yellow-50 dark:bg-yellow-500/10 rounded px-2 py-1 border-l-2 border-yellow-400 dark:border-yellow-500/50">
                          {ev.text}
                        </p>
                      </div>
                    ))}

                    {/* Expanded full note with highlights */}
                    {isExpanded && firstExcerpt?.full_note_text && (
                      <div className="mt-3 border-t border-border pt-3">
                        <p className="text-xs font-medium text-muted-foreground mb-2">
                          Full Note Text
                        </p>
                        <div className="text-sm whitespace-pre-wrap font-mono text-xs leading-relaxed max-h-[400px] overflow-y-auto rounded bg-muted/30 p-3">
                          {highlightEvidence(
                            firstExcerpt.full_note_text,
                            excerpts
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Action buttons */}
        <div className="flex items-center gap-3 pt-2 border-t border-border">
          <Button
            className="gap-1.5 bg-emerald-600 hover:bg-emerald-700 dark:bg-emerald-600 dark:hover:bg-emerald-700"
            onClick={() => handleAction("confirm")}
            disabled={reviewMutation.isPending}
          >
            {reviewMutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <CheckCircle2 className="h-4 w-4" />
            )}
            Confirm (1)
          </Button>
          <Button
            variant="destructive"
            className="gap-1.5"
            onClick={() => handleAction("reject")}
            disabled={reviewMutation.isPending}
          >
            <XCircle className="h-4 w-4" />
            Reject (2)
          </Button>
          <Button
            variant="outline"
            className="gap-1.5"
            onClick={() => handleAction("skip")}
            disabled={reviewMutation.isPending}
          >
            <SkipForward className="h-4 w-4" />
            Skip (3)
          </Button>

          {reviewMutation.isError && (
            <p className="text-xs text-destructive ml-auto" role="alert">
              {(reviewMutation.error as Error).message}
            </p>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
