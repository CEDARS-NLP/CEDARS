import { useEffect, useRef } from "react";

/**
 * NoteViewer — shows full note text with a target region highlighted.
 *
 * Used by both AnnotationsPage (sentence-level) and PatientReview (evidence-level).
 * Each "segment" represents a region of text. The one matching `targetId` is
 * highlighted and auto-scrolled into view.
 */

export interface NoteSegment {
  id: string;
  text: string;
  start_pos: number;
  end_pos: number;
  is_target: boolean;
  /** Additional targets in the same note (highlighted differently) */
  is_other_target?: boolean;
}

export interface NoteViewerContext {
  note_id: string;
  text: string;
  text_id: string;
  note_date: string | null;
  segments: NoteSegment[];
}

export default function NoteViewer({
  context,
  targetId,
}: {
  context: NoteViewerContext;
  targetId: string;
}) {
  const targetRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    targetRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [targetId]);

  return (
    <div
      className="max-h-72 overflow-y-auto text-[15px] leading-relaxed"
      style={{ fontFamily: "Georgia, 'Times New Roman', serif" }}
      role="region"
      aria-label="Clinical note context"
    >
      {context.segments.map((seg) => {
        const isTarget = seg.id === targetId;
        const isOtherTarget = seg.is_other_target && !isTarget;

        return (
          <span
            key={seg.id}
            ref={isTarget ? targetRef : undefined}
            className={
              isTarget
                ? "rounded-sm bg-accent/20 px-0.5 font-medium text-foreground outline outline-2 outline-accent/50"
                : isOtherTarget
                  ? "text-foreground/60 underline decoration-accent/40 decoration-1 underline-offset-2"
                  : "text-foreground/40"
            }
            aria-current={isTarget ? "true" : undefined}
          >
            {seg.text}{" "}
          </span>
        );
      })}
    </div>
  );
}
