import { useId, useRef, useState, type FormEvent } from "react";
import { version } from "../package.json";
import { submitFeedback, type FeedbackLabel } from "./api";
import type { DetectOk } from "./types";

const labels = { human: "人写的", ai: "AI 写的", uncertain: "不确定" } as const;

export function FeedbackButton({ data, text, bilingual }: { data: DetectOk; text: string[]; bilingual: boolean }) {
  const formId = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [expected, setExpected] = useState<FeedbackLabel | "">("");
  const [note, setNote] = useState("");
  const [consent, setConsent] = useState(false);
  const [status, setStatus] = useState<"idle" | "saving" | "saved" | "error">("idle");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!expected || !consent || status === "saving") return;
    setStatus("saving");
    try {
      await submitFeedback({
        text, document_length: data.document_length, lang: data.lang,
        scope: bilingual ? "bilingual_section" : "document",
        expected, note, consent: true, app_version: version,
        result: {
          verdict: data.verdict, score: data.score, confidence: data.confidence,
          model_id: data.model_id, model_revision: data.model_revision,
          genre: data.calibration?.genre, adjustment: data.verdict_adjustment?.code,
        },
      });
      setStatus("saved");
      setOpen(false);
      setExpected("");
      setNote("");
      setConsent(false);
      trigger.current?.focus();
    } catch {
      setStatus("error");
    }
  }

  const saving = status === "saving";
  return <>
    <button ref={trigger} type="button" className="text-btn" aria-expanded={open}
      aria-controls={formId} aria-disabled={saving} onClick={() => {
        if (saving) return;
        setOpen(!open);
        setStatus("idle");
      }}>判错了</button>
    <div id={formId} className="feedback-panel" hidden={!open}>
      <form className="feedback-form" onSubmit={(event) => void submit(event)}>
        <h3>报告误判</h3>
        <p className="fine">仅在本机保存本次评分正文、检测结果和反馈，供回归测试使用，不会上传。请勿提交包含隐私信息或未经授权的正文。</p>
        <label className="feedback-field">
          你认为这部分文字是
          <select value={expected} required disabled={saving} onChange={(event) => setExpected(event.target.value as FeedbackLabel | "")}>
            <option value="">请选择</option>
            {Object.entries(labels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="feedback-field">
          补充说明（选填）
          <textarea value={note} maxLength={1000} rows={2} disabled={saving} onChange={(event) => setNote(event.target.value)} />
        </label>
        <label className="feedback-consent">
          <input type="checkbox" checked={consent} required disabled={saving} onChange={(event) => setConsent(event.target.checked)} />
          我同意将评分正文保存在本机，作为回归测试样本。
        </label>
        {status === "error" && <p className="fail" role="alert">未能保存反馈，请重试。</p>}
        <button type="submit" className="go" disabled={!expected || !consent || saving}>
          {saving ? "正在保存…" : "保存反馈"}
        </button>
      </form>
    </div>
    {status === "saved" && <p className="fine feedback-saved" role="status">反馈已在本机保存。</p>}
  </>;
}
