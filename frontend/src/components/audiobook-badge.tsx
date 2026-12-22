// The "Audiobook" sign shown on a story wherever it appears: cards,
// search results and the story page. Headphones mark, the word AUDIOBOOK
// and the total running time. A link on the story page (it jumps to the
// player); a plain sign on cards (the card itself is already a link).

import HeadphonesMark from "./headphones-mark";
import { formatClock } from "../lib/orbit/time";

export default function AudiobookBadge({
  totalDurationSeconds,
  href,
}: {
  totalDurationSeconds?: number | null;
  href?: string;
}) {
  const label = totalDurationSeconds
    ? `AUDIOBOOK · ${formatClock(totalDurationSeconds).toUpperCase()}`
    : "AUDIOBOOK";
  const inner = (
    <>
      <HeadphonesMark className="audiobook-badge-mark" />
      <span>{label}</span>
    </>
  );
  if (href) {
    return (
      <a href={href} className="audiobook-badge">
        {inner}
      </a>
    );
  }
  return <span className="audiobook-badge">{inner}</span>;
}
