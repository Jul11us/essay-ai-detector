import { describe, expect, it } from "vitest";
import { buildBilingualReport, buildReportHtml } from "./report";
import type { DetectOk } from "./types";

const DATA: DetectOk = {
  score: 0.68,
  verdict: "uncertain",
  confidence: "medium",
  mixed_variance: false,
  char_count: 400,
  word_count: 80,
  model_id: "demo",
  lang: "zh",
  explanation: "",
  basis: "依据",
  reading: "阅读",
  review_risk: "unclear",
  review_label: "作业审查",
  review: "不是过关证明",
  disclaimer: "不能作为学术不端认定依据。",
  markers: [{ phrase: "综上所述", count: 2 }],
  rhythm: {
    lengths: [10, 40, 12],
    mean: 20,
    cv: 0.6,
    label: "起伏明显",
    note: "长短交替",
    truncated: false,
  },
  ignored: [{ text: "<private title>", reason: "标题或副标题" }],
  paragraphs: [
    {
      index: 0,
      excerpt: "<script>alert(1)</script>",
      text: "<script>alert(1)</script>",
      score: 0.68,
      verdict: "uncertain",
      char_count: 400,
    },
  ],
};

describe("buildReportHtml", () => {
  it("escapes the essay and keeps the disclaimer", () => {
    const html = buildReportHtml(DATA, "2026-09-27");
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).not.toContain("<script>");
    expect(html).toContain("不能作为学术不端认定依据");
    // 标签本身要说明这是模型原始分数，不能写成“AI 率”（会被读成占比）。
    expect(html).toContain("模型原始分：");
    expect(html).not.toContain("AI 率");
    expect(html).toContain("综上所述");
    expect(html).toContain("不是学校");
    expect(html).toContain("2026-09-27");
    expect(html).toContain("&lt;private title&gt;");
    expect(html).not.toContain("作业审查");
  });

  it("includes a separate paste-and-reword advisory without changing the verdict", () => {
    const normal = buildReportHtml(DATA);
    const html = buildReportHtml({
      ...DATA,
      draft_process: { kind: "paste_reworded", percent: 93 },
    });
    expect(normal).not.toContain("建议核对可能的改写");
    expect(html).toContain("建议核对可能的改写");
    expect(html).toContain("93%");
    expect(html.match(/<p class="score">[^<]+/)?.[0]).toBe(
      normal.match(/<p class="score">[^<]+/)?.[0],
    );
  });

  it("exports escaped paragraph evidence in single and bilingual reports without marking other paragraphs", () => {
    const high: DetectOk = {
      ...DATA,
      paragraphs: [
        ...DATA.paragraphs,
        {
          ...DATA.paragraphs[0],
          index: 1,
          score: 0.92,
          verdict: "high",
          sentences: [
            {
              text: "<script>flagged</script>",
              score: 0.84,
              verdict: "high",
              highlight: "high",
              observations: [{ phrase: "<b>cue</b>", count: 1 }],
            },
          ],
        },
      ],
    };
    const single = buildReportHtml(high);
    const bilingual = buildBilingualReport({
      lang: "bi",
      note: "",
      disclaimer: "",
      en: { ...high, lang: "en" },
      zh: high,
    });
    expect(single.match(/本段为何判为较高/g)).toHaveLength(1);
    expect(bilingual.match(/本段为何判为较高/g)).toHaveLength(2);
    for (const html of [single, bilingual]) {
      expect(html).toContain("本段模型分数 92.0%，达到 75% 的较高门槛。");
      expect(html).toContain("分数最高的句子：「&lt;script&gt;flagged&lt;/script&gt;」（84.0%）。");
      expect(html).toContain(
        "用语观察（仅供讨论，不是模型打分依据）：「&lt;b&gt;cue&lt;/b&gt;」。",
      );
      expect(html).not.toContain("<script>");
    }
  });
});
