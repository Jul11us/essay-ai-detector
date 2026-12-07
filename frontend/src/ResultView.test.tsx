import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { replaceParagraph } from "./aggregate";
import { ResultCard } from "./ResultView";
import type { DetectOk } from "./types";

describe("guard-adjusted result header", () => {
  it.each(["en", "zh"] as const)("shows the %s guard instead of short-text or middle-score reasons after detection and retesting", (lang) => {
    const paragraph = { index: 0, text: "Sentence.", excerpt: "Sentence.", char_count: 400,
      score: .92, verdict: "high" as const,
      sentences: [{ text: "Sentence.", score: .1, verdict: "low" as const, highlight: null }] };
    const data: DetectOk = {
      lang, score: .92, verdict: "uncertain", confidence: lang === "en" ? "low" : "medium",
      char_count: 800, word_count: 160, mixed_variance: false, model_id: "test",
      explanation: "", basis: "", reading: "", review_risk: "unclear",
      review_label: "", review: "", disclaimer: "",
      paragraphs: lang === "en" ? [{ ...paragraph, char_count: 800 }] : [paragraph, { ...paragraph, index: 1 }],
      verdict_adjustment: { code: lang === "en" ? "en_sentence_median_guard" : "zh_medium_high_guard",
        observed: lang === "en" ? .1 : .92, threshold: lang === "en" ? .3 : .925,
        original_verdict: "high", verdict: "uncertain", note: "按保守复核规则降为不确定。" },
    };
    const props = { processEvidence: { kind: "none" } as const, copied: false, onCopy: vi.fn(), onSaveVersion: vi.fn(),
      onRecheck: vi.fn(), onScan: vi.fn(), recheckingIndex: null, scanProgress: null };
    const { container, rerender } = render(<ResultCard {...props} data={data} />);
    const retested = replaceParagraph(data, 0, { ...data, paragraphs: [data.paragraphs[0]] });
    for (const current of [data, retested]) {
      rerender(<ResultCard {...props} data={current} />);
      expect(container.querySelector(".result-score strong")).toHaveTextContent("不确定");
      expect(container.querySelector(".result-raw-score")).toHaveTextContent("92.0%");
      expect(container.querySelector(".result-lead")).toHaveTextContent(current.verdict_adjustment!.note);
      expect(container.querySelector(".verdict-reasons")).toHaveTextContent(current.verdict_adjustment!.note);
      expect(container.querySelector(".result-lead")).not.toHaveTextContent("分数还不足以给出明确结论");
      expect(container.querySelector(".verdict-reasons")).not.toHaveTextContent("但只有");
      expect(container.querySelector(".verdict-reasons")).not.toHaveTextContent("原始分处于中间档");
    }
  });
});

describe("misjudgment feedback", () => {
  const data: DetectOk = {
    lang: "zh", score: 0.93, verdict: "high", confidence: "medium",
    char_count: 320, word_count: 0, mixed_variance: false, model_id: "test", model_revision: "test-revision",
    document_length: 360,
    explanation: "", basis: "", reading: "", review_risk: "likely_flag",
    review_label: "", review: "", disclaimer: "",
    paragraphs: [
      { index: 0, excerpt: "第一段", text: "第一段正文", char_count: 160, score: .93, verdict: "high" },
      { index: 1, excerpt: "接续", text: "接续正文", char_count: 160, score: .93, verdict: "high", joins_previous: true },
      { index: 2, excerpt: "下一段", text: "下一段正文", char_count: 160, score: .93, verdict: "high" },
    ],
    ignored: [{ text: "不应保存的参考文献", reason: "test" }],
  };
  const props = { processEvidence: { kind: "none" } as const, copied: false, onCopy: vi.fn(), onSaveVersion: vi.fn(),
    onRecheck: vi.fn(), onScan: vi.fn(), recheckingIndex: null, scanProgress: null };

  afterEach(() => vi.unstubAllGlobals());

  it("requires a label and explicit local consent, then sends only the scored text and feedback", async () => {
    const user = userEvent.setup();
    const fetch = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal("fetch", fetch);
    render(<ResultCard {...props} data={data} bilingual />);
    const button = screen.getByRole("button", { name: "判错了" });
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    await user.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    const submit = screen.getByRole("button", { name: "保存反馈" });
    expect(submit).toBeDisabled();
    await user.selectOptions(screen.getByRole("combobox"), "human");
    await user.type(screen.getByRole("textbox", { name: "补充说明（选填）" }), "课堂写作");
    expect(submit).toBeDisabled();
    expect(fetch).not.toHaveBeenCalled();
    await user.click(screen.getByRole("checkbox", { name: /同意/ }));
    await user.click(submit);
    expect(fetch).toHaveBeenCalledTimes(1);
    const [url, options] = fetch.mock.calls[0];
    expect(url).toBe("/api/feedback");
    expect(options.method).toBe("POST");
    expect(JSON.parse(options.body)).toEqual({
      text: ["第一段正文", "接续正文", "下一段正文"], document_length: 360, lang: "zh", scope: "bilingual_section",
      expected: "human", consent: true, note: "课堂写作", app_version: expect.any(String),
      result: { score: 0.93, verdict: "high", confidence: "medium", model_id: "test", model_revision: "test-revision" },
    });
    expect(await screen.findByRole("status")).toHaveTextContent("反馈已在本机保存");
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(button).toHaveFocus();
  });

  it("retains feedback for retry after a save fails and clears consent for a new result", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false }));
    const { rerender } = render(<ResultCard {...props} data={data} reviewEpoch="first" />);
    await user.click(screen.getByRole("button", { name: "判错了" }));
    await user.selectOptions(screen.getByRole("combobox"), "uncertain");
    await user.click(screen.getByRole("checkbox", { name: /同意/ }));
    await user.click(screen.getByRole("button", { name: "保存反馈" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("未能保存反馈");
    expect(screen.getByRole("checkbox", { name: /同意/ })).toBeChecked();
    rerender(<ResultCard {...props} data={data} reviewEpoch="second" />);
    await user.click(screen.getByRole("button", { name: "判错了" }));
    expect(screen.getByRole("checkbox", { name: /同意/ })).not.toBeChecked();
  });

  it("does not substitute excerpts when a saved result is missing the scored text", () => {
    render(<ResultCard {...props} data={{ ...data, paragraphs: [{ ...data.paragraphs[0], text: undefined }] }} />);
    expect(screen.queryByRole("button", { name: "判错了" })).not.toBeInTheDocument();
  });
});

it("shows paragraph evidence when sentence scores arrive and drops stale evidence after rechecks", () => {
  const paragraph = { index: 0, text: "Original sentence.", excerpt: "Original sentence.", char_count: 400,
    score: .92, verdict: "high" as const };
  const data: DetectOk = {
    lang: "en", score: .92, verdict: "uncertain", confidence: "low",
    char_count: 400, word_count: 80, mixed_variance: false, model_id: "test",
    explanation: "", basis: "", reading: "", review_risk: "unclear",
    review_label: "", review: "", disclaimer: "", paragraphs: [paragraph],
  };
  const props = { processEvidence: { kind: "none" } as const, copied: false, onCopy: vi.fn(), onSaveVersion: vi.fn(),
    onRecheck: vi.fn(), onScan: vi.fn(), recheckingIndex: null, scanProgress: null };
  const { container, rerender } = render(<ResultCard {...props} data={data} />);
  const evidence = () => within(container.querySelector<HTMLElement>(".paragraph-evidence")!);
  expect(evidence().getAllByRole("listitem")).toHaveLength(1);
  expect(evidence().getByText("本段模型分数 92.0%，达到 75% 的较高门槛。")).toBeVisible();

  const scored: DetectOk = { ...data, paragraphs: [{ ...paragraph, sentences: [
    { text: paragraph.text, score: .8, verdict: "high", highlight: "high", observations: [{ phrase: "Original", count: 1 }] },
  ] }] };
  rerender(<ResultCard {...props} data={scored} />);
  expect(evidence().getByText("本段已评分的 1 句中，1 句达到 75%。")).toBeVisible();
  expect(evidence().getByText("分数最高的句子：「Original sentence.」（80.0%）。")).toBeVisible();
  expect(evidence().getByText("用语观察（仅供讨论，不是模型打分依据）：「Original」。")).toBeVisible();

  const edited = { ...paragraph, text: "Edited sentence.", score: .8 };
  const retested = replaceParagraph(scored, 0, { ...data, paragraphs: [edited] });
  rerender(<ResultCard {...props} data={retested} />);
  expect(evidence().getAllByRole("listitem")).toHaveLength(1);
  expect(evidence().getByText("本段模型分数 80.0%，达到 75% 的较高门槛。")).toBeVisible();

  const low = replaceParagraph(retested, 0, { ...data, paragraphs: [{ ...edited, score: .2, verdict: "low" }] });
  rerender(<ResultCard {...props} data={low} />);
  expect(container.querySelector(".paragraph-evidence")).toBeNull();
});
