"use client";
import { failureMessage } from "@/lib/api-client";
import { readingNavHref, type ReadingNavItem } from "@/lib/reading-nav";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { getSupabaseBrowserClient } from "@/lib/supabase";

type Reaction = {
  id: string;
  code: string;
  statement: string;
  emoji: string;
  category: string;
  count: number;
  selected_by_me: boolean;
};
type OwnReview = { id: string; headline: string | null; body: string; visibility: "public" | "private"; status: string; submitted_at?: string | null };
type NextEpisode = { id: string; title: string; sequence_number: number; publication_status: string; unlocked: boolean; grant_reason?: string | null; kind?: "episode" | "material"; section_type?: string; placement?: string };
type ReviewRoomPayload = {
  story: { id: string; slug: string; title: string; section_label?: string; section_label_plural?: string };
  episode: { id: string; title: string; sequence_number: number };
  reaction_summary: Reaction[];
  review_count: number;
  has_qualified: boolean;
  qualifying_contribution: string | null;
  my_review: OwnReview | null;
  next_episode: NextEpisode | null;
};
type UnlockPayload = { qualified?: boolean; already_qualified?: boolean; unlock?: { granted?: boolean; newly_granted?: boolean; next_episode?: { id: string; title: string; publication_status: string; access_status: string; kind?: "episode" | "material"; sequence_number?: number; section_type?: string; placement?: string } | null } | null };

const categoryLabels: Record<string, string> = {
  positive: "Loved it",
  surprise: "Plot twists",
  intellectual: "Made me think",
  emotional: "Emotional impact",
  humour: "Unexpectedly entertaining",
  curiosity: "Questions & theories",
  mixed: "Mixed feelings",
  critical: "Not for me",
};

type ReactionPanelProps = { slug: string; episodeId: string; presentation?: "page" | "modal"; onClose?: () => void; onUnlocked?: (next: ReadingNavItem) => void };

export default function ReactionPanel({ slug, episodeId, presentation = "page", onClose, onUnlocked }: ReactionPanelProps) {
  const [data, setData] = useState<ReviewRoomPayload | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [headline, setHeadline] = useState("");
  const [body, setBody] = useState("");
  const [visibility, setVisibility] = useState<"public" | "private">("public");
  const [status, setStatus] = useState<"loading" | "signed-out" | "ready" | "error">("loading");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState<"reaction" | "review" | null>(null);
  const [unlock, setUnlock] = useState<NextEpisode | null>(null);
  const apiUrl = process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "");

  const load = useCallback(async () => {
    const supabase = getSupabaseBrowserClient();
    if (!supabase || !apiUrl) { setStatus("error"); setError("Reader contributions are not configured yet."); return; }
    const { data: { session } } = await supabase.auth.getSession();
    if (!session?.access_token) { setStatus("signed-out"); return; }
    try {
      const response = await fetch(`${apiUrl}/episodes/${episodeId}/review-room`, {
        headers: { Authorization: `Bearer ${session.access_token}` }, cache: "no-store",
      });
      if (response.status === 401) { setStatus("signed-out"); return; }
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error(failureMessage(response, result.detail, "We couldn’t load your episode response."));
      }
      const result = await response.json() as ReviewRoomPayload;
      setData(result);
      setSelected(result.reaction_summary.filter((item) => item.selected_by_me).map((item) => item.code));
      if (result.my_review) {
        setHeadline(result.my_review.headline || "");
        setBody(result.my_review.body);
        setVisibility(result.my_review.visibility);
      }
      if (result.has_qualified && result.next_episode?.unlocked) setUnlock(result.next_episode);
      setStatus("ready");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Something went wrong.");
      setStatus("error");
    }
  }, [apiUrl, episodeId]);

  useEffect(() => { void load(); }, [load]);

  async function submitContribution(kind: "reaction" | "review") {
    const supabase = getSupabaseBrowserClient();
    if (!supabase || !apiUrl || !data) return;
    if (kind === "reaction" && selected.length === 0) { setError("Choose at least one reaction, or write a review instead."); return; }
    if (kind === "review" && !body.trim()) { setError("Write a few words before submitting your review."); return; }
    setBusy(kind); setError(""); setNotice("");
    try {
      const { data: { session } } = await supabase.auth.getSession();
      if (!session?.access_token) { setStatus("signed-out"); return; }
      const response = await fetch(`${apiUrl}/episodes/${episodeId}/${kind === "reaction" ? "reactions" : "reviews"}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.access_token}` },
        body: JSON.stringify(kind === "reaction"
          ? { reaction_codes: selected }
          : { headline: headline.trim() || null, body: body.trim(), visibility }),
      });
      const result = await response.json().catch(() => ({})) as UnlockPayload & { detail?: string };
      if (!response.ok) throw new Error(failureMessage(response, result.detail, "Your contribution could not be saved. Please try again."));
      const unlocked = result.unlock?.next_episode;
      if (unlocked) {
        setUnlock({
          id: unlocked.id,
          title: unlocked.title,
          sequence_number: unlocked.sequence_number ?? 0,
          publication_status: unlocked.publication_status,
          unlocked: true,
          kind: unlocked.kind,
          section_type: unlocked.section_type,
          placement: unlocked.placement,
        });
      }
      setData((current) => current ? {
        ...current,
        has_qualified: true,
        qualifying_contribution: kind,
        my_review: kind === "review" ? {
          id: current.my_review?.id || "saved",
          headline: headline.trim() || null,
          body: body.trim(),
          visibility,
          status: "submitted",
        } : current.my_review,
      } : current);
      setNotice(kind === "reaction"
        ? `Reaction saved. Your response is recorded and the next ${sectionLabel.toLowerCase()} is unlocked.`
        : visibility === "public"
          ? `Review published. Your public review is now visible in the ${sectionLabel} ${data.episode.sequence_number} Review Room.`
          : "Private review saved. Only you can see it; it will not appear in the public Review Room.");
      if (presentation === "modal") {
        if (unlocked?.publication_status === "published") onUnlocked?.({
          id: unlocked.id,
          title: unlocked.title,
          sequence_number: unlocked.sequence_number ?? null,
          kind: unlocked.kind,
          section_type: unlocked.section_type,
          placement: unlocked.placement,
        });
        else onClose?.();
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Something went wrong.");
    } finally {
      setBusy(null);
    }
  }

  function toggleReaction(code: string) {
    setSelected((current) => current.includes(code) ? current.filter((item) => item !== code) : [...current, code]);
    setError("");
  }

  if (status === "loading") return presentation === "modal"
    ? <div className="contribution-modal-state">Gathering your thoughts…</div>
    : <main className="reader-state"><span className="reader-state-mark">SF.</span><p>Gathering your thoughts…</p></main>;
  if (status === "signed-out") return presentation === "modal"
    ? <div className="contribution-modal-state"><p>Sign in to share your take.</p><Link className="primary-button" href={`/sign-in?next=/stories/${slug}/react/${episodeId}`}>Sign in to continue <span>↗</span></Link></div>
    : <main className="reader-state"><span className="reader-state-mark">SF.</span><h1>Sign in to share your take.</h1><Link className="primary-button" href={`/sign-in?next=/stories/${slug}/react/${episodeId}`}>Sign in to continue <span>↗</span></Link></main>;
  if (status === "error" || !data) return presentation === "modal"
    ? <div className="contribution-modal-state"><p>We couldn’t load your response form.</p><p>{error}</p><button type="button" className="primary-button" onClick={onClose}>Close</button></div>
    : <main className="reader-state"><span className="reader-state-mark">SF.</span><h1>We couldn’t load this page.</h1><p>{error}</p><Link href={`/stories/${slug}`}>Back to {data?.story.title || "the story"}</Link></main>;

  const sectionLabel = data.story.section_label || "Episode";
  const sectionLabelPlural = data.story.section_label_plural || "Episodes";

  const contributionContent = (
      <section className="contribution-content">
        <p className="eyebrow">{sectionLabel.toUpperCase()} {String(data.episode.sequence_number).padStart(2, "0")}</p>
        <h1>So, what did you think?</h1>
        <p className="contribution-deck">Every reader takes something different from a story. Tell us what stayed with you.</p>
        <p className="contribution-rule">{data.has_qualified ? `You’ve already unlocked the next ${sectionLabel.toLowerCase()}. Adding or updating a reaction or review is optional.` : `A reaction OR a review is enough to unlock the next ${sectionLabel.toLowerCase()}. You can also do both, or skip and return later.`}</p>
        {presentation === "modal" && data.has_qualified && data.next_episode?.unlocked && data.next_episode.publication_status === "published" && (
          <div className="contribution-action-row contribution-continue-row">
            <p>Your next {sectionLabel.toLowerCase()} is ready. You can continue now, or leave an optional response below.</p>
            <button className="primary-button" type="button" onClick={() => onUnlocked?.(data.next_episode!)}>Continue to next {sectionLabel.toLowerCase()} <span>→</span></button>
          </div>
        )}
        {notice && <p className="contribution-notice contribution-notice-prominent" role="status">{notice}</p>}

        <section className="reaction-section">
          <div className="contribution-section-heading"><div><p className="eyebrow">THE QUICK TAKE</p><h2>Pick the reactions that fit.</h2></div><span>CHOOSE UP TO 8</span></div>
          <div className="reaction-grid">
            {data.reaction_summary.map((reaction) => (
              <button type="button" key={reaction.code} className={`reaction-choice ${selected.includes(reaction.code) ? "is-selected" : ""}`} onClick={() => toggleReaction(reaction.code)} aria-pressed={selected.includes(reaction.code)}>
                <span className="reaction-emoji">{reaction.emoji}</span>
                <span className="reaction-copy"><strong>{reaction.statement}</strong><small>{categoryLabels[reaction.category] || reaction.category}</small></span>
                <span className="reaction-check">{selected.includes(reaction.code) ? "✓" : "+"}</span>
              </button>
            ))}
          </div>
          <div className="contribution-action-row">
            <p>{selected.length} selected <span>·</span> A reaction on its own unlocks the next {sectionLabel.toLowerCase()}.</p>
            <button className="primary-button" type="button" disabled={busy !== null || selected.length === 0} onClick={() => void submitContribution("reaction")}>{busy === "reaction" ? "Submitting…" : presentation === "modal" && !data.has_qualified ? "Submit reaction & continue" : data.reaction_summary.some((item) => item.selected_by_me) ? "Update my reactions" : "Save my reactions"} <span>→</span></button>
          </div>
        </section>

        <div className="contribution-divider"><span>OR, IF YOU HAVE MORE TO SAY</span></div>

        <section className="review-compose">
          <p className="eyebrow">YOUR TAKE, IN YOUR WORDS</p>
          <h2>Write a review.</h2>
          <p className="review-compose-intro">A sentence, a theory, a full debrief. It’s your space.</p>
          <label htmlFor="review-headline">HEADLINE <span>OPTIONAL</span></label>
          <input id="review-headline" value={headline} onChange={(event) => setHeadline(event.target.value)} placeholder="Give your thoughts a title…" maxLength={300} />
          <label htmlFor="review-body">YOUR REVIEW</label>
          <textarea id="review-body" maxLength={20000} value={body} onChange={(event) => setBody(event.target.value)} placeholder="What surprised you? What did you feel? What are you thinking now?" rows={7} />
          <div className="review-visibility">
            <div><strong>Who can read this?</strong><p>Private reviews stay yours. Public reviews join the conversation.</p></div>
            <div className="visibility-options"><button type="button" className={visibility === "public" ? "selected" : ""} onClick={() => setVisibility("public")}>Public</button><button type="button" className={visibility === "private" ? "selected" : ""} onClick={() => setVisibility("private")}>Private</button></div>
          </div>
          <div className="contribution-action-row review-submit-row">
            <p>{data.has_qualified ? "Your review is optional; your next section is already unlocked." : `A submitted review — public or private — also unlocks the next ${sectionLabel.toLowerCase()}.`}</p>
            <button className="primary-button" type="button" disabled={busy !== null || !body.trim()} onClick={() => void submitContribution("review")}>{busy === "review" ? "Submitting…" : presentation === "modal" && !data.has_qualified ? (data.my_review ? "Update review & continue" : "Submit review & continue") : data.my_review ? "Update my review" : "Submit my review"} <span>→</span></button>
          </div>
        </section>

        {error && <p className="contribution-error" role="alert">{error}</p>}

        {presentation === "page" && data.has_qualified && <section className="unlock-panel">
          <p className="eyebrow">YOU’VE DONE YOUR PART</p>
          <h2>{unlock ? `Your next ${sectionLabel.toLowerCase()} is unlocked.` : data.next_episode ? "Your contribution is recorded." : "You’re all caught up."}</h2>
          {unlock ? <>
            {unlock.kind === "material" ? <p><strong>{unlock.title}</strong> is ready to read.</p> : <p><strong>{unlock.title}</strong> is now in your library{unlock.publication_status !== "published" ? " and will be ready when it is published" : ""}.</p>}
            {unlock.publication_status === "published" && <Link className="primary-button" href={readingNavHref(slug, unlock)}>Read next {sectionLabel.toLowerCase()} <span>↗</span></Link>}
            {unlock.publication_status !== "published" && <p className="unlock-waiting">We’ll keep your access ready. Come back when the {sectionLabel.toLowerCase()} is released.</p>}
          </> : data.next_episode ? <p>Your contribution is saved. If the next {sectionLabel.toLowerCase()} has not opened yet, your access will be ready when it is published.</p> : <p>Your response is recorded. There isn’t another {sectionLabelPlural.toLowerCase()} available just yet.</p>}
        </section>}

        {presentation === "page" && <div className="contribution-bottom-links"><Link href={`/stories/${slug}`}>Skip for now · Back to {data.story.title}</Link><Link href={`/stories/${slug}/reviews/${episodeId}`}>Reader discussion ↗</Link><Link href={`/stories/${slug}#episodes`}>{sectionLabelPlural} guide ↗</Link></div>}
      </section>
  );

  if (presentation === "modal") {
    return (
      <div className="contribution-modal-panel">
        <header className="contribution-modal-heading">
          <div><p className="eyebrow">{sectionLabel.toUpperCase()} {String(data.episode.sequence_number).padStart(2, "0")}</p><h2>Share your take.</h2></div>
          <button type="button" className="contribution-modal-close" onClick={onClose} aria-label="Close contribution window">×</button>
        </header>
        <div className="contribution-modal-scroll">{contributionContent}</div>
      </div>
    );
  }

  return (
    <main className="contribution-shell">
      <header className="contribution-header">
        <Link className="reader-brand" href="/">STORY<span>FLICKS</span><i>.</i></Link>
        <div className="reader-location"><Link href={`/stories/${slug}`}>{data.story.title}</Link><span>/</span><span>YOUR TAKE</span></div>
        <Link className="reader-exit" href={`/stories/${slug}`}>Exit</Link>
      </header>
      {contributionContent}
      <footer className="reader-footer"><span>STORYFLICKS</span><span>Stories worth staying for.</span><span>© 2026</span></footer>
    </main>
  );
}