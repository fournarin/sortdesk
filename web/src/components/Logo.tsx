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

/** The mark stands in for the first letter, so the name reads "sortdesk" with the belt as its S. */
export function Logo({ className, nameClass = "" }: { className?: string; nameClass?: string }) {
  return (
    <span role="img" aria-label="sortdesk" className={`inline-flex items-baseline ${className ?? ""}`}>
      <LogoMark className="mr-[2px] size-[14px] shrink-0 -translate-y-px self-center" />
      <span aria-hidden="true" className={`text-[17px] font-semibold leading-none tracking-tight ${nameClass}`}>
        ortdesk
      </span>
    </span>
  )
}
