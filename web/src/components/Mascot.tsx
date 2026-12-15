// The assistant's face: an open parcel box with eyes. It only appears where the assistant speaks
// (the chat and the button that opens it), so the rest of the desk stays plain.
export function Mascot({ className = "size-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 40 40" className={`shrink-0 ${className}`} aria-hidden="true">
      <path d="M7 15 L20 10 L33 15 L33 31 Q33 34 30 34 L10 34 Q7 34 7 31 Z" fill="var(--acc)" />
      <path d="M7 15 L20 10 L33 15 L20 20 Z" fill="var(--acc-light)" />
      <path d="M7 15 L3 10.5 L16 6 L20 10 Z" fill="var(--acc-light)" />
      <path d="M33 15 L37 10.5 L24 6 L20 10 Z" fill="var(--acc-deep)" />
      <rect x="17.6" y="20" width="4.8" height="14" fill="var(--acc-deep)" opacity=".55" />
      <ellipse cx="14" cy="24.5" rx="1.9" ry="2.3" fill="#1b1206" />
      <ellipse cx="26" cy="24.5" rx="1.9" ry="2.3" fill="#1b1206" />
      <circle cx="14.6" cy="23.7" r=".6" fill="#fff" />
      <circle cx="26.6" cy="23.7" r=".6" fill="#fff" />
      <path d="M17.5 28.6 Q20 30.8 22.5 28.6" stroke="#1b1206" strokeWidth="1.5" fill="none" strokeLinecap="round" />
      <ellipse cx="11" cy="28.4" rx="1.7" ry="1" fill="#fff" opacity=".35" />
      <ellipse cx="29" cy="28.4" rx="1.7" ry="1" fill="#fff" opacity=".35" />
    </svg>
  )
}
