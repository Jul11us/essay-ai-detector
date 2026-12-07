import { AI_AT } from "./composition";
import type { ParagraphHit } from "./types";

export const PARAGRAPH_EVIDENCE_HEADING = "本段为何判为较高";

function quote(text: string): string {
  const chars = Array.from(text);
  return `「${chars.slice(0, 80).join("")}${chars.length > 80 ? "…" : ""}」`;
}

export function paragraphEvidence(para: ParagraphHit): string[] {
  if (para.verdict !== "high") return [];

  const threshold = `${AI_AT * 100}%`;
  const pct = (score: number) => `${(score * 100).toFixed(1)}%`;
  const evidence = [`本段模型分数 ${pct(para.score)}，达到 ${threshold} 的较高门槛。`];
  const scored = (para.sentences ?? []).flatMap((s) =>
    s.score == null ? [] : [{ ...s, score: s.score }],
  );
  if (!scored.length) return evidence;

  const high = scored.filter((s) => s.score >= AI_AT).length;
  evidence.push(`本段已评分的 ${scored.length} 句中，${high} 句达到 ${threshold}。`);
  const top = [...scored].sort((a, b) => b.score - a.score).slice(0, Math.min(high || 1, 2));
  evidence.push(
    `分数最高的句子：${top.map((s) => `${quote(s.text)}（${pct(s.score)}）`).join("；")}。`,
  );

  const phrases = [
    ...new Set(scored.flatMap((s) => (s.observations ?? []).map((m) => m.phrase))),
  ].slice(0, 3);
  if (phrases.length) {
    evidence.push(`用语观察（仅供讨论，不是模型打分依据）：${phrases.map(quote).join("、")}。`);
  }
  return evidence;
}
