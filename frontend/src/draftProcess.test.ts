import { describe, expect, it } from "vitest";
import { DraftProcessTracker, withDraftProcess } from "./draftProcess";
import type { BilingualOk, DetectOk } from "./types";

const block =
  "The original report describes the layout of the park. The students drew maps and wrote short notes. "
    .repeat(6)
    .trim();

function paste(
  tracker: DraftProcessTracker,
  pasted: string,
  before = "",
  start = before.length,
  end = start,
) {
  tracker.paste(before, start, end, pasted);
  const after = before.slice(0, start) + pasted + before.slice(end);
  tracker.change(before, after, "insertFromPaste");
  return after;
}

describe("DraftProcessTracker", () => {
  it("distinguishes dominant actual paste from a local wording replacement", () => {
    const tracker = new DraftProcessTracker();
    paste(tracker, block);
    expect(tracker.assess(block)).toEqual({ kind: "paste_dominant", percent: 100 });
    const revised = block.replace("original report", "earlier survey");
    tracker.change(block, revised, "insertText");
    expect(tracker.assess(revised)).toMatchObject({ kind: "paste_reworded" });
  });

  it("retains the advisory after two small replacements far apart", () => {
    const tracker = new DraftProcessTracker();
    const essay = "Original introduction. " + block.repeat(12) + " Final conclusion.";
    paste(tracker, essay);
    const first = essay.replace("Original introduction", "Initial overview");
    tracker.change(essay, first, "insertText");
    const second = first.replace("Final conclusion", "Closing remarks");
    tracker.change(first, second, "insertText");
    const evidence = tracker.assess(second);
    expect(evidence?.kind).toBe("paste_reworded");
    expect(evidence?.percent).toBeGreaterThanOrEqual(99);
  });

  it.each([
    block.replace("original", "ORIGINAL"),
    block.replace("original report", "ORIGINAL\t  report").replace("park.", "park!"),
    block.replace("original", "origi-nal"),
  ])("treats case, whitespace, and punctuation edits as paste context only (%#)", (reformatted) => {
    const tracker = new DraftProcessTracker();
    paste(tracker, block);
    tracker.change(block, reformatted, "insertText");
    expect(tracker.assess(reformatted)?.kind).toBe("paste_dominant");
  });

  it("does not count paste that never changed the field, typed text, or pasted text that was overwritten", () => {
    const tracker = new DraftProcessTracker();
    tracker.paste("", 0, 0, block);
    tracker.change("", block, "insertText");
    expect(tracker.assess(block)).toBeUndefined();
    paste(tracker, block, block, 0, block.length);
    const replacement = "全新正文".repeat(120);
    tracker.change(block, replacement, "insertText");
    expect(tracker.assess(replacement)).toBeUndefined();
  });

  it("moves the paste range as typing before it changes, and rejects formatting-only rewords", () => {
    const tracker = new DraftProcessTracker();
    const before = "Heading\n";
    tracker.change("", before, "insertText");
    const pasted = paste(tracker, block, before);
    const moved = "Revised " + pasted.replace("park.", "park!");
    const prefixed = "Revised " + pasted;
    tracker.change(pasted, prefixed, "insertText");
    tracker.change(prefixed, moved, "insertText");
    expect(tracker.assess(moved)?.kind).toBe("paste_dominant");
    expect(tracker.assess(moved + " unrelated")).toBeUndefined();
  });

  it("does not flag a pasted snippet surrounded by more locally entered text", () => {
    const tracker = new DraftProcessTracker();
    const before = "My handwritten notes. ".repeat(60);
    tracker.change("", before, "insertText");
    expect(tracker.assess(paste(tracker, block, before))).toBeUndefined();
  });

  it.each([
    "\n\nCitation (Park Report, 2024).",
    "\n\n" + "A citation that occupies less space than the essay. ".repeat(6),
  ])("keeps a still-dominant essay when a later paste appends a citation (%#)", (citation) => {
    const tracker = new DraftProcessTracker();
    paste(tracker, block);
    const revised = block.replace("original report", "earlier survey");
    tracker.change(block, revised, "insertText");
    const originalShare = tracker.assess(revised)?.percent;
    const appended = paste(tracker, citation, revised);
    expect(tracker.assess(appended)?.kind).toBe("paste_reworded");
    expect(tracker.assess(appended)?.percent).toBeLessThan(originalShare!);
  });

  it("excludes an inline pasted citation without losing later typed rewording", () => {
    const tracker = new DraftProcessTracker();
    paste(tracker, block);
    const start = block.indexOf("park.") + "park".length;
    const cited = paste(tracker, " (Park Report, 2024)", block, start);
    expect(tracker.assess(cited)).toEqual({ kind: "paste_dominant", percent: 97 });

    const shortened = cited.replace("original ", "");
    tracker.change(cited, shortened, "deleteContentBackward");
    expect(tracker.assess(shortened)?.kind).toBe("paste_dominant");

    const revised = shortened.replace("report", "survey");
    tracker.change(shortened, revised, "insertText");
    expect(tracker.assess(revised)?.kind).toBe("paste_reworded");
  });

  it.each([11, 29, 43])(
    "ignores typed edits inside and touching inline pastes at varied positions (seed %i)",
    (seed) => {
      const tracker = new DraftProcessTracker();
      const body = "A field survey took place near the reservoir. " + block;
      let draft = paste(tracker, body);
      for (let i = 0; i < 3; i++) {
        seed = (seed * 48271) % 2147483647;
        const at = 50 + (seed % (draft.length - 51));
        const citation = ` (Wilder${i}, 2024)`;
        const cited = paste(tracker, citation, draft, at);
        const renamed = cited.replace(citation, ` (Reynolds${i}, 2024)`);
        tracker.change(cited, renamed, "insertText");
        expect(tracker.assess(renamed)?.kind).toBe("paste_dominant");
        draft = renamed.replace(` (Reynolds${i}, 2024)`, ` [Reynolds${i}, 2024; archived]`);
        tracker.change(renamed, draft, "insertText");
        expect(tracker.assess(draft)?.kind).toBe("paste_dominant");
      }
      const revised = draft.replace("field survey", "on-site review");
      tracker.change(draft, revised, "insertText");
      expect(tracker.assess(revised)?.kind).toBe("paste_reworded");
    },
  );

  it("ignores a replacement spanning the start of a secondary paste", () => {
    const tracker = new DraftProcessTracker();
    const draft = paste(tracker, block);
    const at = draft.indexOf("park.") + "park".length;
    const cited = paste(tracker, " (Wilder, 2024)", draft, at);
    const revised = cited.replace("park (Wilder", "garden (Reynolds");
    tracker.change(cited, revised, "insertText");
    expect(tracker.assess(revised)?.kind).toBe("paste_dominant");
  });

  it.each([
    ["first", "Original opening. " + block, "Initial overview. " + block],
    ["last", block + " Our closing statement", block + " Our concluding remarks"],
  ])(
    "counts a typed replacement at the %s paste boundary and clears it when reverted",
    (_, original, revised) => {
      const tracker = new DraftProcessTracker();
      paste(tracker, original);
      tracker.change(original, revised, "insertText");
      expect(tracker.assess(revised)?.kind).toBe("paste_reworded");
      tracker.change(revised, original, "insertText");
      expect(tracker.assess(original)).toEqual({ kind: "paste_dominant", percent: 100 });
    },
  );

  it("uses the newer paste when it replaces the original pasted text", () => {
    const tracker = new DraftProcessTracker();
    paste(tracker, block);
    const replacement = paste(
      tracker,
      block.replace("original report", "earlier survey"),
      block,
      0,
      block.length,
    );
    expect(tracker.assess(replacement)).toEqual({ kind: "paste_dominant", percent: 100 });
  });

  it.each([
    ["first", "Documentation describes the park. " + block, "Documen describes the park. " + block],
    [
      "middle",
      block.replace("original report", "documentation"),
      block.replace("original report", "document"),
    ],
    [
      "last",
      block + " Our findings require documentation",
      block + " Our findings require document",
    ],
  ])("does not count a deletion shortening the %s word as rewording", (_, original, revised) => {
    const tracker = new DraftProcessTracker();
    paste(tracker, original);
    tracker.change(original, revised, "deleteContentBackward");
    expect(tracker.assess(revised)?.kind).toBe("paste_dominant");
  });

  it("counts typed replacement wording even when its letters can be found in order in the original word", () => {
    const tracker = new DraftProcessTracker();
    const original = paste(tracker, "The precipitation changed the route. " + block);
    const revised = original.replace("precipitation", "rain");
    tracker.change(original, revised, "insertText");
    expect(tracker.assess(revised)?.kind).toBe("paste_reworded");
  });

  it("uses the newer paste when it replaces the body but leaves the pasted title", () => {
    const tracker = new DraftProcessTracker();
    const title = "Field notes from the park\n\n";
    const original = paste(tracker, title + block);
    const body = block.replace("original report", "earlier survey");
    const replacement = paste(tracker, body, original, title.length, original.length);
    expect(tracker.assess(replacement)?.kind).toBe("paste_dominant");
  });

  it("does not attribute a pasted phrase replacing part of the tracked text to typing", () => {
    const tracker = new DraftProcessTracker();
    paste(tracker, block);
    const start = block.indexOf("original report");
    const updated = paste(
      tracker,
      "earlier survey",
      block,
      start,
      start + "original report".length,
    );
    expect(tracker.assess(updated)?.kind).not.toBe("paste_reworded");
  });
});

it("adds only advisory metadata to bilingual results, retaining the other section and its verdict", () => {
  const en = { lang: "en", score: 0.1, verdict: "low" } as DetectOk;
  const zh = { lang: "zh", score: 0.55, verdict: "uncertain" } as DetectOk;
  const result = { lang: "bi", note: "", disclaimer: "", en, zh } satisfies BilingualOk;
  const evidence = { kind: "paste_reworded", percent: 98 } as const;
  expect(withDraftProcess(result, { en: evidence })).toEqual({
    ...result,
    en: { ...en, draft_process: evidence },
  });
  expect(result.en).not.toHaveProperty("draft_process");
  expect(withDraftProcess(result, { text: evidence })).toEqual({
    ...result,
    draft_process: evidence,
  });
});
