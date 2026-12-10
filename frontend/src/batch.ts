import { detect, isDetectErr, previewFile, type DetectResult, type FilePreview } from "./api";
import type { Outcome } from "./aggregate";
import { suggestLanguage } from "./languageHint";
import type { DetectErr, DetectOk, Lang, Verdict } from "./types";
import { isBilingual, isSectionErr } from "./types";

export const MAX_BATCH_FILES = 60;
export const BATCH_FILE_TIMEOUT_MS = 10 * 60 * 1000;

export type BatchStatus = "queued" | "running" | "done" | "error" | "cancelled";

export type BatchRow = {
  name: string;
  status: BatchStatus;
  lang?: Lang;
  languageOverride?: Lang;
  result?: Outcome;
  message?: string;
};

type DetectFn = (
  args: { lang: Lang; text: string; file: File | null },
  signal?: AbortSignal,
) => Promise<DetectResult>;

export type RunBatchOptions = {
  detectFn?: DetectFn;
  previewFn?: (file: File, signal?: AbortSignal) => Promise<FilePreview | DetectErr>;
  timeoutMs?: number;
  /** 仅处理指定行。回调仍使用原文件序号，完成的结果不会重新计算。 */
  indices?: number[];
  languageOverrides?: Record<number, Lang>;
  /** 取消后续文件时，让当前文件完成，再取消尚未开始的文件。 */
  stopAfterCurrent?: () => boolean;
};

export function initialRows(files: File[]): BatchRow[] {
  return files.map((f) => ({ name: f.name, status: "queued" }));
}

const ESSAY_FILE = /\.(txt|docx|pdf)$/i;

/** 选择整个文件夹：只保留 TXT / DOCX / PDF，跳过隐藏文件和 Word 临时文件；子文件夹名并入文件名以区分同名作文。 */
export function folderEssays(files: File[]): File[] {
  return files
    .flatMap((file) => {
      const parts = (file.webkitRelativePath || file.name).split("/").filter(Boolean);
      const base = parts[parts.length - 1] ?? file.name;
      if (
        !ESSAY_FILE.test(base) ||
        base.startsWith("~$") ||
        parts.some((part) => part.startsWith("."))
      )
        return [];
      const name = parts.length > 2 ? parts.slice(1).join("/") : base;
      return [
        name === file.name
          ? file
          : new File([file], name, { type: file.type, lastModified: file.lastModified }),
      ];
    })
    .sort((a, b) => a.name.localeCompare(b.name, "zh-CN", { numeric: true }));
}

export type BatchCounts = Record<Verdict, number> & { unscored: number };

/** 按文件计档位；混合文件取两种语言中较高的档位，与表格按较高分排序一致。 */
export function batchVerdictCounts(rows: BatchRow[]): BatchCounts {
  const counts: BatchCounts = { high: 0, uncertain: 0, low: 0, unscored: 0 };
  for (const row of rows) {
    const verdict = fileVerdict(row);
    if (verdict) counts[verdict]++;
    else counts.unscored++;
  }
  return counts;
}

const VERDICT_RANK: Record<Verdict, number> = { low: 0, uncertain: 1, high: 2 };

export function fileVerdict(row: BatchRow): Verdict | null {
  const parts = batchParts(row.result);
  if (!parts.length) return null;
  return parts
    .map((part) => part.verdict)
    .reduce((a, b) => (VERDICT_RANK[b] > VERDICT_RANK[a] ? b : a));
}

export function batchParts(result: Outcome | undefined): DetectOk[] {
  if (!result) return [];
  return isBilingual(result)
    ? [result.en, result.zh].filter((part): part is DetectOk =>
        Boolean(part && !isSectionErr(part)),
      )
    : [result];
}

/** 逐个提取和检测，每篇自动识别语言，单篇失败不会阻断后续文件。 */
export async function runBatch(
  files: File[],
  onRow: (index: number, row: BatchRow) => void,
  signal: AbortSignal,
  options: RunBatchOptions = {},
): Promise<void> {
  const detectFn = options.detectFn ?? detect;
  const previewFn = options.previewFn ?? previewFile;
  const timeoutMs = options.timeoutMs ?? BATCH_FILE_TIMEOUT_MS;
  const indices = options.indices ?? files.map((_, i) => i);
  for (const i of indices) {
    const name = files[i].name;
    if (signal.aborted || options.stopAfterCurrent?.()) {
      onRow(i, { name, status: "cancelled", message: "尚未检测，可继续或单独重试。" });
      continue;
    }
    onRow(i, { name, status: "running", message: "正在提取文字并识别语言…" });
    const ctrl = new AbortController();
    const forward = () => ctrl.abort();
    signal.addEventListener("abort", forward);
    let timedOut = false;
    let lang: Lang | undefined;
    const timer = setTimeout(() => {
      timedOut = true;
      ctrl.abort();
    }, timeoutMs);
    try {
      const preview = await previewFn(files[i], ctrl.signal);
      if (ctrl.signal.aborted) throw new Error("aborted");
      if (isDetectErr(preview)) {
        onRow(i, { name, status: "error", message: preview.message });
        continue;
      }
      const hint =
        options.languageOverrides?.[i] ??
        ("language_hint" in preview ? preview.language_hint : suggestLanguage(preview.text));
      if (!hint) {
        onRow(i, {
          name,
          status: "error",
          message: "无法自动识别语言。请在本行选择中文、英文或中英分开，再重试。",
        });
        continue;
      }
      lang = hint;
      onRow(i, { name, status: "running", lang, message: "正在检测…" });
      const data = await detectFn({ lang, text: "", file: files[i] }, ctrl.signal);
      if (ctrl.signal.aborted) throw new Error("aborted");
      if (isDetectErr(data)) {
        onRow(i, { name, status: "error", lang, message: data.message });
      } else if (isBilingual(data)) {
        const errors = (["en", "zh"] as const).flatMap((side) => {
          const part = data[side];
          return part && isSectionErr(part)
            ? [`${side === "en" ? "英文" : "中文"}：${part.message}`]
            : [];
        });
        const hasScore = batchParts(data).length > 0;
        onRow(i, {
          name,
          status: errors.length || !hasScore ? "error" : "done",
          lang: data.lang,
          result: data,
          message: errors.join("；") || (hasScore ? undefined : "这个文件没有可评分的中英文正文。"),
        });
      } else {
        onRow(i, { name, status: "done", lang: data.lang, result: data });
      }
    } catch {
      onRow(i, {
        name,
        status: signal.aborted ? "cancelled" : "error",
        lang,
        message: timedOut
          ? "超过 10 分钟已自动取消，可重试此文件。"
          : signal.aborted
            ? "已取消，可重新检测。"
            : "文件提取或本机推理失败，可重试此文件。",
      });
    } finally {
      clearTimeout(timer);
      signal.removeEventListener("abort", forward);
    }
  }
}
