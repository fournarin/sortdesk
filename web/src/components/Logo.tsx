// The sortdesk mark (docs/brand, PR #2): a conveyor belt bent into an S with parcels riding on it.
// The belt takes the text colour; the empty parcels take the colour of the bar behind it (the title bar and
// the sheets are both `--side`), so one component fits both themes.
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="7.75 7.5 48.5 49" className={className} aria-hidden="true">
      <path
        d="M52 12.5H22.5a9.75 9.75 0 0 0 0 19.5H41.5a9.75 9.75 0 0 1 0 19.5H12"
        fill="none"
        stroke="currentColor"
        strokeWidth={10}
      />
      <rect x={38.8} y={9.3} width={6.4} height={6.4} rx={1.28} fill="var(--side)" />
      <rect x={28.8} y={28.8} width={6.4} height={6.4} rx={1.28} fill="var(--acc)" />
      <rect x={18.8} y={48.3} width={6.4} height={6.4} rx={1.28} fill="var(--side)" />
    </svg>
  )
}

/** The mark as its own icon, then the name as plain text, so neither has to line up with the other's baseline. */
export function Logo({ className, nameClass = "" }: { className?: string; nameClass?: string }) {
  return (
    <span className={`inline-flex items-center gap-2 ${className ?? ""}`}>
      <LogoMark className="size-5 shrink-0" />
      <span className={`text-[15px] font-semibold tracking-tight ${nameClass}`}>sortdesk</span>
    </span>
  )
}
