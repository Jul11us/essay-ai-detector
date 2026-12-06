import type { DraftProcess } from "./types";
import { isBilingual, isSectionErr } from "./types";
import type { Outcome } from "./aggregate";
import { diffText, diffTokens } from "./versions";

export type DraftField = "text" | "en" | "zh";

export function withDraftProcess(
  result: Outcome,
  evidence?: Partial<Record<DraftField, DraftProcess>>,
): Outcome {
  if (!evidence) return result;
  const annotated = evidence.text ? { ...result, draft_process: evidence.text } : result;
  if (!isBilingual(annotated)) return annotated;
  const attach = (lang: "en" | "zh") => {
    const part = annotated[lang];
    return part && !isSectionErr(part) && evidence[lang]
      ? { ...part, draft_process: evidence[lang] }
      : part;
  };
  return { ...annotated, en: attach("en"), zh: attach("zh") };
}

const minPaste = 200;
const countChars = (text: string) => Array.from(text.replace(/\s/gu, "")).length;
const countWording = (text: string) => Array.from(text.match(/[\p{L}\p{N}]/gu) ?? []).length;
const wordingOnly = (text: string) =>
  text
    .normalize("NFC")
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}]/gu, "");

function sparseChanges(before: string, after: string) {
  const left = diffTokens(before),
    right = diffTokens(after);
  const maxEdits = 128;
  const offset = maxEdits + 1;
  const farthest = new Int32Array(offset * 2 + 1);
  const keptChars = new Int32Array(farthest.length);
  const keptWording = new Int32Array(farthest.length);
  let budget = 600_000;
  // Myers frontier: each diagonal carries the overlap along its shortest edit path.
  for (let edits = 0; edits <= maxEdits; edits++) {
    for (let diagonal = -edits; diagonal <= edits; diagonal += 2) {
      const index = offset + diagonal;
      const insert =
        diagonal === -edits || (diagonal !== edits && farthest[index - 1] < farthest[index + 1]);
      const previous = insert ? index + 1 : index - 1;
      let x = farthest[previous] + (insert ? 0 : 1);
      let y = x - diagonal;
      let kept = keptChars[previous],
        wording = keptWording[previous];
      while (x < left.length && y < right.length && left[x] === right[y]) {
        if (--budget < 0) return;
        kept += countChars(left[x]);
        wording += countWording(left[x]);
        x++;
        y++;
      }
      if (x === left.length && y === right.length) {
        return {
          kept,
          added: countWording(after) - wording,
          removed: countWording(before) - wording,
        };
      }
      farthest[index] = x;
      keptChars[index] = kept;
      keptWording[index] = wording;
    }
  }
}

function measureChanges(before: string, after: string) {
  const { chunks, granular } = diffText(before, after);
  if (!granular) return sparseChanges(before, after);
  let kept = 0,
    added = 0,
    removed = 0;
  for (const { kind, text } of chunks) {
    if (kind === "same") kept += countChars(text);
    else if (kind === "add") added += countWording(text);
    else removed += countWording(text);
  }
  return { kept, added, removed };
}

type TextRange = { start: number; end: number };
type ExcludedRange = TextRange & { priorWording: string };

function trackInsertions(
  ranges: TextRange[],
  start: number,
  oldEnd: number,
  newEnd: number,
  inserted: boolean,
) {
  const delta = newEnd - oldEnd;
  const remaining = ranges.flatMap((range) => {
    if (range.end <= start) return [range];
    if (range.start >= oldEnd) return [{ start: range.start + delta, end: range.end + delta }];
    const parts: TextRange[] = [];
    if (range.start < start) parts.push({ start: range.start, end: start });
    if (range.end > oldEnd) parts.push({ start: newEnd, end: range.end + delta });
    return parts;
  });
  if (inserted) remaining.push({ start, end: newEnd });
  return remaining;
}

function projectText(
  value: string,
  start: number,
  end: number,
  ranges: ExcludedRange[],
  includePriorWording: boolean,
) {
  let result = "";
  for (const range of ranges) {
    result += value.slice(start, range.start);
    if (includePriorWording) result += range.priorWording;
    start = range.end;
  }
  return result + value.slice(start, end);
}

function updateExclusions(
  ranges: ExcludedRange[],
  before: string,
  start: number,
  oldEnd: number,
  delta: number,
  exclude: boolean,
) {
  const preceding = ranges.filter((range) => range.end < start);
  const touching = ranges.filter((range) => range.end >= start && range.start <= oldEnd);
  const following = ranges
    .filter((range) => range.start > oldEnd)
    .map((range) => ({ ...range, start: range.start + delta, end: range.end + delta }));
  if (!exclude && !touching.length) return [...preceding, ...following];
  const left = Math.min(start, touching[0]?.start ?? start);
  const right = Math.max(oldEnd, touching.at(-1)?.end ?? oldEnd);
  const priorWording = projectText(before, left, right, touching, true);
  return [...preceding, { start: left, end: right + delta, priorWording }, ...following];
}

export class DraftProcessTracker {
  private pending?: { before: string; start: number; end: number; pasted: string };
  private block?: TextRange & {
    original: string;
    exclusions: ExcludedRange[];
    insertions: TextRange[];
  };
  private latest = "";

  paste(before: string, start: number, end: number, pasted: string) {
    this.pending = { before, start, end, pasted: pasted.replace(/\r\n?/g, "\n") };
  }

  change(before: string, after: string, inputType: string) {
    const pending = this.pending;
    this.pending = undefined;
    if (before !== this.latest) this.block = undefined;
    this.latest = after;

    const clipboard =
      inputType === "insertFromPaste" &&
      pending?.before === before &&
      after === before.slice(0, pending.start) + pending.pasted + before.slice(pending.end)
        ? pending
        : undefined;
    if (
      !clipboard &&
      !/^(insertText|insertCompositionText|insertReplacementText|delete\w+)$/.test(inputType)
    ) {
      this.block = undefined;
      return;
    }
    const largePaste = clipboard && countChars(clipboard.pasted) >= minPaste;
    const block = this.block;
    if (block && before !== after) {
      let start = clipboard?.start ?? 0;
      let oldEnd = clipboard?.end ?? before.length;
      let newEnd = clipboard ? clipboard.start + clipboard.pasted.length : after.length;
      if (!clipboard) {
        while (start < oldEnd && start < newEnd && before[start] === after[start]) start++;
        while (oldEnd > start && newEnd > start && before[oldEnd - 1] === after[newEnd - 1]) {
          oldEnd--;
          newEnd--;
        }
      }
      const delta = newEnd - oldEnd;
      const inlinePaste =
        clipboard && !largePaste && start === oldEnd && block.start < start && start < block.end;
      if (clipboard && !inlinePaste && start < block.end && oldEnd > block.start) {
        this.block = undefined;
      } else if (oldEnd <= block.start) {
        block.start += delta;
        block.end += delta;
        block.exclusions = block.exclusions.map((range) => ({
          ...range,
          start: range.start + delta,
          end: range.end + delta,
        }));
        block.insertions = trackInsertions(block.insertions, start, oldEnd, newEnd, false);
      } else if (start < block.end) {
        if (start < block.start || oldEnd > block.end) this.block = undefined;
        else {
          block.exclusions = updateExclusions(
            block.exclusions,
            before,
            start,
            oldEnd,
            delta,
            !!inlinePaste,
          );
          const excluded = block.exclusions.some(
            (range) => range.end >= start && range.start <= newEnd,
          );
          const removed = wordingOnly(before.slice(start, oldEnd));
          const inserted = wordingOnly(after.slice(start, newEnd));
          const retainsInsertion =
            removed === inserted &&
            block.insertions.some((range) => range.start < oldEnd && range.end > start);
          block.insertions = trackInsertions(
            block.insertions,
            start,
            oldEnd,
            newEnd,
            !clipboard && !excluded && !!inserted && (inserted !== removed || retainsInsertion),
          );
          block.end += delta;
        }
      }
    }
    if (largePaste && !this.assess(after)) {
      this.block = {
        original: clipboard.pasted,
        start: clipboard.start,
        end: clipboard.start + clipboard.pasted.length,
        exclusions: [],
        insertions: [],
      };
    }
  }

  assess(value: string): DraftProcess | undefined {
    const block = this.block;
    if (!block || this.latest !== value) return;
    const current = projectText(value, block.start, block.end, block.exclusions, false);
    const originalSize = countChars(block.original);
    const changes = measureChanges(block.original, current);
    if (!changes) return;
    const { kept } = changes;
    const total = countChars(value);
    if (kept < minPaste || kept * 2 < total || kept * 5 < originalSize * 4) return;
    const usePriorWording = block.exclusions.some((range) => range.priorWording);
    const wording = usePriorWording
      ? projectText(value, block.start, block.end, block.exclusions, true)
      : current;
    const wordingChanges = usePriorWording ? measureChanges(block.original, wording) : changes;
    const reworded =
      wordingChanges &&
      wordingChanges.added >= 4 &&
      wordingChanges.removed >= 4 &&
      wordingChanges.added * 5 <= originalSize &&
      wordingOnly(block.original) !== wordingOnly(wording) &&
      block.insertions.some(({ start, end }) => wordingOnly(value.slice(start, end)));
    return {
      kind: reworded ? "paste_reworded" : "paste_dominant",
      percent: Math.round((100 * kept) / total),
    };
  }
}

export function draftProcessNote(evidence: DraftProcess) {
  const reworded = evidence.kind === "paste_reworded";
  return {
    heading: reworded ? "写作过程提示：建议核对可能的改写" : "写作过程提示：大段粘贴",
    detail: `输入稿约 ${evidence.percent}% 的非空白字符与一次本页粘贴的内容相同。${reworded ? "该段在提交前出现少量措辞替换，可核对原稿或引用来源。" : "单凭粘贴不能判断是否改写。"}`,
    caveat:
      "只依据本页记录；粘贴自己的稿件后修改也会出现这种记录。这不是作者、AI 来源或改写的证明，模型分数和分档不变。",
  };
}
