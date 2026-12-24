import { useState, useEffect, useCallback } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  XCircle,
  SkipForward,
  Loader2,
  ChevronLeft,
  ChevronRight,
  MoreHorizontal,
  PartyPopper,
  User,
} from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import NoteViewer, { type NoteViewerContext } from "@/components/NoteViewer";
import ReviewStatusStrip from "@/components/ReviewStatusStrip";
import type {
  AnnotationForReview,
  EvidenceDetail,
  ReviewProgress,
} from "@/projects/types";

// ── Types for the detail endpoint ────────────────────────────────

interface AnnotationDetail {
  annotation: AnnotationForReview;
  evidence: EvidenceDetail[];
}

// ── Helpers ──────────────────────────────────────────────────────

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
  if (l === "negative" || l === "no" || l === "0" || l === "no_match") {
    return (
      <Badge className="bg-red-100 text-red-800 dark:bg-red-500/20 dark:text-red-300">
        {label}
      </Badge>
    );
  }
  return <Badge variant="secondary">{label}</Badge>;
}

/**
 * Build NoteViewerContext from evidence for a single note.
 * Splits the full note text into segments: evidence matches become targets,
 * everything else becomes context text.
 */
function buildNoteContext(
  noteId: string,
  noteTextId: string | null,
  noteDate: string | null,
  fullText: string,
  evidences: EvidenceDetail[],
  currentEvidenceId: string,
): NoteViewerContext {
  // Sort evidence by position
  const sorted = [...evidences]
    .filter((e) => e.start_pos >= 0 && e.end_pos <= fullText.length)
    .sort((a, b) => a.start_pos - b.start_pos);

  const segments: NoteViewerContext["segments"] = [];
  let lastEnd = 0;

  sorted.forEach((ev, i) => {
    const evId = `${noteId}-ev-${i}`;
    const start = Math.max(ev.start_pos, lastEnd);

    // Gap text before this evidence
    if (start > lastEnd) {
      segments.push({
        id: `${noteId}-gap-${lastEnd}`,
        text: fullText.slice(lastEnd, start),
        start_pos: lastEnd,
        end_pos: start,
        is_target: false,
      });
    }

    // Evidence segment
    if (start < ev.end_pos) {
      segments.push({
        id: evId,
        text: fullText.slice(start, ev.end_pos),
        start_pos: start,
        end_pos: ev.end_pos,
        is_target: evId === currentEvidenceId,
        is_other_target: evId !== currentEvidenceId,
      });
      lastEnd = ev.end_pos;
    }
  });

  // Trailing text
  if (lastEnd < fullText.length) {
    segments.push({
      id: `${noteId}-tail`,
      text: fullText.slice(lastEnd),
      start_pos: lastEnd,
      end_pos: fullText.length,
      is_target: false,
    });
  }

  return {
    note_id: noteId,
    text: fullText,
    text_id: noteTextId ?? noteId,
    note_date: noteDate,
    segments,
  };
}

// ── Main Component ───────────────────────────────────────────────

export default function PatientReview({
  projectId,
  runId,
}: {
  projectId: string;
  runId: string;
}) {
  const queryClient = useQueryClient();
  const [currentIndex, setCurrentIndex] = useState(0);
  const [showStatusStrip, setShowStatusStrip] = useState(false);

  // 1. Load ALL annotations for this run
  const {
    data: annotations,
    isLoading: listLoading,
    refetch: refetchList,
  } = useQuery<AnnotationForReview[]>({
    queryKey: ["review-annotations", runId],
    queryFn: () =>
      api.get<AnnotationForReview[]>(
        `/projects/${projectId}/pipeline/runs/${runId}/review/annotations`
      ),
  });

  // 2. Load progress
  const { data: progress } = useQuery<ReviewProgress>({
    queryKey: ["review-progress", runId],
    queryFn: () =>
      api.get<ReviewProgress>(
        `/projects/${projectId}/pipeline/runs/${runId}/review/progress`
      ),
  });

  const current = annotations?.[currentIndex] ?? null;
  const total = annotations?.length ?? 0;

  // 3. Load detail (evidence + full note text) for current annotation
  const { data: detail, isLoading: detailLoading } = useQuery<AnnotationDetail>({
    queryKey: ["review-detail", current?.id],
    queryFn: () =>
      api.get<AnnotationDetail>(
        `/projects/${projectId}/pipeline/runs/${runId}/review/annotations/${current!.id}`
      ),
    enabled: !!current,
  });

  // Prefetch next annotation's detail
  useEffect(() => {
    if (!annotations || annotations.length <= 1) return;
    const nextAnno = annotations.find(
      (a, i) => i > currentIndex && a.review_status === "PENDING"
    );
    if (nextAnno) {
      queryClient.prefetchQuery({
        queryKey: ["review-detail", nextAnno.id],
        queryFn: () =>
          api.get<AnnotationDetail>(
            `/projects/${projectId}/pipeline/runs/${runId}/review/annotations/${nextAnno.id}`
          ),
      });
    }
  }, [annotations, currentIndex, queryClient, projectId, runId]);

  // Navigate to first pending on load
  useEffect(() => {
    if (annotations && annotations.length > 0) {
      const firstPending = annotations.findIndex(
        (a) => a.review_status === "PENDING"
      );
      if (firstPending >= 0) setCurrentIndex(firstPending);
    }
  }, [annotations]);

  // Submit review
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
    onSuccess: async () => {
      const { data: fresh } = await refetchList();
      queryClient.invalidateQueries({ queryKey: ["review-progress", runId] });
      queryClient.invalidateQueries({ queryKey: ["run-metrics", runId] });

      if (!fresh) return;

      // Auto-advance to next pending
      const nextIdx = fresh.findIndex(
        (a, i) => a.review_status === "PENDING" && i > currentIndex
      );
      if (nextIdx >= 0) {
        setCurrentIndex(nextIdx);
      } else {
        const firstPending = fresh.findIndex((a) => a.review_status === "PENDING");
        if (firstPending >= 0) setCurrentIndex(firstPending);
      }
    },
  });

  const handleAction = useCallback(
    (action: "confirm" | "reject" | "skip") => {
      if (!current) return;
      reviewMutation.mutate({ annotationId: current.id, action });
    },
    [current, reviewMutation]
  );

  // Navigation handlers
  const handlePrev = useCallback(() => {
    if (currentIndex > 0) setCurrentIndex((i) => i - 1);
  }, [currentIndex]);

  const handleNext = useCallback(() => {
    if (currentIndex < total - 1) setCurrentIndex((i) => i + 1);
  }, [currentIndex, total]);

  const handlePrevPage = useCallback(() => {
    setCurrentIndex((i) => Math.max(0, i - 10));
  }, []);

  const handleNextPage = useCallback(() => {
    setCurrentIndex((i) => Math.min(total - 1, i + 10));
  }, [total]);

  const handleFirst = useCallback(() => setCurrentIndex(0), []);
  const handleLast = useCallback(() => {
    if (total > 0) setCurrentIndex(total - 1);
  }, [total]);

  // Keyboard shortcuts
  useEffect(() => {
    function handleKey(e: KeyboardEvent) {
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement
      )
        return;
      if (reviewMutation.isPending) return;

      switch (e.key) {
        case "1":
          e.preventDefault();
          handleAction("confirm");
          break;
        case "2":
          e.preventDefault();
          handleAction("reject");
          break;
        case "3":
          e.preventDefault();
          handleAction("skip");
          break;
        case "ArrowLeft":
          e.preventDefault();
          if (e.shiftKey) handlePrevPage();
          else handlePrev();
          break;
        case "ArrowRight":
          e.preventDefault();
          if (e.shiftKey) handleNextPage();
          else handleNext();
          break;
        case "Home":
          e.preventDefault();
          handleFirst();
          break;
        case "End":
          e.preventDefault();
          handleLast();
          break;
      }
    }

    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [
    handleAction,
    handlePrev,
    handleNext,
    handlePrevPage,
    handleNextPage,
    handleFirst,
    handleLast,
    reviewMutation.isPending,
  ]);

  // Loading
  if (listLoading) {
    return (
      <Card>
        <CardContent className="py-8">
          <Skeleton className="h-5 w-64 mb-4" />
          <Skeleton className="h-40 w-full mb-4" />
          <Skeleton className="h-9 w-48" />
        </CardContent>
      </Card>
    );
  }

  // All done
  if (!annotations || annotations.length === 0) {
    return (
      <Card>
        <CardContent className="flex flex-col items-center justify-center py-12 space-y-3">
          <PartyPopper className="h-10 w-10 text-emerald-500" />
          <p className="text-lg font-semibold">No annotations to review</p>
          <p className="text-sm text-muted-foreground">
            Run the pipeline first to generate annotations.
          </p>
        </CardContent>
      </Card>
    );
  }

  const allReviewed = annotations.every((a) => a.review_status !== "PENDING");
  if (allReviewed) {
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

  if (!current) return null;

  // Build note contexts from evidence
  const evidence = detail?.evidence ?? [];
  const noteGroups = new Map<string, EvidenceDetail[]>();
  for (const ev of evidence) {
    if (!noteGroups.has(ev.note_id)) noteGroups.set(ev.note_id, []);
    noteGroups.get(ev.note_id)!.push(ev);
  }

  // First evidence ID for targeting in NoteViewer
  const firstEvidenceNoteId = evidence[0]?.note_id;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">
          {/* Nav line: Patient info · progress · ←[n/total]→ · strip toggle · shortcuts */}
          <div className="flex items-center gap-3 text-sm font-normal">
            <div className="flex items-center gap-2">
              <User className="h-4 w-4" />
              <span className="font-medium">
                Patient{" "}
                <span className="font-mono">{current.patient_id}</span>
              </span>
            </div>
            <span className="text-muted-foreground">&middot;</span>
            <span className="text-muted-foreground">
              {progress
                ? `${progress.reviewed}/${progress.total} reviewed`
                : ""}
            </span>
            <span className="text-muted-foreground">&middot;</span>

            {/* ← [n/total] → */}
            <div
              className="flex items-center gap-1"
              role="navigation"
              aria-label="Annotation navigation"
            >
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7"
                onClick={handlePrev}
                disabled={currentIndex === 0}
                aria-label="Previous annotation (←)"
              >
                <ChevronLeft className="h-4 w-4" />
              </Button>
              <span className="min-w-14 text-center font-medium tabular-nums text-foreground">
                {currentIndex + 1}/{total}
              </span>
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7"
                onClick={handleNext}
                disabled={currentIndex >= total - 1}
                aria-label="Next annotation (→)"
              >
                <ChevronRight className="h-4 w-4" />
              </Button>
            </div>

            <div className="flex-1" />

            {/* Status strip toggle */}
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              onClick={() => setShowStatusStrip((v) => !v)}
              aria-label="Toggle status strip"
            >
              <MoreHorizontal className="h-4 w-4" />
            </Button>

            {/* Shortcuts hint */}
            <span className="text-xs text-muted-foreground">
              1=Confirm 2=Reject 3=Skip ←→=Nav
            </span>
          </div>
        </CardTitle>
      </CardHeader>

      <CardContent className="space-y-4">
        {/* Status strip */}
        {showStatusStrip && (
          <ReviewStatusStrip
            items={annotations}
            currentIndex={currentIndex}
            onNavigate={setCurrentIndex}
          />
        )}

        {/* Divider */}
        <div className="border-t border-border" />

        {/* Annotation summary: label + score + reasoning */}
        <div className="rounded-lg border border-border p-4 space-y-3">
          <div className="flex items-center gap-3">
            {labelBadge(current.predicted_label)}
            {current.predicted_score != null && (
              <span className="text-sm text-muted-foreground font-mono">
                Score: {current.predicted_score.toFixed(3)}
              </span>
            )}
            <Badge
              variant="outline"
              className={
                current.review_status === "CONFIRMED"
                  ? "border-emerald-400 text-emerald-700 dark:border-emerald-600 dark:text-emerald-300"
                  : current.review_status === "REJECTED"
                    ? "border-red-400 text-red-700 dark:border-red-600 dark:text-red-300"
                    : current.review_status === "SKIPPED"
                      ? "border-muted-foreground/40 text-muted-foreground"
                      : "border-amber-400 text-amber-700 dark:border-amber-600 dark:text-amber-300"
              }
            >
              {current.review_status}
            </Badge>
          </div>

          {current.predicted_reasoning && (
            <div className="rounded bg-muted/50 px-3 py-2">
              <p className="text-xs font-medium text-muted-foreground mb-1">
                LLM Reasoning
              </p>
              <p className="text-sm whitespace-pre-wrap">
                {current.predicted_reasoning}
              </p>
            </div>
          )}
        </div>

        {/* Evidence + Full notes */}
        {detailLoading ? (
          <Skeleton className="h-40 w-full" />
        ) : (
          Array.from(noteGroups.entries()).map(([noteId, excerpts]) => {
            const first = excerpts[0];
            const fullText = first?.full_note_text;

            return (
              <div key={noteId} className="space-y-3">
                {/* Note header */}
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <span>
                    Note{" "}
                    <span className="font-mono font-medium text-foreground/70">
                      {first?.note_text_id || noteId}
                    </span>
                  </span>
                  {first?.note_date && (
                    <>
                      <span>&mdash;</span>
                      <span>
                        {new Date(first.note_date).toLocaleDateString()}
                      </span>
                    </>
                  )}
                  <span>&mdash;</span>
                  <span>
                    {excerpts.length} match{excerpts.length !== 1 ? "es" : ""}
                  </span>
                </div>

                {/* Evidence snippet (the "sentence") */}
                {excerpts.map((ev, i) => (
                  <div key={i} className="flex items-start gap-2">
                    <Badge variant="outline" className="text-[10px] mt-0.5 shrink-0">
                      {ev.match_source}
                    </Badge>
                    <p
                      className="text-[17px] leading-relaxed text-foreground"
                      style={{
                        fontFamily: "Georgia, 'Times New Roman', serif",
                      }}
                    >
                      <mark className="rounded-sm bg-amber-200 px-0.5 font-semibold text-amber-950 dark:bg-amber-500/30 dark:text-amber-100">
                        {ev.text}
                      </mark>
                    </p>
                  </div>
                ))}

                {/* Full note with evidence highlighted via shared NoteViewer */}
                {fullText && (
                  <NoteViewer
                    context={buildNoteContext(
                      noteId,
                      first?.note_text_id ?? null,
                      first?.note_date ?? null,
                      fullText,
                      excerpts,
                      noteId === firstEvidenceNoteId
                        ? `${noteId}-ev-0`
                        : `${noteId}-ev-0`
                    )}
                    targetId={`${noteId}-ev-0`}
                  />
                )}
              </div>
            );
          })
        )}

        {/* Action buttons */}
        <div className="flex items-center gap-3 pt-2 border-t border-border">
          <Button
            className="gap-1.5 bg-emerald-600 hover:bg-emerald-700 dark:bg-emerald-600 dark:hover:bg-emerald-700"
            onClick={() => handleAction("confirm")}
            disabled={reviewMutation.isPending || current.review_status !== "PENDING"}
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
            disabled={reviewMutation.isPending || current.review_status !== "PENDING"}
          >
            <XCircle className="h-4 w-4" />
            Reject (2)
          </Button>
          <Button
            variant="outline"
            className="gap-1.5"
            onClick={() => handleAction("skip")}
            disabled={reviewMutation.isPending || current.review_status !== "PENDING"}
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
