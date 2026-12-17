import { Loader2 } from "lucide-react";

export function Spinner({
  className = "h-4 w-4",
  label,
}: {
  className?: string;
  label?: string;
}) {
  const icon = (
    <Loader2 className={`animate-spin ${className}`} aria-hidden="true" />
  );
  if (label) {
    return (
      <span role="status" aria-label={label} className="inline-flex items-center">
        {icon}
      </span>
    );
  }
  return icon;
}

export function Skeleton({ className = "" }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={`animate-pulse rounded-md bg-slate-200/80 ${className}`}
    />
  );
}
