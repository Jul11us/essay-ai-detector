import { describe, expect, it } from "vitest";
import {
  carrySentences,
  paragraphsToScan,
  reaggregate,
  replaceParagraph,
  sameScores,
  topSuspects,
} from "./aggregate";
import type { DetectOk } from "./types";

function doc(paragraphs: DetectOk["paragraphs"]): DetectOk {
  return {
    score: 0,
    verdict: "uncertain",
    confidence: "medium",
    mixed_variance: false,
    char_count: 0,
    word_count: 0,
    model_id: "demo",
    lang: "en",
    explanation: "",
    basis: "依据",
    reading: "",
    review_risk: "unclear",
    review_label: "",
    review: "",
    disclaimer: "免责",
    paragraphs,
  };
}

describe("replaceParagraph", () => {
  it("keeps input evidence only while the document text matches", () => {
    const part = {
      index: 0,
      text: "Original body.",
      excerpt: "Original body.",
      score: 0.1,
      verdict: "low",
      char_count: 450,
    } as const;
    const current = {
      ...doc([part]),
      draft_process: { kind: "paste_reworded", percent: 98 } as const,
    };
    const unchanged = replaceParagraph(current, 0, doc([part]));
    expect(unchanged.draft_process).toEqual(current.draft_process);
    const revised = { ...part, text: "Revised body.", excerpt: "Revised body." };
    const changed = replaceParagraph(current, 0, doc([revised]));
    expect(changed).not.toHaveProperty("draft_process");
    expect(changed.verdict).toBe(unchanged.verdict);
  });

  it.each(["en", "zh"] as const)(
    "rechecks the %s long-document boundary after an edit grows and then shrinks a document",
    (lang) => {
      const threshold = lang === "en" ? 8000 : 10000;
      const part = (index: number, count: number) => {
        const text = lang === "en" ? "word ".repeat(count).trim() : "字".repeat(count);
        return {
          index,
          text,
          excerpt: text.slice(0, 80),
          // 英文 0.8 低于长文档 0.90 门槛；中文高充分度须达 0.925 才在缩短后恢复较高。
          score: lang === "en" ? 0.8 : 0.95,
          verdict: "high" as const,
          char_count: lang === "en" ? count * 4 : count,
          sentences: [{ text, score: 0.99, verdict: "high" as const, highlight: null }],
        };
      };
      const paragraphs = Array.from({ length: 50 }, (_, i) => part(i, threshold / 50));
      const current = { ...doc(paragraphs), lang };
      const longer = replaceParagraph(current, 0, doc([part(0, threshold / 50 + 1)]));
      expect(longer.verdict).toBe("uncertain");
      expect(longer.long_document).toEqual({ length: threshold + 1, threshold });
      expect(longer.verdict_adjustment?.code).toBe("long_document_high_guard");
      const shorter = replaceParagraph(longer, 0, doc([paragraphs[0]]));
      expect(shorter.verdict).toBe("high");
      expect(shorter.long_document).toBeUndefined();
      expect(shorter.verdict_adjustment).toBeNull();
    },
  );

  it.each(["en", "zh"] as const)(
    "keeps a long %s report from becoming high after a paragraph retest",
    (lang) => {
      const part = {
        index: 0,
        text: "Body.",
        excerpt: "Body.",
        score: 0.85,
        verdict: "high",
        char_count: 600,
      } as const;
      const current = {
        ...doc([part, { ...part, index: 1 }]),
        lang,
        long_document: { length: 10500, threshold: lang === "en" ? 8000 : 10000 },
      };
      const next = replaceParagraph(current, 0, doc([part]));
      expect(next).toMatchObject({
        score: 0.85,
        verdict: "uncertain",
        long_document: current.long_document,
        verdict_adjustment: {
          code: "long_document_high_guard",
          observed: 10500,
          threshold: current.long_document.threshold,
        },
      });
      expect(next.paragraphs[0].verdict).toBe("high");
    },
  );

  it("keeps a long zh report uncertain even when every segment is high", () => {
    const part = {
      index: 0,
      text: "正文。",
      excerpt: "正文。",
      score: 0.98,
      verdict: "high",
      char_count: 600,
    } as const;
    const current = {
      ...doc([part, { ...part, index: 1 }]),
      lang: "zh" as const,
      long_document: { length: 10500, threshold: 10000 },
    };
    expect(replaceParagraph(current, 0, doc([part]))).toMatchObject({
      score: 0.98,
      verdict: "uncertain",
      verdict_adjustment: { code: "long_document_high_guard", high_segment_share: 1 },
    });
  });

  it.each(["en"] as const)(
    "lets a long %s report be high when the long-document rule holds",
    (lang) => {
      const sentences = [{ text: "Body.", score: 0.99, verdict: "high" as const, highlight: null }];
      const part = (index: number, score: number, chars = 600) => ({
        index,
        text: "Body.",
        excerpt: "Body.",
        score,
        verdict: score >= 0.75 ? ("high" as const) : ("uncertain" as const),
        char_count: chars,
        sentences,
      });
      const longDocument = { length: 10500, threshold: lang === "en" ? 8000 : 10000 };
      const uniform = {
        ...doc([0, 1, 2, 3].map((i) => part(i, 0.98))),
        lang,
        long_document: longDocument,
      };
      expect(replaceParagraph(uniform, 0, doc([part(0, 0.98)]))).toMatchObject({
        verdict: "high",
        verdict_adjustment: null,
        long_document: longDocument,
      });
      // 3 of 5 segments high: weighted score stays above 90% but the segment share is below 70%.
      const sparse = {
        ...doc([
          part(0, 1, 1000),
          part(1, 1, 1000),
          part(2, 1, 1000),
          part(3, 0.5, 100),
          part(4, 0.9, 100),
        ]),
        lang,
        long_document: longDocument,
      };
      const next = replaceParagraph(sparse, 4, doc([part(4, 0.5, 100)]));
      expect(next.score).toBeGreaterThanOrEqual(0.9);
      expect(next).toMatchObject({
        verdict: "uncertain",
        verdict_adjustment: {
          code: "long_document_high_guard",
          high_segment_share: 0.6,
          min_high_segment_share: 0.7,
        },
      });
      expect(next.paragraphs.map((p) => p.verdict)).toEqual([
        "high",
        "high",
        "high",
        "uncertain",
        "uncertain",
      ]);
    },
  );

  it.each([
    {
      lang: "en",
      threshold: 8000,
      oldLength: 260,
      newLength: 270,
      scoredLength: 266,
      priorText: "a b ".repeat(130).trim(),
      draft: "red fish. ".repeat(135).trim(),
      scoredText: "red fish.".repeat(133),
      charCount: 1064,
    },
    {
      lang: "zh",
      threshold: 10000,
      oldLength: 800,
      newLength: 803,
      scoredLength: 800,
      priorText: "甲".repeat(800),
      draft: "乙".repeat(800) + "短结尾",
      scoredText: "乙".repeat(800),
      charCount: 800,
    },
  ] as const)(
    "uses pre-segmentation lengths for $lang edits",
    ({
      lang,
      threshold,
      oldLength,
      newLength,
      scoredLength,
      priorText,
      draft,
      scoredText,
      charCount,
    }) => {
      const part = {
        index: 0,
        text: scoredText,
        excerpt: scoredText.slice(0, 80),
        // 中文高充分度（1600 字、段间无差异）须达 0.925 才保留较高。
        score: lang === "en" ? 0.8 : 0.95,
        verdict: "high" as const,
        char_count: charCount,
        source_length: scoredLength,
        sentences: [{ text: scoredText, score: 0.99, verdict: "high" as const, highlight: null }],
      };
      const prior = {
        ...part,
        text: priorText,
        excerpt: priorText.slice(0, 80),
        source_length: oldLength,
      };
      const before = {
        ...doc([prior, { ...part, index: 1 }]),
        lang,
        document_length: threshold - 1,
      };
      const piece = { ...doc([part]), lang, document_length: newLength };
      const next = replaceParagraph(before, 0, piece, draft);
      expect(next.verdict).toBe("uncertain");
      expect(next.long_document).toEqual({
        length: threshold - 1 + newLength - oldLength,
        threshold,
      });
      expect(next.verdict_adjustment?.code).toBe("long_document_high_guard");
      const rescored = replaceParagraph(next, 0, piece, scoredText);
      expect(rescored.document_length).toBe(next.document_length);
      expect(rescored.paragraphs[0].source_length).toBe(newLength);
      const restored = replaceParagraph(
        rescored,
        0,
        { ...doc([prior]), lang, document_length: oldLength },
        priorText,
      );
      expect(restored.document_length).toBe(threshold - 1);
      expect(restored.long_document).toBeUndefined();
      expect(restored.verdict).toBe("high");
    },
  );

  it.each([0.0001, 0.2])(
    "preserves document paraphrase review after an unchanged paragraph retest (%s)",
    (score) => {
      const current = Object.assign(
        doc([
          { index: 0, text: "Body.", excerpt: "Body.", score, verdict: "low", char_count: 450 },
        ]),
        {
          paraphrase_review: true,
          second_opinion_score: 0.9,
          reading: "英文第二模型提示需人工复核。",
          review_label: "作业审查：英文第二模型建议复核",
          review: "这不是 AI 生成证据。",
        },
      );
      const next = replaceParagraph(current, 0, doc([current.paragraphs[0]]));
      expect(next.verdict).toBe("uncertain");
      expect(next.score).toBe(score);
      expect(next).toMatchObject({ paraphrase_review: true, second_opinion_score: 0.9 });
      expect(next.reading).toBe(current.reading);
      expect(next.review_risk).toBe(current.review_risk);
      expect(next.review_label).toBe(current.review_label);
      expect(next.review).toBe(current.review);
      expect(next.explanation).toContain(current.reading);
      expect(next.explanation).toContain(current.review_label);
      expect(next.explanation).toContain(current.review);
    },
  );

  it.each([
    [0.2, "low"],
    [0.5, "uncertain"],
    [0.9, "high"],
  ] as const)("clears stale document review when paragraph text changes (%s)", (score, verdict) => {
    const current = Object.assign(
      doc([
        {
          index: 0,
          text: "Original body.",
          excerpt: "Same excerpt",
          score: 0.2,
          verdict: "low",
          char_count: 450,
        },
      ]),
      {
        paraphrase_review: true,
        second_opinion_score: 0.9,
        reading: "Second model note",
        review_label: "Second model label",
        review: "Second model warning",
      },
    );
    const edited = doc([
      {
        index: 0,
        text: "Edited body.",
        excerpt: "Same excerpt",
        score,
        verdict,
        char_count: 450,
        sentences: [{ text: "Edited body.", score, verdict, highlight: null }],
      },
    ]);
    const next = replaceParagraph(current, 0, edited);
    expect(next.verdict).toBe(verdict);
    expect(next.score).toBe(score);
    expect(next).not.toHaveProperty("paraphrase_review");
    expect(next).not.toHaveProperty("second_opinion_score");
    expect(next.reading).not.toBe(current.reading);
    expect(next.review_label).not.toBe(current.review_label);
    expect(next.review).not.toBe(current.review);
    expect(next.explanation).not.toContain(current.reading);
    expect(next.explanation).not.toContain(current.review_label);
    expect(next.explanation).not.toContain(current.review);
    expect(current.paraphrase_review).toBe(true);
    expect(current.second_opinion_score).toBe(0.9);
    const repeated = replaceParagraph(next, 0, edited);
    expect(repeated.verdict).toBe(verdict);
    expect(repeated).not.toHaveProperty("paraphrase_review");
    expect(repeated).not.toHaveProperty("second_opinion_score");
  });

  it.each([
    [undefined, 0.2, "low"],
    [false, 0.2, "low"],
    [true, 0.5, "uncertain"],
    [true, 0.9, "high"],
  ] as const)(
    "leaves recomputed verdicts unchanged for review=%s, score=%s",
    (flag, score, verdict) => {
      const current = Object.assign(
        doc([
          {
            index: 0,
            text: "Body.",
            excerpt: "Body.",
            score,
            verdict,
            char_count: 450,
            sentences: [{ text: "Body.", score, verdict, highlight: null }],
          },
        ]),
        {
          paraphrase_review: flag,
          reading: "Second model note",
          review_label: "Second model label",
        },
      );
      const next = replaceParagraph(current, 0, doc([current.paragraphs[0]]));
      expect(next.verdict).toBe(verdict);
      expect(next.reading).not.toBe(current.reading);
      expect(next.review_label).not.toBe(current.review_label);
    },
  );

  it("keeps main's high-verdict guard instead of reusing the second-model review note", () => {
    const current = Object.assign(
      doc([
        {
          index: 0,
          text: "Body.",
          excerpt: "Body.",
          score: 0.9,
          verdict: "high",
          char_count: 450,
          sentences: [{ text: "Body.", score: 0.1, verdict: "low", highlight: null }],
        },
      ]),
      { paraphrase_review: true, reading: "Second model note" },
    );
    const next = replaceParagraph(current, 0, doc([current.paragraphs[0]]));
    expect(next.verdict).toBe("uncertain");
    expect(next.verdict_adjustment?.code).toBe("en_sentence_median_guard");
    expect(next.reading).toBe(next.verdict_adjustment?.note);
    expect(next.reading).not.toBe(current.reading);
  });

  it("distinguishes original file scope from edited and rescored text", () => {
    const current = doc([
      {
        index: 0,
        text: "Original body.",
        excerpt: "Original body.",
        score: 0.2,
        verdict: "low",
        char_count: 400,
      },
    ]);
    current.detection_scope = {
      source_name: "paper.txt",
      source_sha256: "a".repeat(64),
      total_blocks: 6,
      selected_blocks: 1,
      total_chars: 1000,
      selected_chars: 400,
      excluded: [],
      note: "分数仅对应所选文字。",
    };
    const changed = doc([
      {
        index: 0,
        text: "Edited body.",
        excerpt: "Edited body.",
        score: 0.1,
        verdict: "low",
        char_count: 500,
      },
    ]);
    const next = replaceParagraph(current, 0, changed);
    expect(next.detection_scope?.selected_chars).toBe(400);
    expect(next.detection_scope?.note).toContain("正文已在复核中修改");
    expect(next.char_count).toBe(500);
    expect(replaceParagraph(next, 0, changed).detection_scope?.note).toBe(
      next.detection_scope?.note,
    );
  });
  it("keeps verified document thresholds during paragraph edits without changing paragraph bands", () => {
    const current = doc([
      { index: 0, excerpt: "a", score: 0.65, verdict: "uncertain", char_count: 400 },
      { index: 1, excerpt: "b", score: 0.65, verdict: "uncertain", char_count: 400 },
    ]);
    current.lang = "zh";
    current.calibration = {
      status: "validated",
      applied: true,
      low: 0.2,
      high: 0.6,
      evaluation_unit: "document",
      note: "测试范围内",
      applicability: { char_count: { min: 500, max: 1600 } },
    };
    const next = replaceParagraph(current, 1, doc([current.paragraphs[1]]));
    expect(next.verdict).toBe("high");
    expect(next.paragraphs.every((p) => p.verdict === "uncertain")).toBe(true);
    expect(next.calibration?.applied).toBe(true);
  });

  it("restores default thresholds and explanation when edits leave the evaluated length range", () => {
    const current = doc([
      { index: 0, excerpt: "a", score: 0.65, verdict: "uncertain", char_count: 400 },
      { index: 1, excerpt: "b", score: 0.65, verdict: "uncertain", char_count: 400 },
    ]);
    current.basis = "模型依据。当前整篇档位：低于 20% 为较低。作文适用性仍需真实作文语料验证。";
    current.calibration = {
      status: "validated",
      applied: true,
      low: 0.2,
      high: 0.6,
      evaluation_unit: "document",
      note: "测试范围内",
      applicability: { char_count: { min: 700, max: 1600 } },
    };
    const next = replaceParagraph(
      current,
      1,
      doc([{ index: 0, excerpt: "short", score: 0.65, verdict: "uncertain", char_count: 100 }]),
    );
    expect(next.verdict).toBe("uncertain");
    expect(next.calibration?.applied).toBe(false);
    expect(next.basis).toContain("75.0%");
    expect(next.explanation).not.toContain("20%");
  });

  it("never uses candidate document thresholds in local reaggregation", () => {
    const current = doc([
      { index: 0, excerpt: "a", score: 0.65, verdict: "uncertain", char_count: 400 },
      { index: 1, excerpt: "b", score: 0.65, verdict: "uncertain", char_count: 400 },
    ]);
    current.calibration = {
      status: "candidate",
      applied: false,
      low: 0.2,
      high: 0.6,
      evaluation_unit: "document",
      note: "尚未通过测试",
    };
    expect(replaceParagraph(current, 1, doc([current.paragraphs[1]])).verdict).toBe("uncertain");
  });

  it("reweights the document from the edited paragraph", () => {
    const current = doc([
      { index: 0, excerpt: "a", text: "a", score: 0.2, verdict: "low", char_count: 100 },
      { index: 1, excerpt: "b", text: "b", score: 0.8, verdict: "high", char_count: 300 },
    ]);
    const piece = doc([
      { index: 0, excerpt: "b2", text: "b2", score: 0.1, verdict: "low", char_count: 300 },
    ]);
    const next = replaceParagraph(current, 1, piece);
    expect(next.score).toBe(0.125);
    expect(next.verdict).toBe("low");
    expect(next.paragraphs[1].score).toBe(0.1);
    expect(next.paragraphs[1].sentences).toBeNull();
    expect(next.paragraphs[0].text).toBe("a");
    expect(next.reading).toContain("较低");
  });

  it("treats identical scores as unchanged", () => {
    const current = doc([{ index: 0, excerpt: "a", score: 0.2, verdict: "low", char_count: 200 }]);
    const stats = reaggregate(current.paragraphs);
    expect(sameScores({ ...current, ...stats }, { ...current, ...stats })).toBe(true);
  });
});

describe("topSuspects", () => {
  const sent = (text: string, score: number | null) => ({
    text,
    score,
    verdict: null,
    highlight:
      score == null
        ? null
        : score >= 0.75
          ? ("high" as const)
          : score >= 0.6
            ? ("mid" as const)
            : null,
  });

  it("ranks only high-band sentences across paragraphs and caps the count", () => {
    const current = doc([
      {
        index: 0,
        excerpt: "",
        text: "",
        score: 0.9,
        verdict: "high",
        char_count: 300,
        sentences: [sent("a", 0.8), sent("b", 0.65), sent("c", 0.97)],
      },
      {
        index: 1,
        excerpt: "",
        text: "",
        score: 0.9,
        verdict: "high",
        char_count: 300,
        sentences: [sent("d", 0.9), sent("e", null), sent("f", 0.76)],
      },
      { index: 2, excerpt: "", text: "", score: 0.1, verdict: "low", char_count: 300 },
    ]);
    const top = topSuspects(current, 3);
    expect(top.map((s) => s.text)).toEqual(["c", "d", "a"]);
    expect(top[0]).toMatchObject({ paraIndex: 0, sentIndex: 2 });
    expect(topSuspects(current).map((s) => s.text)).toEqual(["c", "d", "a", "f"]);
  });

  it("returns nothing when no sentence reaches the high band", () => {
    const current = doc([
      {
        index: 0,
        excerpt: "",
        text: "",
        score: 0.8,
        verdict: "high",
        char_count: 300,
        sentences: [sent("a", 0.7)],
      },
    ]);
    expect(topSuspects(current)).toEqual([]);
  });
});

describe("整篇逐句打分", () => {
  const hit = { text: "x", score: 0.2, verdict: "low" as const, highlight: null };

  it("低分段也要逐句打分，已打过的和没有全文的跳过", () => {
    const current = doc([
      { index: 0, excerpt: "a", text: "a", score: 0.1, verdict: "low", char_count: 300 },
      {
        index: 1,
        excerpt: "b",
        text: "b",
        score: 0.9,
        verdict: "high",
        char_count: 300,
        sentences: [hit],
      },
      { index: 2, excerpt: "c", score: 0.5, verdict: "uncertain", char_count: 300 },
      { index: 3, excerpt: "d", text: "d", score: 0.3, verdict: "low", char_count: 30 },
    ]);
    expect(paragraphsToScan(current).map((p) => p.index)).toEqual([0, 3]);
  });

  it("重测后的新文档保留后台刚打好的其它段", () => {
    const live = doc([
      {
        index: 0,
        excerpt: "a",
        text: "a",
        score: 0.1,
        verdict: "low",
        char_count: 300,
        sentences: [hit],
      },
      { index: 1, excerpt: "b", text: "b", score: 0.9, verdict: "high", char_count: 300 },
    ]);
    const next = doc([
      { index: 0, excerpt: "a", text: "a", score: 0.1, verdict: "low", char_count: 300 },
      {
        index: 1,
        excerpt: "b2",
        text: "b2",
        score: 0.2,
        verdict: "low",
        char_count: 300,
        sentences: null,
      },
    ]);
    const merged = carrySentences(live, next);
    expect(merged.paragraphs[0].sentences).toEqual([hit]);
    expect(merged.paragraphs[1].sentences).toBeNull();
  });
});

describe("English single-paragraph coverage", () => {
  it("lets one long English paragraph reach high while confidence stays low", () => {
    expect(reaggregate([{ score: 0.8, char_count: 400 }], undefined, "en")).toMatchObject({
      verdict: "high",
      confidence: "low",
    });
    expect(reaggregate([{ score: 0.8, char_count: 399 }], undefined, "en").verdict).toBe(
      "uncertain",
    );
    expect(reaggregate([{ score: 0.8, char_count: 400 }], undefined, "zh").verdict).toBe(
      "uncertain",
    );
    expect(reaggregate([{ score: 0.8, char_count: 400 }]).verdict).toBe("uncertain");
  });

  it("re-tested single English paragraph keeps the high verdict and a review caveat", () => {
    const current = doc([
      { index: 0, text: "Body.", excerpt: "Body.", score: 0.2, verdict: "low", char_count: 450 },
    ]);
    const piece = doc([
      {
        index: 0,
        text: "Edited.",
        excerpt: "Edited.",
        score: 0.9,
        verdict: "high",
        char_count: 450,
        sentences: [{ text: "Edited.", score: 0.3, verdict: "low", highlight: null }],
      },
    ]);
    const next = replaceParagraph(current, 0, piece);
    expect(next.verdict).toBe("high");
    expect(next.confidence).toBe("low");
    expect(next.review_label).toContain("单段仍需人工复核");
  });
});

describe("paragraph retest document guards", () => {
  const paragraph = (score = 0.9, sentenceScores: (number | null)[] | null = [0.2]) => ({
    index: 0,
    excerpt: "Body.",
    text: "Body.",
    score,
    verdict: "high" as const,
    char_count: 400,
    sentences:
      sentenceScores?.map((value) => ({
        text: "Sentence.",
        score: value,
        verdict: null,
        highlight: null,
      })) ?? null,
  });

  it.each([
    [[0.1, 0.4998], "uncertain"],
    [[0.1, 0.5], "high"],
    [[0.3], "high"],
    [[null], "uncertain"],
    [[], "uncertain"],
    [null, "uncertain"],
  ] as const)("uses the complete sentence median for %j", (scores, verdict) => {
    const piece = doc([paragraph(0.9, scores === null ? null : [...scores])]);
    const next = replaceParagraph(piece, 0, piece);
    expect(next.verdict).toBe(verdict);
    expect(next.score).toBe(0.9);
    expect(next.paragraphs[0].verdict).toBe("high");
    expect(next.paragraphs[0].sentences).toEqual(piece.paragraphs[0].sentences);
    if (verdict === "uncertain") {
      expect(next.verdict_adjustment?.code).toBe("en_sentence_median_guard");
      expect(next.reading).toContain(next.verdict_adjustment!.note);
    } else expect(next.verdict_adjustment).toBeNull();
  });

  it("does not use an incomplete or failed review to restore high after an edit", () => {
    for (const missing of [null, []]) {
      const current = doc([paragraph(0.9, [0.9]), { ...paragraph(0.9, missing), index: 1 }]);
      const next = replaceParagraph(current, 0, doc([paragraph(0.9, [0.9])]));
      expect(next.verdict).toBe("uncertain");
      expect(next.verdict_adjustment).toMatchObject({ pending_sentences: true, observed: null });
      expect(next.reading).toContain("重新检测整篇");
    }
  });

  it("guards the effective default thresholds when a candidate profile is not applied", () => {
    const current = doc([paragraph(), { ...paragraph(), index: 1 }]);
    current.lang = "zh";
    current.calibration = {
      status: "candidate",
      applied: false,
      low: 0.2,
      high: 0.6,
      note: "",
      evaluation_unit: "document",
    };
    const next = replaceParagraph(current, 0, doc([current.paragraphs[0]]));
    expect(next.score).toBe(0.9);
    expect(next.verdict).toBe("uncertain");
    expect(next.verdict_adjustment?.code).toBe("zh_medium_high_guard");
  });

  it.each([
    [0.9249, "medium", null, false, "uncertain"],
    [0.925, "medium", null, false, "high"],
    [0.9249, "high", null, false, "uncertain"],
    [0.925, "high", null, false, "high"],
    [0.9, "high", "composition", false, "uncertain"],
    [0.9, "medium", "paper", false, "high"],
    [0.9, "high", "paper", false, "high"],
    [0.9, "medium", null, true, "high"],
    [0.9, "high", null, true, "high"],
  ] as const)(
    "preserves the Chinese boundary and exemptions: %j %s %s %s",
    (score, confidence, genre, applied, verdict) => {
      const size = confidence === "high" ? 800 : 400;
      const current = doc([
        { ...paragraph(score), char_count: size },
        { ...paragraph(score), index: 1, char_count: size },
      ]);
      current.lang = "zh";
      current.calibration = {
        status: applied ? "validated" : "default",
        applied,
        low: 0.4,
        high: 0.75,
        genre,
        note: "",
        evaluation_unit: "document",
      };
      const next = replaceParagraph(current, 0, doc([current.paragraphs[0]]));
      expect(next.verdict).toBe(verdict);
      expect(next.confidence).toBe(confidence);
      expect(next.score).toBe(score);
      expect(next.paragraphs).toEqual(current.paragraphs);
      expect(next.verdict_adjustment?.code ?? null).toBe(
        verdict === "uncertain"
          ? confidence === "medium"
            ? "zh_medium_high_guard"
            : "zh_high_sufficiency_guard"
          : null,
      );
      if (verdict === "uncertain")
        expect(next.reading).toContain(confidence === "medium" ? "中等充分度" : "高充分度");
    },
  );

  it("only demotes a raw high, never changes low/uncertain or retains a stale reason", () => {
    for (const lang of ["en", "zh"] as const)
      for (const score of [0, 0.3999, 0.4, 0.7499, 0.75, 0.9, 0.925, 1]) {
        for (const size of [100, 400, 800])
          for (const sentences of [null, [], [null], [0.1], [0.3], [0.9]]) {
            const current = doc([
              { ...paragraph(score, sentences), char_count: size },
              { ...paragraph(score, sentences), index: 1, char_count: size },
            ]);
            current.lang = lang;
            current.verdict_adjustment = {
              code: "en_sentence_median_guard",
              observed: 0.1,
              threshold: 0.3,
              original_verdict: "high",
              verdict: "uncertain",
              note: "stale",
            };
            const base = reaggregate(current.paragraphs, undefined, lang);
            const next = replaceParagraph(current, 0, doc([current.paragraphs[0]]));
            expect(next.score).toBe(base.score);
            expect(next.confidence).toBe(base.confidence);
            expect(
              next.verdict === base.verdict ||
                (base.verdict === "high" && next.verdict === "uncertain"),
            ).toBe(true);
            expect(next.reading).not.toContain("stale");
            if (next.verdict === base.verdict) expect(next.verdict_adjustment).toBeNull();
          }
      }
  });
});
