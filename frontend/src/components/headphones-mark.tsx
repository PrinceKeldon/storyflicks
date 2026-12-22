// Headphones mark, used wherever storyflicks signals audio: the audiobook
// badge on cards and the fallback inside the orbit ring when a title has
// no cover yet. No emoji; the site draws its marks.

export default function HeadphonesMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true" focusable="false">
      <path
        d="M4 15v-3a8 8 0 0 1 16 0v3"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <rect x="2.5" y="13.5" width="4.5" height="7" rx="2" fill="currentColor" />
      <rect x="17" y="13.5" width="4.5" height="7" rx="2" fill="currentColor" />
    </svg>
  );
}
