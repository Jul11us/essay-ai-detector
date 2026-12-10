import { describe, expect, it } from "vitest";
import { paragraphEvidence } from "./paragraphEvidence";
import type { ParagraphHit, SentenceHit } from "./types";

const para: ParagraphHit = {
  index: 0,
  excerpt: "Draft",
  score: 0.75,
  verdict: "high",
  char_count: 100,
};
const sentence = (text: string, score: number | null, ...phrases: string[]): SentenceHit => ({
  text,
  score,
  verdict: null,
  highlight: null,
  observations: phrases.map((phrase) => ({ phrase, count: 1 })),
});

describe("paragraphEvidence", () => {
  it("follows the existing paragraph band even when displayed scores round to the same value", () => {
    expect(paragraphEvidence(para)).toEqual(["本段模型分数 75.0%，达到 75% 的较高门槛。"]);
    expect(paragraphEvidence({ ...para, verdict: "uncertain" })).toEqual([]);
    expect(paragraphEvidence({ ...para, verdict: "low" })).toEqual([]);
  });

  it.each([undefined, null, [], [sentence("Not scored", null, "not an observation")]])(
    "only explains the paragraph score without scored sentences (%j)",
    (sentences) => {
      expect(paragraphEvidence({ ...para, sentences })).toEqual(paragraphEvidence(para));
    },
  );

  it("counts only scored sentences, ranks and bounds excerpts, and labels distinct observations as discussion aids", () => {
    const long = "字".repeat(81);
    const evidence = paragraphEvidence({
      ...para,
      sentences: [
        sentence("At threshold", 0.75, "此外"),
        sentence("Not scored", null, "ignore"),
        sentence(long, 0.96, "此外", "综上所述"),
        sentence("Second highest", 0.87, "例如", "也许"),
        sentence("Lower", 0.1),
      ],
    });
    expect(evidence.slice(1)).toEqual([
      "本段已评分的 4 句中，3 句达到 75%。",
      `分数最高的句子：「${"字".repeat(80)}…」（96.0%）；「Second highest」（87.0%）。`,
      "用语观察（仅供讨论，不是模型打分依据）：「此外」、「综上所述」、「例如」。",
    ]);
  });

  it("quotes only the qualifying sentence when exactly one reaches 75%", () => {
    expect(
      paragraphEvidence({
        ...para,
        sentences: [sentence("Below threshold", 0.7499), sentence("At threshold", 0.75)],
      }).slice(1),
    ).toEqual([
      "本段已评分的 2 句中，1 句达到 75%。",
      "分数最高的句子：「At threshold」（75.0%）。",
    ]);
  });

  it("reports zero high sentences and quotes only the highest available score", () => {
    expect(
      paragraphEvidence({
        ...para,
        sentences: [sentence("Lowest", 0.08), sentence("Lower", 0.2)],
      }).slice(1),
    ).toEqual(["本段已评分的 2 句中，0 句达到 75%。", "分数最高的句子：「Lower」（20.0%）。"]);
  });
});
