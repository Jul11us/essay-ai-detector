# 真实样本评测与阈值校准

评测调用网站实际的 `/api/detect` 文件上传流程，包含提取、正文预处理、分段、模型评分、全文聚合与充分度判断。阈值校准只改变全文的“较低 / 不确定 / 较高”判定边界，不修改模型，不把原始分数转换为作者概率。段落和逐句展示仍使用未校准的展示门槛。

## 样本与来源

本机样本、原始预测、报告和候选配置保存在被 Git 忽略的 `experiments/benchmark-private/`。不要把私人作文加入公开仓库。可运行 [公开 HC3 样本准备脚本](../scripts/prepare_benchmark.py)（参数与来源见 [公开语料说明](benchmark-dataset.md)），使用版本固定、能追溯原稿的中英人写/ChatGPT 问答。构造的混合稿记录拼接方法和组成样本，只单列分布。

HC3 问答不是学生作文；作者母语、教育背景通常未知，报告不能声称覆盖非英语母语作者。旧版 ChatGPT 数据不能代表所有新模型。校准/测试之间按问题组隔离，也不能证明它们未进入检测器训练集。只有经过证据核查排除训练重叠的样本，才可记录 `training_overlap=excluded`；未知应写 `unknown`，可能重叠写 `possible`。提供 `training_overlap_evidence` 说明证据，不能仅把字段改为 `excluded`。

每个样本在 `manifest.jsonl` 中占一行：

```json
{"id":"public-en-001-human","file":"samples/public-en-001-human.txt","lang":"en","label":"human","source":"有来源的数据集名称","source_url":"https://example.org/versioned-source","license":"已核查的来源许可","group_id":"original-question-001","split":"calibration","writer_group":"public_authors_unspecified","domain":"qa","training_overlap":"unknown"}
{"id":"public-en-001-ai","file":"samples/public-en-001-ai.txt","lang":"en","label":"ai","source":"同一来源记录的生成稿","source_url":"https://example.org/versioned-source","license":"已核查的来源许可","group_id":"original-question-001","split":"calibration","writer_group":"known_generation_model","domain":"qa","training_overlap":"unknown"}
```

标签只允许 `human`、`ai`、`mixed`；语言只允许 `en`、`zh`。`source` 必填，可补充 `dataset_revision`、`generated_model`、`mixed_method`、`components`。可填 `text_sha256` 核对输入文件的 SHA-256。输入文件必须在 manifest 目录之内，只接受 TXT/DOCX/PDF。

同原稿的 human/AI/mixed 版本共用 `group_id`，全部进入同一个 `split`；两个 split 只允许 `calibration` 和 `test`。脚本拒绝组泄漏、跨 split 的相同文件内容，以及用相同内容伪装成多个独立组。多个同组同类版本即使不泄漏，仍会产生统计相关，配置只标候选。旧 manifest 无 `split`、`group_id` 仍支持描述性评测，不能生成可用校准配置。

## 一次评分，可重放统计

先启动后端（`打开.bat`、`scripts/dev.sh` 或 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`）。在 `backend/` 下运行；使用项目虚拟环境或已安装 `requirements-dev.txt` 的 Python：

```powershell
python benchmark.py ../experiments/benchmark-private/public-hc3/manifest.jsonl --wait-for-models 1800 --predictions-out ../experiments/benchmark-private/public-hc3/predictions.jsonl --out ../experiments/benchmark-private/public-hc3/report.json --calibration-out ../experiments/benchmark-private/public-hc3/calibration.json --summary-out ../experiments/benchmark-private/public-hc3/summary.md
```

- `--wait-for-models 1800`：先等后端把清单里用到的语言模型加载完（最多 1800 秒）。模型还在下载或加载时不会直接失败；加载结束但某种语言没有模型时立即停止并说明。
- `--predictions-out`：每评完一份就追加写一行，进度不会因为中断而丢失。
- `--summary-out`：生成一页可读的 `summary.md`（见下文“报告读法”），不含作文正文和样本 ID，可以转给别人看。

**中途停下怎么办。** 任何一份样本被接口拒绝（例如 `too_short`、`language_mismatch`）、请求失败或你按了 Ctrl-C，脚本都会停在那一份，并提示已经保存了多少份。处理好原因后（修改或移除那份样本；改动了文件就重新生成清单），在原命令后面加 `--resume` 再运行，已保存的样本不会重算。不加 `--resume` 时，脚本拒绝覆盖已有进度的预测文件。续跑时如果同一语言的模型 ID 或权重修订变了，脚本会拒绝把两批结果混在一起，需要换一个新的预测文件重新开始。

错误信息只显示样本 ID、HTTP 状态，以及本站接口返回的固定错误代码（如 `too_short`），不回显其他响应内容。接口无法识别权重版本时，预测里的 `model_revision` 记为 `unknown`：报告照常生成，但校准会把它列为不能启用的原因。

后续直接重放预测，不再消耗模型推理时间：

```powershell
python benchmark.py ../experiments/benchmark-private/public-hc3/manifest.jsonl --predictions ../experiments/benchmark-private/public-hc3/predictions.jsonl --out ../experiments/benchmark-private/public-hc3/report.json --calibration-out ../experiments/benchmark-private/public-hc3/calibration.json --summary-out ../experiments/benchmark-private/public-hc3/summary.md
```

## 用自己收集的作文评测

学生作文才是本项目真正面向的文本。前提是作者书面同意、来源清楚，而且作文只放在本机被 Git 忽略的 `experiments/benchmark-private/` 里。

1. 建一个文件夹，例如 `experiments/benchmark-private/my-essays/`，把作文（`.txt`、`.docx` 或文字版 PDF）放进去，再写一个 `metadata.csv`（UTF-8；Excel 另存为“CSV UTF-8”即可）：

   ```csv
   file,lang,label,group_id,source,license,writer_group,domain
   essays/0001-human.txt,en,human,0001,2026 秋季课程作业,作者书面同意仅用于本机评测,non_native,argumentative
   essays/0001-ai.txt,en,ai,0001,同一题目由生成模型写作,评测者生成,generated,argumentative
   ```

   必填 `file`、`lang`（en/zh）、`label`（human/ai/mixed）、`source`。同一原稿的不同版本（人写原稿、AI 改写、混合稿）必须用同一个 `group_id`。可选 `split`（calibration/test）、`license`、`source_url`、`writer_group`、`domain`、`generated_model`、`training_overlap`（unknown/possible/excluded）和 `training_overlap_evidence`。

2. 在仓库根目录生成清单：

   ```powershell
   python scripts/build_manifest.py experiments/benchmark-private/my-essays
   ```

   脚本记录每个文件的 SHA-256；没有写 `split` 的按 `group_id` 和 `--seed` 确定性地分到校准集或测试集（默认各半，`--calibration-share` 可调），同一组永远在同一边。重复内容、组跨 split、文件不在文件夹内、`excluded` 却没有证据，都会报错并指出 CSV 的行号。文件夹不在 `experiments/benchmark-private/` 下会被拒绝，以免私人作文被提交。

3. 按上一节的命令评测，把路径换成这个文件夹。

**这类结果目前无法“启用”。** 现行校准策略要求每份样本都有公开的来源网址（`source_url`）和训练重叠排除证据，私人作文通常两者都没有，所以配置最多是 `candidate`。这不影响报告本身的价值：`summary.md` 里的误报、漏报和不确定比例，正是在你关心的作文上的实测结果。

API 只允许 `http://127.0.0.1` 或 `http://localhost`，禁用代理环境变量和重定向。异常只报告样本 ID、HTTP 状态或固定错误说明，不回显服务器正文。报告和预测文件通过字段白名单保存 ID、来源、标签、原始分数、模型 ID/权重修订、处理后的字符/词数、充分度、API 时延；不写作文正文、段落摘录或本机绝对输入文件路径。

原始预测每行至少包含 `id`、`score`、`verdict`。旧预测缺少元数据仍可统计，无法验证校准。完整预测还需 `model_id`、`model_revision`、`confidence`（`low/medium/high`）、`char_count`、`word_count`、`latency_ms`、`api_pipeline="/api/detect"`。所有分数须是有限的 0–1 数值，布尔值、NaN、Infinity、重复 ID 和缺样本均拒绝。

## 报告读法

报告给出总体，以及按语言、处理后字符长度、作者来源组别、split 和交叉分组的计数。字符长度分为 `<400`、`400–1499`、`≥1500`，与充分度长度门槛对应。未知长度单列，不猜测原稿长度。

manifest 可补充 `generation_method`（非空字符串）；报告记录保留它以及白名单中的 `source_key`、`attack_type`、`attack_method`、`data_type`、`llm_type`、`grade`、`prompt_name`、`prompt_id` 等来源信息，不复制任意 `attack_*` / `source_*` 字段或正文。新增 `generation_methods` 按原始方法分组，`generation_families` 将回译、DIPPER、polish 的 `paraphrase_*_llm`、`paraphrase_*` 及短名归为 `paraphrase`，其他已标注方法归为 `other`，缺失方法归为 `unspecified`，不从文本或文件名推断攻击。

这两种分组保留原有计数，并增加 `verdicts` 的 low/uncertain/high 零填充计数和 `ai_not_high_miss`（AI 稿判非 high / AI 样本数）；原有 `ai_low_miss` 仍仅计 AI-low。混合稿和人写稿不进入 AI 漏报分母。新增字段不改变既有总体字段或 CI 门禁，旧 manifest、预测与报告仍兼容。候选规则及未上线原因见[英文释义改写鲁棒性评测](paraphrase-evaluation.md)。

| 指标 | 分子 / 分母 | 意义 |
| --- | --- | --- |
| `human_high_false_flag` | 人写稿判较高 / 人写样本数 | 误报 |
| `ai_low_miss` | AI 稿判较低 / AI 样本数 | 漏报 |
| `human_uncertain`、`ai_uncertain` | 该类不确定 / 该类样本数 | 必须与误报、漏报一起阅读 |
| `confidence_insufficient` | 充分度为 low / 该分组总数 | 文本长度、段数等导致的判断不足 |
| `mixed_verdict_rates` | 混合稿某判定 / 混合样本数 | 仅结果分布，无二元准确率 |

率字段包含 `count`、`of`、`rate`、`wilson_ci`。分母为 0 时后两者为 `null`；零次误报也有大于零的置信上界，不能解释成误报概率为零。报告同时列出组数。Wilson 区间反映这些样本上的比例不确定度，不保证真实人群表现；相关版本、选择偏差、训练重叠均可能造成乐观估计。

时延是客户端一次完整请求的耗时，包含上传、提取、预处理和推理，排除服务器启动；报告给出均值、中位数和 P95。重放报告保留原请求的时延。不同设备、文本长度、冷启动情况不能混作性能承诺。

## CI 固定样本回归门禁

每次 PR 和 main push 都运行真实 CPU 模型与 `pytest -m golden`。CI 下载固定修订并校验 SHA-256；权重缓存键包含 `model_artifacts.py`（修订与校验和）。必须等待 `/api/status` 的 `models.en`、`models.zh` 同时为 true，不能只检查 `phase: ready`。

HC3 使用 seed `20261002`、每语言 50 对完整回答（50 人写 + 50 AI），不生成混合稿；沿用上述来源和局限，不代表通用作文准确率。样本文本每次下载到 git-ignored 目录，不能提交。`backend/tests/accuracy_baseline.json` 只保存样本身份/内容哈希汇总、模型指纹和计数。报告只含 benchmark 白名单元数据、分数与计数，不含原文，作为 CI artifact 上传；门禁表写入 Actions summary。

C-ReD 作文和论文摘录另外下载固定修订 `b90072cd218b6ebdbd1d1478ce6e439677f18192` 的 8 个 CSV，逐文件校验 SHA-256。选择完全不读取模型分数：至少 400 个已评分非空白字符和 2 个评分段，再按固定种子 `zh-ci-investigation-v1` 的 ID 哈希排序；保留完整原文，不人为插入分段或拼接。长单段可能被现有流水线按 800 字上限拆成多个评分段。每文体目标 40 人写 + 40 AI，AI 在 DeepSeek-V3、GPT-4o、Qwen-3 间按 14/13/13 分配；不足 40 的类别只取现有覆盖合格样本，当前论文人写为 23 份，不补入低覆盖稿。任一类别可用样本少于 20 时准备失败。

最初调查无法证明与 #4 拟合样本互斥；现已将提供的 1,440 行无原文排除清单提交为 `scripts/paper-composition-pr4-ci-exclusions.csv`，默认始终排除其 `(genre, original_id)`（包含同源的所有生成版本），并按原文 SHA-256 进一步排除，涵盖 pilot、calibration、confirmation。`--exclude extra.csv` 或 `--exclude extra.json` 可追加排除；CSV 使用同样列格式，JSON 为本脚本样本 ID 或原文 SHA-256 的数组。准备摘要报告剩余覆盖合格独立标题数及零原始 ID/哈希重叠。互斥结论限于已提供清单，不能据此排除模型训练重叠。

**C-ReD 在该修订未发现数据集许可证；公开下载不等于再分发授权。** 每行记录缺失许可证说明及 `training_overlap: unknown`；CI 不上传 CSV、样本文本、题目或提示词，仅上传无原文报告。此固定集用于回归，不代表完整论文或未知生成器准确率，也不构成许可证或独立验证认证。

门禁 schema v2 分别比较 `en`、`zh HC3`、`zh composition`、`zh paper`，不能用其他组的改善抵消退化。人写判 `high` 为 false flag；AI 判 **非 high（包含 uncertain）** 为 miss，与报告的 `ai_low_miss` 不同。不确定人写/AI 和低充分度 abstain 另列（可能重叠，不能相加）。固定常量 `accuracy_gate.TOLERANCE = 1` 允许每组每指标最多增加 1 份，容纳跨机器浮点漂移；改善通过并提示更新基线。样本（包括文体/分组）或模型指纹变化必须人工审核后重新录制，不可静默放行。两个报告的样本 ID 必须全局唯一。

`benchmark.run_api` 仅为 `zh` 且 `domain` 为 `composition` / `paper` 的清单行传递 `genre`；HC3 和英文不变。仍不自动启用候选配置：仅未来显式配置并通过运行时核验的文体配置才会影响判定。目前没有随仓库发布或默认启用的真实文体配置，CI 使用默认门槛。准确率任务 CPU 运行，超时上限为 15 分钟。

在已安装锁定依赖、真实权重且双模型已加载的本机，从仓库根目录运行：

```bash
python scripts/prepare_benchmark.py --pairs-per-language 50 --mixed-per-language 0 --seed 20261002 --out experiments/benchmark-private/accuracy-ci
python scripts/prepare_cred_benchmark.py --out experiments/benchmark-private/accuracy-cred
python backend/benchmark.py experiments/benchmark-private/accuracy-ci/manifest.jsonl --out experiments/benchmark-private/accuracy-ci/report.json
python backend/benchmark.py experiments/benchmark-private/accuracy-cred/manifest.jsonl --out experiments/benchmark-private/accuracy-cred/report.json
python backend/accuracy_gate.py experiments/benchmark-private/accuracy-ci/report.json experiments/benchmark-private/accuracy-cred/report.json --record
# 再次独立运行上面两条 benchmark 命令后验证（不是重放旧预测）
python backend/accuracy_gate.py experiments/benchmark-private/accuracy-ci/report.json experiments/benchmark-private/accuracy-cred/report.json
```

重新录制前确认变化有意且已评审；提交 counts-only 基线 diff，不提交语料或原始文本。依赖/分段/阈值变化造成的退化也必须先调查，不应仅为变绿覆盖基线。

## 校准与独立验证

默认策略是每个语言、每个 split 至少 30 个独立组的人写稿和 30 个独立组的 AI 稿，95% Wilson 区间；误报、漏报的上界均不得超过 20%。可用 `--min-samples-per-class`、`--confidence-level`、`--max-false-positive-rate`、`--max-false-negative-rate` 显式配置，策略随结果保存，不能隐藏为得出好看的数字而放宽过的约束。

仅使用校准集的人写和 AI 分数拟合低/高阈值，在约束内尽量减少不确定结果。混合稿不参与拟合。阈值锁定后再看独立测试集；测试分数不进入候选网格、目标或阈值选择。同一语言混用模型 ID 或修订直接报错。判定与 API 一致：`score < low` 为较低，`score >= high` 且充分度不为 `low` 才能较高，其余不确定。

| 配置状态 | 含义 | 网站行为 |
| --- | --- | --- |
| `validated` | 类别/独立组数量、可追溯元数据、训练重叠证据、校准和独立测试误报/漏报 CI 均满足策略 | 用户显式配置后，可用于适用范围内的全文判定 |
| `candidate` | 有拟合阈值，但样本不足、测试失败、训练重叠未排除或元数据不全 | 保留研究结果，继续默认门槛 |
| `unvalidated` | 缺少类别，或找不到满足校准约束的阈值 | 继续默认门槛 |

`validated` 只表示记录来源范围内通过本次策略，不是通用作文准确率。不能依据这一状态宣称句子、段落、未知母语作者或新模型已验证。很低的误报和漏报可能同时伴随大量不确定，报告不会把不确定算作检测成功。

配置核心格式如下；真实文件还含适用来源、分组计数、区间和拒绝原因：

```json
{
  "schema_version": 1,
  "profile_version": "thresholds-v2",
  "dataset_fingerprint": "manifest-metadata-sha256",
  "evaluation_unit": "document",
  "score_semantics": "raw_model_score_not_authorship_probability",
  "policy": {"max_false_positive_rate":0.2,"max_false_negative_rate":0.2,"confidence_level":0.95,"min_samples_per_class":30},
  "languages": {
    "en": {
      "model_id":"actual-model-id",
      "model_revision":"actual-weight-fingerprint",
      "status":"candidate",
      "low":0.4,
      "high":0.75,
      "reasons":["example only; requires independent validation"],
      "training_overlap":{"status":"unknown","evidence":[]},
      "counts":{"calibration":{"human":30,"ai":30,"mixed":0,"groups":30,"groups_by_label":{"human":30,"ai":30,"mixed":0}},"test":{"human":30,"ai":30,"mixed":0,"groups":30,"groups_by_label":{"human":30,"ai":30,"mixed":0}}},
      "applicability":{"char_count":{"min":400,"max":2500},"evaluation_unit":"document"}
    }
  }
}
```

配置中的 `training_overlap` 汇总原始记录的状态和证据。只要任一样本未通过排除核查，就保持 `unknown` 或 `possible`，不能启用。适用字符范围和作者组别由人写/AI 二元样本确定，混合稿的长度和构造组别不能扩展有效范围。

网站不自动寻找或启用候选文件。通过 `DETECTOR_CALIBRATION_PATH` 指定本机配置文件后启动后端，运行时仍核对语言、模型/修订、状态、训练重叠证据、样本计数、策略、独立验证指标和字符范围。失败时沿用默认门槛，并在检测结果中说明。配置只适用于全文；用户局部修改后重新聚合，若长度超出适用范围，也会恢复默认门槛。

“模型/修订”里的修订（`model_revision`）是一个指纹，算进了：权重文件（分片保存的权重包括索引和每个分片）、分词器和配置文件、运行方式（PyTorch / ONNX / ONNX INT8）、本站的打分版本号，以及参与打分的库的**主版本.次版本**（PyTorch 运行时为 torch、transformers、tokenizers；ONNX 运行时为 onnxruntime、transformers、tokenizers）。同样的权重换一个库版本可能打出不同的分数；`requirements.txt` 虽然固定了版本，本机环境仍可能装成别的版本，所以升级这些库的次版本（例如 transformers 5.23 → 5.24）后，原来的校准配置会自动失效、回到默认门槛，需要重新评测；只升补丁版本（5.23.0 → 5.23.1）不影响。当前用的版本可以在 `/api/status` 的 `inference_stack` 里看到，评测报告和 `summary.md` 也会记下评测时的版本。CI 的固定样本门禁（见上文）也比较这个指纹，所以升级这些库的次版本时，门禁会报 `models mismatch` 并在日志里打印新指纹和计数表；确认计数没有退化后，按上文重新录制基线。

```powershell
$env:DETECTOR_CALIBRATION_PATH = (Resolve-Path ../experiments/benchmark-private/public-hc3/calibration.json).Path
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

没有合格的真实验证结果时，完成评测和生成候选配置仍有价值，但不应宣称已经提高准确率或已取得生产可用阈值。实际本机结果用 `--summary-out` 写到语料目录的 `summary.md`，与原始预测、完整报告和配置一起复核。

### 中文作文与论文分别拟合

中文论文候选当前未启用，见[论文试验结果与启用条件](paper-calibration-evidence.md)。

命令行每次拟合一个文体。清单中的每条记录都须是 `lang: "zh"`，且 `domain` 与 `--genre composition` 或 `--genre paper` 一致。按题目或同一论文来源分组，不能把同题、同一原文的其他段落或 AI 版本拆开。应先冻结校准、测试分组及误报／漏报约束，再看测试结果：

```sh
python backend/benchmark.py paper.jsonl --genre paper --out paper-report.json \
  --calibration-out paper-profile.json --max-false-positive-rate 0.10 --max-false-negative-rate 0.10
```

对作文另跑一遍 `--genre composition`。两种文体都保留默认较低门槛（0.40），不会把更多 AI 样本判为较低；仅在校准集上拟合不低于 0.75、满足误差约束的最小较高门槛。配置文件中的 `test_baseline_metrics` 和 `test_metrics` 分别报告默认和候选档位，按人写误报、AI 较高、AI 较低及不确定分开看。作文保留原充分度规则；论文可在至少 400 个已评分非空白字符时将单段标为较高，仍保留低充分度提示。英文不分文体，同样可在至少 400 个已评分非空白字符时将单段标为较高（见 [英文评测](benchmark-english.md#single-paragraph-english-text)）。只有经过相同规则评测的论文配置才能启用这个例外。

有充分来源证据且配置为 `validated` 时，本地后端可分别设置 `DETECTOR_ZH_COMPOSITION_CALIBRATION_PATH` 和 `DETECTOR_ZH_PAPER_CALIBRATION_PATH`。调用 `POST /api/detect` 时在 JSON 或文件表单中显式传 `lang=zh` 和 `genre=composition` 或 `genre=paper`；不会自动猜文体。段落重测、中英分开和选段上传不支持此字段。文体配置未提供、未验证或不适用于当前模型或长度时，仍使用默认门槛。不传 `genre` 时，现有通用配置行为不变；网页不自动启用这些配置。

## 学生作文误报保护（仅调整全文档位）

`app/learner_verdict.py` 在原有全文聚合之后执行单向保护：只有原本为 `high` 的结果可能降为 `uncertain`，不新增 `high` 或 `low`，不改原始全文分数、充分度、段落分数／档位或逐句着色。

- **中文 T**：`lang=zh`、`genre != paper`、未应用任何校准配置且门槛为默认 0.40/0.75 时，中等或高充分度的全文须达到 **0.925** 才保留较高档（高充分度见下文「高充分度中文作文」）。达到边界、低充分度、低／不确定档及论文都不受此保护影响；不自动推断文体。
- **英文**：原本较高的全文还须满足 UI 逐句复核分数中位数 **≥0.30**，否则降为不确定，详见[英文评测](benchmark-english.md#studentlearner-false-flag-guards)。这不把句子分数重新加权为全文分数。
- 降档响应的 `verdict_adjustment` 包含 `code`（中等充分度 `zh_medium_high_guard`、高充分度 `zh_high_sufficiency_guard` 或 `en_sentence_median_guard`）、`observed`、`threshold`、原／新档位及 `note`；未降档时为 `null`。说明同步放入 `reading`／`explanation`。网页单段重测后的本地重聚合也执行保护；英文逐句结果不完整时保守保留不确定，提示重新检测整篇。

### 高充分度中文作文

中文 T 最初只覆盖中等充分度。高充分度（≥1500 个已评分字符、段间分数标准差 <0.15）原本豁免，但 C-ReD 作文中它反而更容易误报：校准集 7 份高充分度人写稿中 3 份判较高，而中等充分度经现有 T 后为 23/311。现在高充分度沿用同一 **0.925**，`code` 为 `zh_high_sufficiency_guard`；没有为此拟合新门槛。

校准集用 `scripts/prepare_cred_composition_calibration.py` 生成：与 CI 门禁作文集无共同 `original_id`、题目或正文，固定种子排序，不读模型分数，含 313 人写和 150 AI（DeepSeek-V3／GPT-4o／Qwen-3 各 50）。高充分度 AI 在作文中很少，另把剩余所有 ≥1500 字、与 CI 题目隔离的作文（5 人写、17 AI）计入，仅用于检查高充分度 AI 损失。

| 集合 | 人写较高：原→新 | AI 非较高：原→新 | 高充分度 AI（最低分） |
| --- | ---: | ---: | ---: |
| 校准（318 人写／167 AI） | 26→24（Wilson 5.1%–11.0%） | 4→4 | 20 份，0 份降档（0.9351；损失上界 16.1%） |
| CI 门禁作文（40／40，测试） | 4→3（2.6%–19.9%） | 0→0 | 2 份，0 份降档（0.9603） |

剩余 3 份 CI 误报均为中等充分度，全文分数 0.970、0.979、0.991，两个评分段都 ≥0.91，高于测试集最低 AI 分（0.937）。在校准集上，提高中等充分度门槛、逐句分数中位数／均值、段间差异和长度都不能在不损失 AI 较高的前提下去掉它们：例如中等门槛提到 0.938 会在测试集新增 2 份漏判，而一些 AI 作文的逐句中位数低至 0.03–0.09。作文通常只有 2 个评分段，段落层面特征几乎没有信息。

### 新的 C-ReD 开发／测试集

```sh
python scripts/prepare_chinese_composition_benchmark.py --pairs-per-split 240 --seed 20261120
```

固定 [C-ReD 修订 b90072cd218b6ebdbd1d1478ce6e439677f18192](https://github.com/HeraldofLight/C-ReD/tree/b90072cd218b6ebdbd1d1478ce6e439677f18192)，校验四个源 CSV 的 SHA-256；每个题目仅选一对 human/AI，按归一化题目分组，归一化正文哈希去重。开发和测试各 **240 对**，每个 split 各含 DeepSeek-V3／GPT-4o／Qwen-3 **80 篇** AI。选样只用固定种子、长度与语言，不读模型分数。输出位于被 git 忽略的 `experiments/benchmark-private/cred-composition/`，`preparation.json` 记录源文件哈希、版本及许可限制。`dev` 是规则开发集，不是 `benchmark.py` 的 `calibration` 配置。

这是新的可重建选样，**不是** PR #4 无构建器的 120 对测试集。C-ReD 论文称其来源为网上收集的高考高分范文，**未核验每篇真实学生作者**；固定修订未找到许可文件，仅用于本地研究，不分发原文。题目隔离不能证明与检测模型训练集独立，训练重叠仍为 `unknown`。

### 全文 API 路径结果

相同真实模型、默认门槛、所有校准关闭；基线为本分支起点 `52cb440` 的默认行为，不是旧研究的英文单段规则。下表按人写较高和 AI 较高／不确定／较低计数：

| 中文集 | 人写 n | 人写较高：原→T | AI n | AI 较高：原→T | AI 不确定：原→T | AI 较低 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| C-ReD 开发 | 240 | 46→18 | 240 | 222→218 | 18→22 | 0 |
| C-ReD 测试 | 240 | 33→10 | 240 | 206→203 | 34→37 | 0 |
| HC3 校准 | 25 | 0→0 | 25 | 0→0 | 25→25 | 0 |
| HC3 测试 | 25 | 0→0 | 25 | 0→0 | 25→25 | 0 |

测试集减少 **23/33** 个既有误报，损失 **3/206（1.46%）** 个既有 AI 较高判定，全部转为不确定。开发集损失 4/222 个 AI 较高。不能据此宣称所有学生作文都受益。

中英文合计 2,480 份学生研究输入经实际 `/api/detect` 复核，逐文检查与离线冻结的中文 T／英文中位数 .30 一致，并检查全文分数及段落档位不变；各语料、各 split 对当前主分支基线新增人写较高均为 **0**。私有结果位于 `experiments/benchmark-private/student-rules/implemented-documents.jsonl`、`implemented-results.json`；不提交原文。HC3 固定 CI 集及额外中文作文／论文门禁集另有前后报告和重录基线；英文相对旧门禁的 AI 较高损失必须同时披露，不能把重录后的通过当作没有取舍，见英文文档。

本规则是开发集比较后的保守判定保护，不是概率校准；完整研究仍有既往看过部分英文／HC3 测试结果、题材和作者群体覆盖有限、训练重叠未知等限制。未更改中文论文阈值或其校准启用条件。
