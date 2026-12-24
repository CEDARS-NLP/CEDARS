/**
 * ReviewStatusStrip — colored dots showing review status for a list of items.
 *
 * Shared between AnnotationsPage and PatientReview (EvaluationPage).
 */

export interface StatusItem {
  id: string;
  review_status: string;
}

/** Map review_status values to dot colors. */
function dotColor(status: string): string {
  const s = status.toLowerCase();
  if (s === "reviewed" || s === "confirmed") return "bg-emerald-500";
  if (s === "rejected") return "bg-red-500";
  if (s === "skipped") return "bg-muted-foreground/40";
  // pending / unreviewed
  return "bg-amber-400";
}

export default function ReviewStatusStrip<T extends StatusItem>({
  items,
  currentIndex,
  onNavigate,
}: {
  items: T[];
  currentIndex: number;
  onNavigate: (index: number) => void;
}) {
  return (
    <div
      className="flex flex-wrap gap-1 rounded-md border border-border bg-muted/50 px-3 py-2"
      role="navigation"
      aria-label="Review status overview"
    >
      {items.map((item, i) => {
        const isCurrent = i === currentIndex;
        return (
          <button
            key={item.id}
            onClick={() => onNavigate(i)}
            className={`h-3 w-3 rounded-full transition-all ${dotColor(item.review_status)} ${
              isCurrent
                ? "ring-2 ring-accent ring-offset-1 ring-offset-background"
                : "hover:ring-1 hover:ring-border"
            }`}
            aria-label={`Item ${i + 1}: ${item.review_status}`}
            aria-current={isCurrent ? "true" : undefined}
          />
        );
      })}
    </div>
  );
}
