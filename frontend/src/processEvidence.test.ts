import { describe, expect, it } from "vitest";
import { replaceParagraph } from "./aggregate";
import { assessProcess } from "./processEvidence";
import type { BilingualOk, DetectOk, Verdict } from "./types";
import { appendVersion, diffText, ensureVersions, recordRecheck } from "./versions";

const body =
  "On our way back from the lake, we compared the route on the paper map with the path we had walked. "
    .repeat(3)
    .trim();
const addition =
  " We stopped on the footbridge to sketch the bend in the river and mark the place where the trail became too muddy to follow.".repeat(
    3,
  );
const doc = (text: string, verdict: Verdict = "high"): DetectOk =>
  ({
    lang: "en",
    score: 0.95,
    verdict,
    model_id: "fixture",
    paragraphs: [
      { index: 0, text, excerpt: text.slice(0, 20), verdict, score: 0.95, char_count: text.length },
    ],
  }) as DetectOk;
const recheck = (previous: DetectOk, text: string, verdict?: Verdict) =>
  recordRecheck(previous, doc(text, verdict), "第 1 段重测");

describe("assessProcess", () => {
  it("does not infer how a first draft arrived, or count duplicate saves and rescoring", () => {
    const original = ensureVersions(doc(body));
    const saved = appendVersion(original, "Saved draft", "manual", true);
    expect(assessProcess(recheck(recheck(saved, body), body), "en")).toEqual({ kind: "none" });
  });

  it.each([
    ["high", "supports"],
    ["low", "review"],
    ["uncertain", "context"],
  ] as const)(
    "reports a verified bulk addition with %s verdict as %s without changing the model result",
    (verdict, assessment) => {
      const result = recheck(ensureVersions(doc(body)), body + addition, verdict);
      const unchanged = structuredClone(result);
      expect(assessProcess(result, "en")).toEqual({
        kind: "bulk",
        share: expect.closeTo(0.56, 1),
        assessment,
      });
      expect(result).toEqual(unchanged);
    },
  );

  it("distinguishes repeated edits from a single small change or wholesale rewrite", () => {
    const original = ensureVersions(doc(body));
    const first = body.replace("paper map", "hand-drawn map");
    const second = first.replace("the route", "our route");
    expect(assessProcess(recheck(original, first), "en")).toEqual({ kind: "none" });
    const saved = appendVersion(recheck(original, first), "First revision", "manual", true);
    expect(assessProcess(recheck(saved, second), "en")).toEqual({
      kind: "revisions",
      count: 2,
      assessment: "diverges",
    });
    expect(assessProcess(recheck(saved, second, "low"), "en")).toEqual({
      kind: "revisions",
      count: 2,
      assessment: "context",
    });
    expect(assessProcess(recheck(saved, addition.trim()), "en")).toEqual({
      kind: "mixed",
      count: 2,
      assessment: "context",
    });
  });

  it("does not count unchanged text between two distant corrections as rewritten", () => {
    const source = "Thier plan was simple. " + body + " We returned to the libary.";
    const initial = ensureVersions(doc(source));
    const first = recheck(initial, source.replace("Thier", "Their").replace("libary", "library"));
    const second = recheck(first, first.paragraphs[0].text!.replace("simple", "straightforward"));
    expect(assessProcess(second, "en")).toEqual({
      kind: "revisions",
      count: 2,
      assessment: "diverges",
    });
  });

  it("detects a large append when the recheck packs sentences into new paragraphs", () => {
    const old =
      "The survey team returned to the old bridge to compare its condition with sketches made the year before.";
    const added =
      "A second group followed the river south to look for other places where the banks had changed.";
    const initial = ensureVersions(doc(Array(3).fill(old).join(" ")));
    const packed = [old.repeat(3) + added.repeat(9), added.repeat(4)];
    const result = recordRecheck(
      initial,
      {
        ...doc(packed.join("\n\n")),
        paragraphs: packed.map((text, index) => ({ ...doc(text).paragraphs[0], index })),
      },
      "第 1 段重测",
    );
    expect(assessProcess(result, "en")).toEqual({
      kind: "bulk",
      share: expect.closeTo(0.795, 3),
      assessment: "supports",
    });
  });

  it.each([
    ["footbridge", "foot bridge"],
    ["paper map", "papermap"],
  ])(
    "does not attribute an earlier bulk addition to a recheck that changes %s to %s",
    (old, replacement) => {
      const initial = ensureVersions(doc(body));
      const appended = recheck(initial, body + addition);
      expect(assessProcess(appended, "en")).toMatchObject({ kind: "bulk", assessment: "supports" });
      const revised = recheck(appended, (body + addition).replace(old, replacement));
      expect(assessProcess(revised, "en")).toEqual({
        kind: "mixed",
        assessment: "context",
        count: 2,
      });
    },
  );

  it("counts a rewrite with a complete snapshot even when the precise diff is over budget", () => {
    const first = "我们沿河步行观察".repeat(100);
    const second = "队员登山记录路线".repeat(100);
    const chinese = (text: string): DetectOk => ({ ...doc(text), lang: "zh" });
    const initial = ensureVersions(chinese(first));
    const rewritten = recordRecheck(initial, chinese(second), "第 1 段重测");
    const revised = recordRecheck(
      rewritten,
      chinese(second.replace("登山", "上坡")),
      "第 1 段重测",
    );
    expect(diffText(first, second).granular).toBe(false);
    expect(assessProcess(revised, "zh")).toEqual({
      kind: "unmeasured",
      assessment: "context",
      count: 2,
    });
  });

  it.each([true, undefined])(
    "does not count a formatting-only recheck at a scoring split (join: %s)",
    (join) => {
      const prefix = "we followed the river with our guide ".repeat(30).trim();
      const ending = "waterfall follows the path with loose stones";
      const initial = ensureVersions(doc(prefix + " " + ending));
      const split = [prefix.padEnd(1196) + ending.slice(0, 4), ending.slice(4)];
      const formatted = {
        ...doc(split.join("\n\n")),
        paragraphs: split.map((text, index) => ({
          ...doc(text).paragraphs[0],
          index,
          joins_previous: index === 1 ? join : false,
        })),
      };
      const rescored = recordRecheck(initial, formatted, "第 1 段重测");
      const corrected = recordRecheck(
        rescored,
        replaceParagraph(rescored, 1, doc(split[1].replace("loose", "small"))),
        "第 2 段重测",
      );
      expect(corrected.paragraphs[1].joins_previous).toBe(join);
      expect(assessProcess(corrected, "en")).toEqual({ kind: "none" });
    },
  );

  it("does not count gaps, snapshot-only legacy history, missing full text, or restores", () => {
    const original = ensureVersions(doc(body));
    const revised = recheck(original, body + addition);
    const restored = appendVersion({ ...revised, ...doc(body) }, "Restored", "restore", true);
    expect(assessProcess(restored, "en")).toEqual({ kind: "none" });
    const legacy = ensureVersions({ ...revised, writing_process: undefined });
    expect(assessProcess(legacy, "en")).toEqual({ kind: "none" });
    const versions = revised.version_history!;
    const gap = { ...revised, version_history: versions.slice(1) };
    expect(assessProcess(gap, "en")).toEqual({ kind: "none" });
    const excerpt = ensureVersions({
      ...original,
      version_history: undefined,
      paragraphs: original.paragraphs.map((p) => ({ ...p, text: undefined })),
    });
    expect(assessProcess(recheck(excerpt, body + addition), "en")).toEqual({ kind: "none" });
  });

  it("does not transfer evidence to the unchanged language in a bilingual result", () => {
    const zh = { ...doc("出门前，我们看了地图。"), lang: "zh" } as const;
    const source = ensureVersions<BilingualOk>({
      lang: "bi",
      en: doc(body),
      zh,
      note: "",
      disclaimer: "",
    });
    const revised = recordRecheck(
      source,
      { ...source, en: doc(body + addition) },
      "英文第 1 段重测",
    );
    expect(assessProcess(revised, "en")).toMatchObject({ kind: "bulk", assessment: "supports" });
    expect(assessProcess(revised, "zh")).toEqual({ kind: "none" });
  });
});
