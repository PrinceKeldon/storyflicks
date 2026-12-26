"use client";
import { failureMessage } from "@/lib/api-client";
import { readingNavDisplay, readingNavHref, type ReadingNavItem } from "@/lib/reading-nav";
import { getSupabaseBrowserClient } from "@/lib/supabase";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import ReactionPanel from "../../react/[episodeId]/reaction-panel";

type RunFormatting = { color?: string; highlight?: string; fontSizePt?: number; fontFamily?: string; smallCaps?: boolean; allCaps?: boolean };
type ContentRun = { text: string; bold?: boolean; italic?: boolean; underline?: boolean; strike?: boolean; superscript?: boolean; subscript?: boolean; formatting?: RunFormatting };
type Block = {
  type?: string;
  text?: string;
  content?: string;
  bold?: boolean;
  italic?: boolean;
  indent?: number;
  indentLeft?: number;
  indentRight?: number;
  indentFirstLine?: number;
  indentHanging?: number;
  spacingBefore?: number;
  spacingAfter?: number;
  lineSpacing?: number;
  lineSpacingMode?: "auto" | "exact" | "atLeast";
  align?: "left" | "center" | "right" | "justify";
  pageBreakBefore?: boolean;
  sectionTitle?: boolean;
  runs?: ContentRun[];
};
type Payload = {
  story: { title: string; slug: string; completion_status?: string; section_label?: string; section_label_plural?: string };
  material: { title: string; section_type: string; placement: string; content: unknown };
  // Absent on an older API (no navigation); null when this is the last item.
  next_item?: ReadingNavItem | null;
  previous_item?: ReadingNavItem | null;
};

// Same shape the episode reader receives for a locked chapter: a numbered
// back-matter item (the Epilogue) is locked exactly like a chapter.
type AccessGate = {
  code: string;
  section_label?: string;
  section_label_plural?: string;
  message: string;
  required_action?: string;
  previous_episode?: { id: string; title: string; sequence_number: number };
  locked_episode?: { id: string; title: string; sequence_number: number };
};

function blocksOf(value: unknown): Block[] {
  let parsed = value;
  if (typeof value === "string") {
    try { parsed = JSON.parse(value); }
    catch { return value.split(/\r?\n/).map((text) => ({ type: "paragraph", text })); }
  }
  if (Array.isArray(parsed)) return parsed as Block[];
  if (parsed && typeof parsed === "object" && Array.isArray((parsed as { blocks?: unknown }).blocks)) {
    return (parsed as { blocks: Block[] }).blocks;
  }
  return [];
}

function blockText(block: Block) {
  if (typeof block.text === "string") return block.text;
  if (typeof block.content === "string") return block.content;
  return "";
}

function renderRuns(block: Block): ReactNode {
  if (!block.runs?.length) {
    const text = blockText(block);
    return block.bold && block.italic ? <strong><em>{text}</em></strong> : block.bold ? <strong>{text}</strong> : block.italic ? <em>{text}</em> : text;
  }
  return block.runs.map((run, index) => {
    let node: ReactNode = run.text;
    if (run.superscript) node = <sup>{node}</sup>;
    if (run.subscript) node = <sub>{node}</sub>;
    if (run.underline) node = <u>{node}</u>;
    if (run.strike) node = <s>{node}</s>;
    if (run.italic) node = <em>{node}</em>;
    if (run.bold) node = <strong>{node}</strong>;
    const formatting = run.formatting;
    return <span key={index} style={{
      color: formatting?.color,
      backgroundColor: formatting?.highlight?.toLowerCase(),
      fontSize: typeof formatting?.fontSizePt === "number" ? formatting.fontSizePt + "pt" : undefined,
      fontFamily: formatting?.fontFamily,
      fontVariant: formatting?.smallCaps ? "small-caps" : undefined,
      textTransform: formatting?.allCaps ? "uppercase" : undefined,
    }}>{node}</span>;
  });
}

function manuscriptBlockStyle(block: Block) {
  const legacyIndent = typeof block.indent === "number" ? block.indent * 0.75 : 0;
  return {
    marginLeft: typeof block.indentLeft === "number" ? block.indentLeft + "em" : undefined,
    marginRight: typeof block.indentRight === "number" ? block.indentRight + "em" : undefined,
    textIndent: typeof block.indentFirstLine === "number" ? block.indentFirstLine + "em" : typeof block.indentHanging === "number" ? "-" + block.indentHanging + "em" : legacyIndent ? legacyIndent + "em" : undefined,
    textAlign: block.align,
    marginTop: typeof block.spacingBefore === "number" ? block.spacingBefore + "pt" : undefined,
    marginBottom: typeof block.spacingAfter === "number" ? block.spacingAfter + "pt" : undefined,
    lineHeight: 1.6,
    breakBefore: block.pageBreakBefore ? "page" as const : undefined,
  };
}

export default function MaterialReadingRoom({ slug, materialId }: { slug: string; materialId: string }) {
  const [data, setData] = useState<Payload | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState<"loading" | "signed-out" | "ready" | "locked" | "error">("loading");
  const [accessGate, setAccessGate] = useState<AccessGate | null>(null);
  const [showContribution, setShowContribution] = useState(false);
  const [isTransitioning, setIsTransitioning] = useState(false);
  const router = useRouter();

  useEffect(() => {
    const api = process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "");
    if (!api) { setError("Reading is not configured."); setStatus("error"); return; }
    (async () => {
      try {
        // Most sections are public, but a numbered one (the Epilogue) is
        // locked like a chapter — send the reader's token when signed in
        // so the API can tell a locked chapter from a public section.
        const supabase = getSupabaseBrowserClient();
        const { data: { session } } = supabase ? await supabase.auth.getSession() : { data: { session: null } };
        const headers: Record<string, string> = session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {};
        const response = await fetch(api + "/stories/" + encodeURIComponent(slug) + "/materials/" + encodeURIComponent(materialId), { headers, cache: "no-store" });
        const body = await response.json().catch(() => ({}));
        if (response.status === 401) { setStatus("signed-out"); return; }
        if (response.status === 403 && body.detail && typeof body.detail === "object" && body.detail.code === "contribution_required") {
          setAccessGate(body.detail as AccessGate);
          setStatus("locked");
          return;
        }
        if (!response.ok) throw new Error(failureMessage(response, body.detail, "This section is unavailable."));
        setData(body as Payload);
        setStatus("ready");
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : "Could not open this section.");
        setStatus("error");
      }
    })();
  }, [slug, materialId]);

  if (status === "loading") return <main className="reader-state"><span className="reader-state-mark">SF.</span><p>Preparing your reading room…</p></main>;
  if (status === "signed-out") return <main className="reader-state"><span className="reader-state-mark">SF.</span><p className="eyebrow">YOUR STORY IS WAITING</p><h1>Sign in to enter the Reading Room.</h1><p>Your reading progress and section access are tied to your account.</p><Link className="primary-button" href={`/sign-in?next=/stories/${slug}/material/${materialId}`}>Sign in to continue <span>↗</span></Link></main>;
  if (status === "locked" && accessGate?.previous_episode) return (
    <main className="reader-state reader-locked-state">
      <span className="reader-state-mark">SF.</span>
      <p className="eyebrow">ONE MORE STEP</p>
      <h1>One more step to unlock this {accessGate.section_label || "Episode"}.</h1>
      <p>{accessGate.locked_episode ? <>You’re almost at {accessGate.section_label || "Episode"} {String(accessGate.locked_episode.sequence_number).padStart(2, "0")}: <strong>{accessGate.locked_episode.title}</strong>. </> : null}{accessGate.message} Your next step is to share your take on {accessGate.section_label || "Episode"} {String(accessGate.previous_episode.sequence_number).padStart(2, "0")}, <strong>{accessGate.previous_episode.title}</strong>. Either a quick reaction or a written review is enough.</p>
      <button type="button" className="primary-button" onClick={() => setShowContribution(true)}>Share your take <span>→</span></button>
      <Link className="text-button" href={`/stories/${slug}/read/${accessGate.previous_episode.id}`}>← Return to {accessGate.section_label || "Episode"} {String(accessGate.previous_episode.sequence_number).padStart(2, "0")}</Link>
      {isTransitioning && (
        <div className="reader-transition" role="status" aria-live="polite" aria-atomic="true">
          <div className="reader-transition-content">
            <span className="reader-transition-mark" aria-hidden="true">SF.</span>
            <span className="reader-transition-spinner" aria-hidden="true" />
            <p className="reader-transition-eyebrow">TURNING THE PAGE</p>
            <h2>Your next chapter is on its way.</h2>
            <p>Your reaction has been received. Please bear with us while the next page loads.</p>
          </div>
        </div>
      )}
      {showContribution && <div className="contribution-modal-backdrop" role="presentation">
        <div className="contribution-modal-dialog" role="dialog" aria-modal="true" aria-label="Share your take">
          <ReactionPanel
            slug={slug}
            episodeId={accessGate.previous_episode.id}
            presentation="modal"
            onClose={() => setShowContribution(false)}
            onUnlocked={(next) => {
              setShowContribution(false);
              setIsTransitioning(true);
              router.replace(readingNavHref(slug, next));
            }}
          />
        </div>
      </div>}
    </main>
  );
  if (status === "error" || !data) return <main className="reader-state"><span className="reader-state-mark">SF.</span><p className="eyebrow">A SMALL INTERRUPTION</p><h1>This section isn’t available.</h1><p>{error}</p><Link className="text-button" href={"/stories/" + slug}>← Back to the story</Link></main>;

  const blocks = blocksOf(data.material.content);
  const sourceTitleIndex = blocks.findIndex((block) => block.sectionTitle === true);
  const sourceTitleBlock = sourceTitleIndex >= 0 ? blocks[sourceTitleIndex] : undefined;
  const sourceTitleRuns = sourceTitleBlock?.runs || [];
  const sourceTitleRunFormat = sourceTitleRuns[0]?.formatting;
  const leadingBlocks = sourceTitleIndex > 0 ? blocks.slice(0, sourceTitleIndex) : [];
  const sectionLabel = data.story.section_label || "Chapter";
  const sectionPlural = (data.story.section_label_plural || "Chapters").toLowerCase();
  const isCompleted = data.story.completion_status === "completed";

  return (
    <main className="reading-room theme-paper">
      <header className="reader-toolbar">
        <Link className="reader-brand" href="/">STORY<span>FLICKS</span><i>.</i></Link>
        <div className="reader-location"><Link href={"/stories/" + slug}>{data.story.title}</Link><span>/</span><span>{data.material.section_type.replace(/_/g, " ").toUpperCase()}</span></div>
        <Link className="reader-exit" href={"/stories/" + slug}>Back to story</Link>
      </header>
      <article className="reading-page reading-width-comfortable">
        <div className="reading-kicker">{data.story.title} <span>·</span> {data.material.section_type.replace(/_/g, " ").toUpperCase()}</div>
        {leadingBlocks.length > 0 && <div className="manuscript">{leadingBlocks.map((block, index) => <p key={"leading-" + index} style={manuscriptBlockStyle(block)}>{renderRuns(block)}</p>)}</div>}
        <h1 style={{
          ...manuscriptBlockStyle(sourceTitleBlock || {}),
          fontWeight: sourceTitleBlock?.bold || (sourceTitleRuns.length > 0 && sourceTitleRuns.every((run) => run.bold)) ? 700 : undefined,
          fontStyle: sourceTitleBlock?.italic || (sourceTitleRuns.length > 0 && sourceTitleRuns.every((run) => run.italic)) ? "italic" : undefined,
          textAlign: sourceTitleBlock?.align || "left",
          fontFamily: sourceTitleRunFormat?.fontFamily,
          fontSize: typeof sourceTitleRunFormat?.fontSizePt === "number" ? sourceTitleRunFormat.fontSizePt + "pt" : undefined,
          color: sourceTitleRunFormat?.color,
        }}>{data.material.title}</h1>
        <div className="reading-rule"><span>✦</span></div>
        <div className="manuscript">
          {blocks.map((block, index) => {
            const text = blockText(block);
            const kind = String(block.type || "paragraph").toLowerCase();
            if (sourceTitleIndex >= 0 && index <= sourceTitleIndex) return null;
            if (kind === "spacer") return <div className="manuscript-spacer" key={index} />;
            if (kind.includes("separator") || kind === "divider" || kind === "scene_break") return <div className="manuscript-divider" key={index}>✦</div>;
            if (!text && kind !== "paragraph") return null;
            const style = manuscriptBlockStyle(block);
            if (kind.includes("heading") || kind === "title") return <h2 key={index} style={style}>{renderRuns(block)}</h2>;
            if (kind.includes("quote")) return <blockquote key={index} style={style}>{renderRuns(block)}</blockquote>;
            return <p key={index} style={style}>{renderRuns(block)}</p>;
          })}
        </div>
        {(data.next_item !== undefined || data.previous_item !== undefined) && (
          <footer className="reading-end">
            {data.previous_item && (
              <Link className="text-button" href={readingNavHref(slug, data.previous_item)}>
                ← {readingNavDisplay(data.previous_item, sectionLabel)}
              </Link>
            )}
            {data.next_item ? (
              <Link className="reading-next-episode" href={readingNavHref(slug, data.next_item)}>
                {readingNavDisplay(data.next_item, sectionLabel)}
                <span aria-hidden="true">→</span>
              </Link>
            ) : (
              <div className="reading-sample-cta">
                <p className="eyebrow">THE END</p>
                <p>{isCompleted ? "This story is complete. Enjoy the full journey." : `More ${sectionPlural} are in the works. Follow the story as it unfolds.`}</p>
              </div>
            )}
          </footer>
        )}
        <div className="reading-rule"><span>✦</span></div>
        <Link className="text-button" href={"/stories/" + slug}>← Return to {data.story.title}</Link>
      </article>
    </main>
  );
}
