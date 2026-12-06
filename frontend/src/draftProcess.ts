import type { DraftProcess } from "./types";
import { isBilingual, isSectionErr } from "./types";
import type { Outcome } from "./aggregate";
import { diffText } from "./versions";

export type DraftField = "text" | "en" | "zh";

export function withDraftProcess(result: Outcome, evidence?: Partial<Record<DraftField, DraftProcess>>): Outcome {
  if (!evidence) return result;
  const annotated = evidence.text ? { ...result, draft_process: evidence.text } : result;
  if (!isBilingual(annotated)) return annotated;
  const attach = (lang: "en" | "zh") => {
    const part = annotated[lang];
    return part && !isSectionErr(part) && evidence[lang] ? { ...part, draft_process: evidence[lang] } : part;
  };
  return { ...annotated, en: attach("en"), zh: attach("zh") };
}

const minPaste = 200;
const countChars = (text: string) => Array.from(text.replace(/\s/gu, "")).length;
const countWording = (text: string) => Array.from(text.match(/[\p{L}\p{N}]/gu) ?? []).length;

export class DraftProcessTracker {
  private pending?: { before: string; start: number; end: number; pasted: string };
  private block?: { original: string; start: number; end: number };
  private latest = "";

  paste(before: string, start: number, end: number, pasted: string) {
    this.pending = { before, start, end, pasted: pasted.replace(/\r\n?/g, "\n") };
  }

  change(before: string, after: string, inputType: string) {
    const pending = this.pending;
    this.pending = undefined;
    if (before !== this.latest) this.block = undefined;
    this.latest = after;

    if (inputType === "insertFromPaste" && pending?.before === before) {
      const { start, end, pasted } = pending;
      if (after === before.slice(0, start) + pasted + before.slice(end) && countChars(pasted) >= minPaste) {
        this.block = { original: pasted, start, end: start + pasted.length };
        return;
      }
    }
    const block = this.block;
    if (!block || before === after) return;
    if (!/^(insertText|insertCompositionText|insertReplacementText|delete\w+)$/.test(inputType)) {
      this.block = undefined;
      return;
    }
    let start = 0;
    let oldEnd = before.length, newEnd = after.length;
    while (start < oldEnd && start < newEnd && before[start] === after[start]) start++;
    while (oldEnd > start && newEnd > start && before[oldEnd - 1] === after[newEnd - 1]) {
      oldEnd--; newEnd--;
    }
    const delta = newEnd - oldEnd;
    if (oldEnd <= block.start) {
      block.start += delta;
      block.end += delta;
    } else if (start < block.end) {
      if (start < block.start || oldEnd > block.end) this.block = undefined;
      else block.end += delta;
    }
  }

  assess(value: string): DraftProcess | undefined {
    const block = this.block;
    if (!block || this.latest !== value) return;
    const current = value.slice(block.start, block.end);
    const originalSize = countChars(block.original);
    const { chunks, granular } = diffText(block.original, current);
    if (!granular) return;
    let kept = 0, added = 0, removed = 0;
    for (const { kind, text } of chunks) {
      if (kind === "same") kept += countChars(text);
      else if (kind === "add") added += countWording(text);
      else removed += countWording(text);
    }
    const total = countChars(value);
    if (kept < minPaste || kept * 2 < total || kept * 5 < originalSize * 4) return;
    return {
      kind: added >= 4 && removed >= 4 && added * 5 <= originalSize ? "paste_reworded" : "paste_dominant",
      percent: Math.round(100 * kept / total),
    };
  }
}

export function draftProcessNote(evidence: DraftProcess) {
  const reworded = evidence.kind === "paste_reworded";
  return {
    heading: reworded ? "写作过程提示：建议核对可能的改写" : "写作过程提示：大段粘贴",
    detail: `输入稿约 ${evidence.percent}% 的非空白字符与一次本页粘贴的内容相同。${reworded ? "该段在提交前出现少量措辞替换，可核对原稿或引用来源。" : "单凭粘贴不能判断是否改写。"}`,
    caveat: "只依据本页记录；粘贴自己的稿件后修改也会出现这种记录。这不是作者、AI 来源或改写的证明，模型分数和分档不变。",
  };
}
