export type Lang = "zh" | "en" | "bi";
export type ScoreLang = "zh" | "en";
export type Verdict = "low" | "uncertain" | "high";
export type Confidence = "low" | "medium" | "high";
export type VerdictAdjustment = {
  code:
    | "zh_medium_high_guard"
    | "zh_high_sufficiency_guard"
    | "en_sentence_median_guard"
    | "long_document_high_guard";
  observed: number | null;
  threshold: number;
  original_verdict: "high";
  verdict: "uncertain";
  note: string;
  scored_sentences?: number;
  pending_sentences?: boolean;
  score?: number;
  min_score?: number;
  high_segment_share?: number;
  min_high_segment_share?: number;
};
export type SentenceReview = {
  state: "reviewed" | "pending" | "revise";
  note: string;
  updated_at: string;
};
export type DetectionScope = {
  source_name: string;
  source_sha256: string;
  total_blocks: number;
  selected_blocks: number;
  total_chars: number;
  selected_chars: number;
  excluded: { text: string; reason: string }[];
  note: string;
};
export type DraftProcess = { kind: "paste_dominant" | "paste_reworded"; percent: number };

export type SentenceHit = {
  review?: SentenceReview;
  text: string;
  score: number | null;
  verdict: Verdict | null;
  highlight: "high" | "mid" | null;
  observations?: MarkerHit[];
};

export type MarkerHit = { phrase: string; count: number };

export type Rhythm = {
  lengths: number[];
  mean: number;
  cv: number;
  label: string;
  note: string;
  truncated: boolean;
};

export type ParagraphHit = {
  index: number;
  excerpt: string;
  /** 这一评分单元的全文。单段重测和逐句定位都用它，摘录只留给复制结果。 */
  text?: string;
  joins_previous?: boolean;
  /** 原正文中对应这一打分单元的长度，按后端整篇长度规则计算。 */
  source_length?: number;
  score: number;
  verdict: Verdict;
  /** 去空白后的字符数，也就是该段在全文里的权重。 */
  char_count: number;
  /** undefined：排队中或正在逐句打分。null：被跳过，等学生自己点。[]：失败。 */
  sentences?: SentenceHit[] | null;
  sentenceNote?: string;
};

export type DetectOk = {
  draft_process?: DraftProcess;
  writing_process?: WritingProcess;
  version_history?: DocumentVersion[];
  detection_scope?: DetectionScope;
  score: number;
  verdict: Verdict;
  confidence: Confidence;
  mixed_variance: boolean;
  paraphrase_review?: boolean;
  second_opinion_score?: number;
  char_count: number;
  word_count: number;
  model_id: string;
  model_revision?: string | null;
  calibration?: CalibrationInfo;
  document_length?: number;
  long_document?: { length: number; threshold: number };
  verdict_adjustment?: VerdictAdjustment | null;
  lang: ScoreLang;
  explanation: string;
  basis: string;
  reading: string;
  review_risk: "likely_ok" | "unclear" | "likely_flag";
  review_label: string;
  review: string;
  disclaimer: string;
  markers?: MarkerHit[];
  rhythm?: Rhythm;
  paragraphs: ParagraphHit[];
  ignored?: { text: string; reason: string }[];
};

export type CalibrationInfo = {
  genre?: string | null;
  status: "default" | "candidate" | "unvalidated" | "validated";
  applied: boolean;
  low: number;
  high: number;
  evaluation_unit: "document";
  note: string;
  profile_version?: string;
  dataset_fingerprint?: string;
  counts?: {
    calibration?: { human: number; ai: number; mixed: number };
    test?: { human: number; ai: number; mixed: number };
  };
  applicability?: {
    char_count?: { min: number; max: number };
    source_domains?: string[];
    writer_groups?: string[];
  };
};

export type SectionErr = { error: string; message: string };

export type BilingualOk = {
  draft_process?: DraftProcess;
  writing_process?: WritingProcess;
  version_history?: DocumentVersion[];
  detection_scope?: DetectionScope;
  lang: "bi";
  note: string;
  disclaimer: string;
  en: DetectOk | SectionErr | null;
  zh: DetectOk | SectionErr | null;
};

export type VersionOutcome =
  | Omit<DetectOk, "version_history" | "writing_process">
  | Omit<BilingualOk, "version_history" | "writing_process">;
export type DocumentVersion = {
  id: string;
  label: string;
  created_at: string;
  kind: "initial" | "manual" | "recheck" | "restore";
  result: VersionOutcome;
};
export type WritingEventKind = DocumentVersion["kind"] | "checkpoint" | "review";
export type WritingEvent = {
  id: string;
  kind: WritingEventKind;
  label: string;
  created_at: string;
  updated_at: string;
  origin: "action" | "version";
  version_id?: string;
  comparison_base_id?: string;
  review?: {
    lang: ScoreLang;
    paragraph_index: number;
    sentence_index: number;
    excerpt: string;
    state: SentenceReview["state"] | null;
    note: string;
    updates: number;
  };
};
export type WritingProcess = {
  events: WritingEvent[];
  total_events: number;
  rechecks: number;
  reviews: number;
};

export function isBilingual(x: { lang: string }): x is BilingualOk {
  return x.lang === "bi";
}

export function isSectionErr(x: DetectOk | SectionErr): x is SectionErr {
  return "error" in x;
}

export type DetectErr = { error: string; message: string };

export type Status = {
  phase: "downloading" | "ready" | "error";
  detail: string;
  models: { zh: boolean; en: boolean };
  /**
   * 加载线程是否还在跑。false 表示 `models` 已经是最终结果（就绪或失败），
   * 前端据此停止轮询——光看 `phase` 分不清中文是「还在下」还是「失败了」。
   */
  loading: boolean;
  /** 实际推理后端。没导出 ONNX 时两边都是 pytorch。 */
  runtime?: { zh: string; en: string };
  /** 实际使用的分类头，以及 softmax 头里 AI 类的下标（sigmoid 头为 null）。 */
  heads?: {
    zh: { kind: "softmax" | "sigmoid" | null; ai_index: number | null };
    en: { kind: "softmax" | "sigmoid" | null; ai_index: number | null };
  };
  /** 中文分类头的方向自检实测值；方向反了中文会直接不可用，这里不会出现。 */
  label_check?: Record<string, { ai_style: number; human_style: number }>;
};
