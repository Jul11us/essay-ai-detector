# 长文档整篇「较高」校准

超过原长度上限（中文 10000 个非空白字符、英文 8000 词）的文档按段评分、按段长加权汇总。分段上线时整篇「较高」一律降为「不确定」（`long_document_high_guard`），因为这一长度的阈值未经验证。本文件记录用于验证的长文本集、得到的规则和证据。

## 规则

只对英文放开。英文长文档原始档位为「较高」时，还须同时满足：

- 全文加权分数 ≥ `LONG_DOCUMENT_HIGH_MIN_SCORE`（90%）；
- 原始分达到较高门槛（75%）的评分段占全部评分段 ≥ `LONG_DOCUMENT_HIGH_MIN_SEGMENT_SHARE`（70%），按段数计，不按字数，防止少数长段拉高全文；
- 再通过短文档已有的英文逐句中位数保护（30%）。

任一条件不满足即降为「不确定」，`verdict_adjustment` 记录 `score`、`min_score`、`high_segment_share`、`min_high_segment_share`。中文长文档（`LONG_DOCUMENT_HIGH_LANGS` 不含 `zh`）仍一律降为「不确定」：下文 5 篇 Hans 人类长论文中有 4 篇全文 95%–99%、高分段占比 95%–100%，与 AI 长文无法用这些特征区分。原始分数和段落档位不变。常量在 `backend/app/learner_verdict.py`，前端 `frontend/src/aggregate.ts` 在单段重测后用同样的值重算。

## 评测集

`scripts/prepare_long_document_benchmark.py` 采集，选择只用固定哈希、长度和语言，不读检测分数。正文只保存在 git 忽略的 `experiments/benchmark-private/long-documents/`。每篇都超过原上限，且在 200000 字符的长文档预算内。

| 语言 | 标签 | 来源 | 许可 | 注意 |
| --- | --- | --- | --- | --- |
| en | human | 维基百科特色条目，取 2022-11-30 前最后一个修订 | CC BY-SA 3.0 | 早于 ChatGPT 发布；可能在模型训练语料中 |
| en | human | Project Gutenberg 公有领域书籍 | 美国公有领域 | 每位作者一组；可能在训练语料中 |
| en | human | `prepare_independent_benchmark.py` 已准入的长 arXiv 论文 | CC BY/BY-SA/CC0 | 出版方署名，不能证明未受 AI 帮助 |
| zh | human | 中文维基百科特色/优良条目，2022-11-30 前修订 | CC BY-SA 3.0 | 同上 |
| zh | human | 已准入的 Hans 长论文 | CC BY | 同上 |
| en/zh | ai | [LongWriter-6k](https://huggingface.co/datasets/zai-org/LongWriter-6k) 长篇生成 | Apache-2.0 | 单一生成模型家族，泛化到其他模型未验证 |

按来源组（条目修订、作者、提示词）确定性地分为 calibration / test，同组不跨 split。

## 复现

```bash
.venv-detector/bin/python scripts/prepare_long_document_benchmark.py \
  --independent experiments/benchmark-private/long-independent/manifest.jsonl
D=experiments/benchmark-private/long-documents
.venv-detector/bin/python scripts/evaluate_long_documents.py $D/manifest.jsonl --out $D/scores.jsonl
.venv-detector/bin/python scripts/fit_long_document_rule.py $D/scores.jsonl
```

`evaluate_long_documents.py` 用真实模型在进程内评分，只绕过长文档保护以记录原始档位、短文档保护结果和段落特征；输出只有 id、标签和数字，不含正文。`fit_long_document_rule.py` 打印各语言/split 的结果与 Wilson 95% 区间，并逐篇列出会被判「较高」的人类文档；有任何一篇即退出码 1。

## 结果

345 篇全部评分（CPU 与 T4 重复评分的 93 篇分数相差 ≤ 0.0001、档位一致）。1 篇 Gutenberg 书超出 1000 段预算被拒（`too_long`），不计入。阈值 90%/70% 只看 calibration 选定，test 只用于验证。

| 语言 | split | 标签 | n | 原始较高 | 最终较高 | Wilson 95% |
| --- | --- | --- | ---: | ---: | ---: | --- |
| en | calibration | ai | 39 | 39 | 39 | [0.910, 1.000] |
| en | calibration | human | 51 | 2 | 0 | [0.000, 0.070] |
| en | test | ai | 41 | 41 | 41 | [0.914, 1.000] |
| en | test | human | 48 | 1 | 0 | [0.000, 0.074] |
| zh | calibration | ai | 45 | 45 | 0 | — |
| zh | calibration | human | 43 | 2 | 0 | — |
| zh | test | ai | 35 | 35 | 0 | — |
| zh | test | human | 42 | 3 | 0 | — |

英文人类（维基、Gutenberg、arXiv）全文最高 0.762、高分段占比最高 0.531；原始较高的 3 篇（2 篇 arXiv、1 篇 Gutenberg）都低于两条门槛。英文 AI 全文最低 0.910、占比最低 0.773。逐篇检查：没有人类文档最终判「较高」。

中文若同样放开，AI 判较高 73/80（7 篇被中等充分度保护拦下），但人类会新增 4 篇较高（Hans 论文 `long-zh-human-275f5a4c9ed7`、`35c35c816c7c`、`41b7a0759781`、`6d2a26739ad3`），违反「不得新增人类较高」，所以中文不放开。中文维基人类最高 0.780、占比 0.667，问题集中在论文体裁，需要更多授权中文长论文后再评估。

局限：AI 样本只有 LongWriter 一个模型家族；人类维基和公有领域书可能在训练语料里，分数可能偏低于真实学生长文；样本量下人类较高率的 95% 上界约 7%。

