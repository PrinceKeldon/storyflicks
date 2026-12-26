/** One item in a story's ordered reading sequence: an episode or a
 * front/back-matter section. The API adds `kind` to the existing
 * next/previous shapes so the reader can link to /read/... vs
 * /material/...; older payloads without `kind` are episodes. */
export type ReadingNavItem = {
  id: string;
  title: string;
  sequence_number?: number | null;
  kind?: "episode" | "material";
  section_type?: string;
  placement?: string;
};

export function readingNavHref(slug: string, item: ReadingNavItem): string {
  return item.kind === "material"
    ? `/stories/${slug}/material/${item.id}`
    : `/stories/${slug}/read/${item.id}`;
}

/** "Chapter 26. Epilogue" for a numbered item, plain title otherwise. */
export function readingNavDisplay(item: ReadingNavItem, sectionLabel: string): string {
  return typeof item.sequence_number === "number"
    ? `${sectionLabel} ${item.sequence_number}. ${item.title}`
    : item.title;
}
