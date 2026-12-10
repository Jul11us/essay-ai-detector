import type { Outcome } from "./aggregate";
import { batchVerdictCounts, type BatchRow } from "./batch";
import {
  CONF_LABEL,
  RAW_SCORE_LABEL,
  RAW_SCORE_NOTE,
  UNCALIBRATED_NOTE,
  VERDICT_HEADING,
  VERDICT_LABEL,
} from "./copy";
import { LANGUAGE_LABEL } from "./languageHint";
import { downloadText } from "./download";
import type { BilingualOk, DetectOk } from "./types";
import { isBilingual, isSectionErr } from "./types";

type Cell = string | number | null | undefined;

// 电子表格会把以这些字符开头的单元格当公式执行，作文原文里很可能出现（破折号、@ 提及）。
const FORMULA_START = /^[=+\-@\t\r]/;

export function csvCell(value: Cell): string {
  if (value === null || value === undefined) return "";
  let text = String(value);
  if (typeof value === "string" && FORMULA_START.test(text)) text = `'${text}`;
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function toCsv(rows: Cell[][]): string {
  return rows.map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

const RESULT_HEADER = [
  "language",
  "paragraph",
  "sentence",
  "score",
  "paragraph_score",
  "verdict",
  "highlight",
  "text",
  "review_status",
  "review_note",
  "review_updated_at",
];

const prob = (n: number) => Number(n.toFixed(4));

/** 逐句定位跑完的段每句一行；还没有句子分数的段退回整段一行。序号从 1 开始。 */
function resultRows(data: DetectOk): Cell[][] {
  const rows: Cell[][] = [];
  for (const p of data.paragraphs) {
    const sentences = (p.sentences ?? []).filter((s) => s.text);
    if (!sentences.length) {
      rows.push([
        data.lang,
        p.index + 1,
        "",
        prob(p.score),
        prob(p.score),
        p.verdict,
        "",
        p.text || p.excerpt,
        "",
        "",
        "",
      ]);
      continue;
    }
    sentences.forEach((s, i) => {
      rows.push([
        data.lang,
        p.index + 1,
        i + 1,
        s.score == null ? "" : prob(s.score),
        prob(p.score),
        s.verdict ?? "",
        s.highlight ?? "",
        s.text,
        s.review?.state,
        s.review?.note,
        s.review?.updated_at,
      ]);
    });
  }
  return rows;
}

export function buildResultCsv(data: DetectOk): string {
  return toCsv([RESULT_HEADER, ...resultRows(data)]);
}

export function buildBilingualCsv(data: BilingualOk): string {
  const rows: Cell[][] = [];
  for (const part of [data.en, data.zh]) {
    if (part && !isSectionErr(part)) rows.push(...resultRows(part));
  }
  return toCsv([RESULT_HEADER, ...rows]);
}

export function buildResultJson(data: Outcome, exportedAt = new Date().toISOString()): string {
  return JSON.stringify({ schema: 1, exported_at: exportedAt, result: data }, null, 2);
}

// Excel 打开没有 BOM 的 UTF-8 CSV 会把中文显示成乱码。
export function downloadCsv(csv: string, filename: string): void {
  downloadText("﻿" + csv, filename, "text/csv");
}

export function downloadJson(json: string, filename: string): void {
  downloadText(json, filename, "application/json");
}

export function exportCsvFor(data: Outcome): string {
  return isBilingual(data) ? buildBilingualCsv(data) : buildResultCsv(data);
}

const BATCH_HEADER = [
  "file",
  "status",
  "language",
  "score",
  "verdict",
  "confidence",
  "characters",
  "message",
];

/** 批量汇总：混合文件按语言分行，不合成总分；未出分保留状态和原因。 */
export function buildBatchCsv(rows: BatchRow[]): string {
  const output: Cell[][] = [BATCH_HEADER];
  for (const row of rows) {
    if (row.result && isBilingual(row.result)) {
      let written = false;
      for (const lang of ["en", "zh"] as const) {
        const part = row.result[lang];
        if (!part) continue;
        written = true;
        output.push(
          isSectionErr(part)
            ? [row.name, "error", lang, "", "", "", "", part.message]
            : [
                row.name,
                "done",
                lang,
                prob(part.score),
                part.verdict,
                part.confidence,
                part.char_count,
                "",
              ],
        );
      }
      if (written) continue;
    }
    const data = row.result && !isBilingual(row.result) ? row.result : undefined;
    output.push([
      row.name,
      row.status,
      data?.lang ?? row.lang ?? "",
      data ? prob(data.score) : "",
      data?.verdict ?? "",
      data?.confidence ?? "",
      data?.char_count ?? "",
      row.message ?? "",
    ]);
  }
  return toCsv(output);
}

const SUMMARY_HEADER = [
  "序号",
  "文件",
  "状态",
  "语言",
  `${RAW_SCORE_LABEL}（%）`,
  VERDICT_HEADING,
  "文本充分度",
  "已评分字符",
  "说明",
];
const SUMMARY_STATUS: Record<BatchRow["status"], string> = {
  queued: "未检测",
  running: "未完成",
  done: "完成",
  error: "失败",
  cancelled: "已取消",
};
const PART_LABEL = { en: "英文", zh: "中文" } as const;
// 保持数字，Excel 才能按分数排序。
const percent = (score: number) => Number((score * 100).toFixed(1));

/** 给老师看的汇总表：中文表头和档位，每个文件一个序号，混合文件按语言分行；末尾附档位计数。 */
export function buildClassSummaryCsv(rows: BatchRow[]): string {
  const output: Cell[][] = [SUMMARY_HEADER];
  rows.forEach((row, i) => {
    const n = i + 1;
    const result = row.result;
    if (result && isBilingual(result)) {
      const parts = (["en", "zh"] as const).flatMap((lang) => {
        const part = result[lang];
        return part ? [{ lang, part }] : [];
      });
      const scored = parts.some(({ part }) => !isSectionErr(part));
      for (const { lang, part } of parts) {
        output.push(
          isSectionErr(part)
            ? [
                n,
                row.name,
                scored ? "部分完成" : "失败",
                PART_LABEL[lang],
                "",
                "",
                "",
                "",
                part.message,
              ]
            : [
                n,
                row.name,
                row.status === "done" ? "完成" : "部分完成",
                PART_LABEL[lang],
                percent(part.score),
                VERDICT_LABEL[part.verdict],
                CONF_LABEL[part.confidence],
                part.char_count,
                "",
              ],
        );
      }
      if (parts.length) return;
    }
    const data = row.result && !isBilingual(row.result) ? row.result : undefined;
    const lang = data?.lang ?? row.lang;
    output.push([
      n,
      row.name,
      data ? SUMMARY_STATUS.done : SUMMARY_STATUS[row.status],
      lang ? LANGUAGE_LABEL[lang] : "",
      data ? percent(data.score) : "",
      data ? VERDICT_LABEL[data.verdict] : "",
      data ? CONF_LABEL[data.confidence] : "",
      data?.char_count ?? "",
      row.message ?? "",
    ]);
  });
  const counts = batchVerdictCounts(rows);
  output.push(
    [],
    [
      "汇总",
      `共 ${rows.length} 个文件`,
      `较高 ${counts.high}`,
      `不确定 ${counts.uncertain}`,
      `较低 ${counts.low}`,
      `未出分 ${counts.unscored}`,
    ],
    [
      "说明",
      `${RAW_SCORE_NOTE}${UNCALIBRATED_NOTE}混合文件按两种语言中较高的档位计数。不能据此认定文字来源，请结合原文复核。`,
    ],
  );
  return toCsv(output);
}
