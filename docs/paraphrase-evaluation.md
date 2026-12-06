# 英文释义改写鲁棒性评测

首轮只评估逐句信号和 RADAR，未改变判定流程，这两类候选不采用。后续商业许可候选只提供**默认关闭的英文复核开关**，不改变默认评分，见下文。

## 数据与隔离

使用 `scripts/prepare_english_benchmark.py` 构建的 760 份英文语料，其中 DetectRL arXiv 测试子集为 120 份人写摘要、120 份 AI 摘要。原始数据固定到 DetectRL 提交 `3472f0ae3cc81133c821e901f6d5c8f79c60dd23`。AI 的上游 `data_type` 保存为 manifest 的 `generation_method`，释义改写包括 `paraphrase_back_translation_llm`、`paraphrase_dipper_llm`、`paraphrase_polish_llm`。

另从同一版本的 arXiv **train** 构建调参集：100 份人写摘要、三种释义各 20 份、其他 AI 40 份。按带固定种子 `paraphrase-eval-2026-v1` 的 SHA256 顺序选取，排除整个上游 test 中规范化后相同的文本。与报告集没有规范化完全重复，也没有五词片段 Jaccard ≥0.3 的文本对；因缺少原论文 ID，不能排除语义或原稿关联。规则仅在这 200 份调参样本上选择并冻结，之后评估原 240 份 DetectRL 测试样本，以及 760 语料中的全部 360 份人写稿（DetectRL、ELLIPSE、Ghostbuster 各 120 份）。报告集未用于再次调参。

Vanguard 的 15 份 AI `low` 漏报中，11 份为释义改写：**9 份回译、2 份 DIPPER**。9 份回译的分数为 `0, 0, 0, 0, .0067, .0135, .0203, .0569, .1098`，多数已经接近人写分布，并非仅差一点达到门槛。另 4 份是词级或字符/词级攻击。充分度规则会压制 `high`，但不会产生 `low`，所以这 15 份是低分问题，不能归因于覆盖不足。

## 候选规则与留出结果

调参目标优先提高释义检出，再提高其他 AI 检出；升级 `high` 要求调参人写稿新增 `high` 为零，升级复核允许最多 5/100 份人写稿新增非 `low`。候选始终保留已有较高判定，不降级：

- **当前**：原 Vanguard 流程，含充分度限制。
- **A-review**：全文分数 ≥.10，且至少 10% 可评分句的现有句分数 ≥.60 时，`low` 升为 `uncertain`。
- **A-full**：在 A-review 上，至少 25% 可评分句分数 ≥.60 时升为 `high`，不设全文分数下限，也不受原充分度压制。
- **R-combo**：当前判定与 RADAR 判定取较高档；RADAR 的调参分界为 `.0436580628156662 / .34589001536369324`。

句分数仍是原有的 `min(单句, 前后句上下文)`，比例规则至少需要一句命中。逐句网格覆盖分数切点 `.5/.6/.75/.9/.95`、最少命中句数 `1/2/3/4`、比例 `.1/.25/.5/.75`、全文分数下限 `0/.1/.4`；RADAR 门槛来自调参分数及其相邻上浮点数，并比较默认 `.4/.75`。先最大化调参释义命中，再比较全部 AI 命中，平手优先更少人写升级和更严格门槛。

下表各格均为 **low / uncertain / high**，不是作者概率：

| 留出组别 | n | 当前 | A-review | A-full | R-combo |
| --- | ---: | --- | --- | --- | --- |
| AI 回译 | 17 | 9/8/0 | 8/9/0 | 7/3/7 | 0/6/11 |
| AI DIPPER | 10 | 2/8/0 | 2/8/0 | 2/0/8 | 1/1/8 |
| AI polish | 11 | 0/8/3 | 0/8/3 | 0/0/11 | 0/4/7 |
| 其他 AI | 82 | 4/52/26 | 4/52/26 | 4/8/70 | 0/20/62 |
| DetectRL 人写摘要 | 120 | 113/7/0 | 111/9/0 | 111/8/1 | 103/17/0 |
| ELLIPSE 英语学习者人写作文 | 120 | 103/15/2 | 98/20/2 | 98/17/5 | 6/69/45 |
| Ghostbuster 人写作文 | 120 | 117/3/0 | 92/28/0 | 92/23/5 | 37/74/9 |

A-full 使 ELLIPSE 误报 **2→5**，R-combo 使其 **2→45**，均不满足英语学习者安全要求。原 11 份低分释义漏报中，A-review 仅使 1 份进入不确定，A-full 使 1 份进入不确定、1 份进入较高；R-combo 使 6 份进入不确定、4 份进入较高，仍漏 1 份。A-review 虽不新增 `high`，却使 360 份人写稿新增 32 份不确定，仅恢复 1 份低分漏报，不采用。RADAR 仅把低分稿升为不确定的保守组合也会新增 187 份人写不确定；仅对 Vanguard `low` 允许 RADAR 升高，ELLIPSE 仍有 32/120 份 `high`。

## 第二检测器与限制

评估的唯一第二检测器为 [TrustSafeAI/RADAR-Vicuna-7B](https://huggingface.co/TrustSafeAI/RADAR-Vicuna-7B)，修订 `4ff1f23a69a36aa1df47b0933be6279f1b896c9b`。它是约 3.55 亿参数的 RoBERTa-large 检测器，不是推理时运行 7B 生成模型；约 1.42 GB 权重可下载、本机 CPU 可运行。模型卡明确限定**非商业用途**，不能因可公开下载就用于商业产品。

按作者实现取类别 0 为 AI，最多读取前 512 token。双线程 CPU、batch=1、50 份调参摘要的热启动串行耗时（分词、前向、softmax）中位数 .625 秒，P95 1.160 秒，不含下载和加载。它对部分 Vanguard 近零分回译有互补信号，但对 ELLIPSE 的分数中位数为 .2561，而 DetectRL 人写摘要仅 .0098，显示仅摘要调参不能保证作文安全。即使用未调参的 .75 高门槛，ELLIPSE 仍误报 17/120。

所有摘要均未触发 RADAR 截断；62 份 ELLIPSE、66 份 Ghostbuster 作文被截到前 512 token。整篇调用现有逐句接口还使 3 份 ELLIPSE、23 份 Ghostbuster 达到 40 句上限。上述结果只适用于此已测流程，不代表未验证的全文滑窗方案，也不证明任一语料未进入模型训练集。数据与评测脚本保留在本机，不提交权重、原文或私人语料。

## 后续候选的准入条件

1. 调参分配必须包含英语学习者人写作文，按来源、原稿组隔离；不要仅在摘要上调参。
2. 在触碰最终报告集之前冻结候选和门槛；本轮已查看的报告集不可再充当新候选的独立验证集。
3. 相对当前流程，独立留出的人写稿必须**新增 `high` 为零**，尤其单列 ELLIPSE 等英语学习者组；同时披露人写不确定的增加，不能以大量弃权掩盖误报。
4. 按回译、DIPPER、polish 和来源分别报告 AI-low、AI-not-high、充分度与人写误报；将覆盖规则修复与低分鲁棒性改善区分开。
5. 核查许可证、训练重叠、CPU 时延和长文截断；通过既有回归测试与准确率门禁不等于通过这些准入条件。

## 商业许可候选与可选复核

第二轮保留原 200 份 DetectRL-train 调参文本，另加 200 份与报告集隔离的 ELLIPSE 人写作文，8/9/10/11/12 年级分别为 45/20/45/45/45 份，涵盖中学生和英语学习者。共 400 份调参文本（300 人写、100 AI）；与报告集规范化完全重复及五词 Jaccard ≥.3 均为零。ArguGPT 人写部分未在本机提供，上游因授权限制未公开原文，没有以机器稿替代。报告集仍为 480 份：240 DetectRL（含 120 人写），另加 ELLIPSE、Ghostbuster 人写各 120 份，即人写总数 360，不是额外增加 360 份。

| 候选 | 固定修订 | 许可与来源核查 | 结果 |
| --- | --- | --- | --- |
| OpenAI RoBERTa-base | `6cba99c003b711c7fe94f8a3aa2be35a792cb6fa` | MIT 模型卡；上游 `b76f67c651fea691b37abe01a6de762bc43330e7` 有完整 MIT LICENSE；HF 快照无单独 LICENSE。2019 年 WebText/GPT-2 微调，无上述四种评测数据的声明训练重叠 | 采用可选 review-only |
| Oxidane/TMR | `0ceddea903015ef99cbaa040a4d8a216aed9c683` | 模型卡明确 MIT，无单独 LICENSE；声明 5 万份 RAID 训练，具体样本/攻击配比未公开 | 学习者安全门槛下恢复 0/11，不采用 |
| Fakespot RoBERTa | `f9cdb14d1f8b105f597d80fa7b56f20c6ea0e9db` | Apache-2.0；公开训练来源含 Ghostbuster，留出独立性无效 | 评分前排除 |
| Desklib / tropa-mini | `5fdea974cd4287c61674951ec78803aa274e2fb7` / `10fecd0856ed65ddfe92b88416b0a1e1350d8fb8` | 分别声明 MIT / Apache-2.0，约 1.74 / 1.7 GB 权重超过本轮约 1.5 GB 预算 | 不评分 |
| SuperAnnotate | `74b2b8580915c202607c09f64f8170eaa87a6a14` | 自定义 SAIPL，不在本轮允许的宽松许可列表 | 不评分 |

两个实测模型的 RoBERTa-base 底座均声明 MIT。TMR 训练来源 RAID 与 DetectRL 共用 arXiv；检查 RAID 的 493 份完整初始人写摘要块，与本轮 880 份文本无规范化完全重复及 Jaccard ≥.3 匹配，但不能证明其未公开训练选择没有同源论文。OpenAI 原始微调早于具名评测集，仍不能穷尽排除底座或 WebText 原文重叠。许可与来源声明不等于法律审查或完全无污染证明。

只用调参集冻结：OpenAI review-only 在 Vanguard 最终 `low` 且第二模型 AI 概率 ≥`0.2915322184562683` 时升为 `uncertain`。它不产生 `high`、不降级、不改变 Vanguard 原始分或段落分数。第二模型读取评分正文前 512 token，softmax 下标 **0=Fake（AI），1=Real**。review 门槛选择最大化调参低分释义恢复，并限制每个人写来源中原 `low` 新增不确定不超过 5%。调参集新增人写 `high` 为零。

下表是**早于 main 英文充分度变更**的历史留出结果，第二模型当时读取原始文本，未应用生产预处理。均为 low / uncertain / high；报告集没有用于再调参：

| 留出组别 | n | 当时 Vanguard | OpenAI review |
| --- | ---: | --- | --- |
| AI 回译 | 17 | 9/8/0 | 3/14/0 |
| AI DIPPER | 10 | 2/8/0 | 2/8/0 |
| AI polish | 11 | 0/8/3 | 0/8/3 |
| 其他 AI | 82 | 4/52/26 | 4/52/26 |
| DetectRL 人写 | 120 | 113/7/0 | 113/7/0 |
| ELLIPSE 人写 | 120 | 103/15/2 | 100/18/2 |
| Ghostbuster 人写 | 120 | 117/3/0 | 99/21/0 |

恢复原 11 份低分漏报中的 **6/11，全部只升为不确定**；360 人写稿**新增 high 为零**，新增不确定 **21 份（ELLIPSE 3、Ghostbuster 18）**。TMR 默认 .75 高门槛把 117/120 ELLIPSE 标高；调参后保守门槛恢复 0/11。OpenAI combo 虽在此报告集也没有新增人写 high，但调参高门槛紧贴一个人写分数，接近数值饱和，两个升级 high 的漏报仅略超门槛，缺少数值/跨域稳定性；**不实现 combo 或其 high 门槛**。

main 随后允许英文参与评分文字 ≥400 字符时，单段也可为 high。本功能保留该默认行为；下表为当前 main 基线与生产 API 的 480 份实测结果，第二模型读取与 Vanguard 相同的预处理正文，门槛保持冻结、不重新调参。与历史结果相比，66 份 DetectRL AI 从 uncertain 变 high，是 **main 的充分度变化，不是第二模型升级**：

| 留出组别 | n | main 当前 Vanguard | main + OpenAI review |
| --- | ---: | --- | --- |
| AI 回译 | 17 | 9/4/4 | 3/10/4 |
| AI DIPPER | 10 | 2/0/8 | 2/0/8 |
| AI polish | 11 | 0/0/11 | 0/0/11 |
| 其他 AI | 82 | 4/6/72 | 4/6/72 |
| DetectRL 人写 | 120 | 113/7/0 | 113/7/0 |
| ELLIPSE 人写 | 120 | 103/15/2 | 101/17/2 |
| Ghostbuster 人写 | 120 | 117/3/0 | 99/21/0 |

生产实测仍恢复 **6/11** 低分释义漏报，新增人写 high 为零；新增人写不确定为 **20 份（ELLIPSE 2、Ghostbuster 18）**。相较历史 review 结果共 **67 份差异：66 份来自 main 充分度变化，另 1 份来自空白预处理**。历史评测中的一份 ELLIPSE 作文带六个末尾空格；同一模型读原文约为 **0.32**，读生产流程去空格后的正文约为 **0.21**，跨过冻结复核门槛，因而保留 low。没有为匹配旧缓存恢复空格，也没有修改门槛或默认 Vanguard 行为。按生产文件提取与正文预处理重建全部 480 份离线期望后，与已捕获的实测 API 档位差异为 **0**。

这说明第二模型对末尾空白敏感，结果不能视为稳定的作者概率；也是功能继续**默认关闭、仅供主动选择复核并等待进一步验证**的原因。跨设备数值检查之外，还需验证格式、空白等不改变语义的扰动，不能把这次修正当作新独立留出验证。

OpenAI 权重约 501 MB；双线程 CPU、batch=1、50 份均衡调参摘要热启动中位 .208 秒，均值 .231 秒，P95 .510 秒，不含加载；峰值进程约 854 MiB（另加已驻留 Vanguard）。TMR 中位 .186 秒，P95 .380 秒。所有 DetectRL 报告摘要未截断；62 份 ELLIPSE、66 份 Ghostbuster 只读前 512 token，全文滑窗尚未验证。

启用方式见[本地开发说明](local-development.md#可选英文第二模型复核默认关闭)。开关默认关闭；缺模型或加载失败不影响主模型就绪，检测响应保持原样。只作用于英文整篇检测，不作用于中英分开、段落或逐句接口。成功运行才附加 `second_opinion_score` 与 `paraphrase_review`，升级时解释明确说明是第二模型建议人工复核，不是生成证据。默认准确率基线、黄金值和 CI 下载均不改变。

默认开启之前仍需全新、未用于候选筛选的学习者/中学生独立留出集，覆盖更多写作来源与生成器，验证跨设备数值稳定性和长文截断，并确认新增人写不确定的产品代价可接受。旧报告集已被多轮查看，不能当作全新外部验证。

## 新候选：Desklib 与 tropa-mini

这一轮衡量的是：**在现有可选 OpenAI 复核之后，能否找回更多仍被判 low 的回译文本，而不让任何一份人写稿新增复核？** 仍只考虑 `low → uncertain`，不跳过现有 English high 的充分度和逐句保护，也不把不确定计为较高。开发和留出各自包含英语学习者及中学生作文；门槛在开发集冻结后才给留出集打分。两种候选都只读与现有复核相同的生产预处理正文。

| 候选 | 固定修订 | 许可、训练来源及推理 |
| --- | --- | --- |
| [Desklib](https://huggingface.co/desklib/ai-text-detector-v1.01/tree/5fdea974cd4287c61674951ec78803aa274e2fb7) | `5fdea974cd4287c61674951ec78803aa274e2fb7` | 模型卡声明 MIT，基于 MIT DeBERTa-v3-large，列出 RAID；完整训练样本未知。按模型卡对前 768 token 做掩码均值池化，再取单分类 logit 的 sigmoid。模型卡示例门槛 .5。 |
| [tropa-mini](https://huggingface.co/wasitaigeneratedcom/tropa-mini-ai-text-detector/tree/10fecd0856ed65ddfe92b88416b0a1e1350d8fb8) | `10fecd0856ed65ddfe92b88416b0a1e1350d8fb8` | 模型卡声明 Apache-2.0，NOTICE 保留 Desklib/微软 MIT 归属；再训练数据未逐项披露。取前 768 token 的掩码均值池化、`1 − softmax(human)`；比较模型卡四舍五入的 .976 门槛。未评估模型卡建议的长文分块。 |

两个约 1.7 GB 的模型使用固定 safetensors 权重、本机 CPU 推理，不启用远程模型代码，不向外发送文本。模型卡和发布时间都不能证明这些评测文本未见于训练。

开发集使用 DetectRL arXiv train；测试使用同一修订的 arXiv test，排除本页前两轮 760 份语料中出现的 DetectRL 文本。同一原论文无法跨 split 链接（上游没有原文 ID），不是作者级隔离。ELLIPSE 分别取同一固定修订的官方 train 和解压后的官方 test，按题目跨部分隔离；PERSUADE 明确非 ELL 的 6–12 年级作文同样按题目分开，与 ELLIPSE 共享题目时保持同侧。非 ELL 不代表已核实母语。Ghostbuster 留出按作文 ID 排除旧报告的 120 份人写稿。所有入选文本跨部分规范化去重；跨部分五词片段 Jaccard 最大值为 .0385。不将这次 PERSUADE 选样声称为与以往其他功能研究完全无重合。

开发集只在固定网格 `.01, .02, …, .99, .995, .999, .9999` 上选门槛。要求新增人写 `uncertain` 为零，且至少额外找回一份回译 AI；先尽量多找回回译，再比较所有 AI，平手用较严格门槛。若没有合格门槛，记录为未冻结；作者给出的门槛仅作为预先指定的诊断，不可用于代替冻结结果。不允许用留出数据调高门槛后再宣称通过。两种基线均基于当前英文 document pipeline（含句中位数保护），第二列基线另启用当前 OpenAI 复核。

### 开发集结果（358 份）

Desklib 冻结门槛为 **.95**，在现有可选复核之上找回 **1/7** 仍为 low 的回译和 **1/2** 仍为 low 的 DIPPER，250 份人写稿无新增复核。tropa-mini 未找到合格门槛：模型卡 .976 门槛没找回任何回译，反而新增 3 份 Ghostbuster 人写复核。Desklib 模型卡 .5 门槛同样只找回 1 份回译，却新增 10 份人写复核（ELLIPSE/PERSUADE/Ghostbuster/DetectRL 人写分别 3/1/4/2）。

各格依次为 **low / uncertain / high**。非 low 表示“进入较高档位或需要人工复核”，不等于确认为 AI。

| 开发组别 | n | Vanguard | + OpenAI | + OpenAI 后用 Desklib .95 兜底 |
| --- | ---: | --- | --- | --- |
| AI 回译 | 48 | 31/11/6 | 7/35/6 | 6/36/6 |
| AI DIPPER | 20 | 4/8/8 | 2/10/8 | 1/11/8 |
| AI polish | 20 | 1/1/18 | 1/1/18 | 1/1/18 |
| 其他 AI | 20 | 2/0/18 | 1/1/18 | 1/1/18 |
| ELLIPSE 人写 | 80 | 71/8/1 | 68/11/1 | 68/11/1 |
| PERSUADE 人写 | 80 | 61/18/1 | 60/19/1 | 60/19/1 |
| Ghostbuster 人写 | 40 | 39/1/0 | 33/7/0 | 33/7/0 |
| DetectRL 人写 | 50 | 47/3/0 | 47/3/0 | 47/3/0 |

### 独立留出结果（558 份）：不接入

| 留出组别 | n | Vanguard | + OpenAI | + OpenAI 后用 Desklib .95 兜底 |
| --- | ---: | --- | --- | --- |
| AI 回译 | 94 | 64/22/8 | 10/76/8 | 9/77/8 |
| AI DIPPER | 32 | 5/5/22 | 3/7/22 | 2/8/22 |
| AI polish | 32 | 0/1/31 | 0/1/31 | 0/1/31 |
| 其他 AI | 40 | 1/4/35 | 1/4/35 | 0/5/35 |
| ELLIPSE 人写 | 120 | 106/12/2 | 103/15/2 | 103/15/2 |
| PERSUADE 人写 | 80 | 66/13/1 | 65/14/1 | 65/14/1 |
| Ghostbuster 人写 | 80 | 78/2/0 | 66/14/0 | 65/15/0 |
| DetectRL 人写 | 80 | 76/4/0 | 75/5/0 | 75/5/0 |

现有 OpenAI 可选复核已使回译的非 low 检出从 **30/94（31.9%）提升到 84/94（89.4%）**，但也新增 17 份人写不确定（ELLIPSE/PERSUADE/Ghostbuster/DetectRL 为 3/1/12/1）。再加 Desklib .95，回译非 low 仅增至 **85/94（90.4%）**：找回 1 份回译、1 份 DIPPER 和 1 份其他 AI，但也让 1 份 Ghostbuster 人写稿新增复核；ELLIPSE、PERSUADE、DetectRL 不新增人写不确定。逐文核对 360 份人写稿，四个来源均新增 **0** 份 high（原有 high 为 2/1/0/0），所有 AI high 也不变；这种只升 uncertain 的规则本就不会产生 high。未通过预先设定的人写复核条件，增益也不足以引入第三个模型，**不接入 Desklib**。

仅作诊断的模型卡门槛：Desklib .5 找回 6 份回译，但新增人写复核 10 份（1/1/7/1）；tropa-mini .976 找回 0 份回译，新增人写复核 6 份（0/2/4/0）。**不接入 tropa-mini**，不重新调参，不改变默认 detector、既有复核开关或准确率基线。

两部分全部样本的评分正文均不少于 400 字符。Vanguard 英文逐句保护分别下调 1/6 份开发/留出回译（开发和留出 DIPPER 各 5/1 份，polish 各 1 份，其他 AI 各 0/3 份），与低分复核无关。留出集实际运行候选的 323 份稿中，27 份在 768 token 截断（ELLIPSE 9、PERSUADE 4、Ghostbuster 14；无 DetectRL 被截断）。双模型在 4 vCPU 主机上同时运行、各两线程、batch=1 时，留出推理中位数/P95 为 Desklib **2.03/5.83 秒**、tropa-mini **2.02/5.84 秒**，包括分词、不含加载，不是独占 CPU 或 HTTP 请求耗时。

### 复现

本地脚本只把文本、逐文分数及汇总写到 git 忽略目录。先用 `experiments/download_model.py`（分别不带参数和带 `--en-review`）安装生产模型；将上表固定修订的模型文件下载到 `experiments/models/desklib`、`experiments/models/tropa-mini`。可用 `hf download <repo> --revision <revision> --local-dir <path> --include '*.json' 'model.safetensors' 'spm.model'`。将以下固定来源保存到 `experiments/benchmark-private/paraphrase-v3/raw/`：

- [ELLIPSE 固定修订](https://github.com/scrosseye/ELLIPSE-Corpus/tree/710963bbf1acf23a28e40643d9f937d06f047dd4)：训练 CSV 存为 `ellipse_train.csv`；上游 test zip 用仓库 README 的密码解压，保留 `ELLIPSE_Final_github_test.csv`。
- [DetectRL 固定修订](https://github.com/NLP2CT/DetectRL/tree/3472f0ae3cc81133c821e901f6d5c8f79c60dd23/Benchmark/Benchmark_Data/Multi_Domain)：`multi_domains_arxiv_{train,test}.json` 存为 `detectrl_arxiv_{train,test}.json`。
- [PERSUADE 官方 CSV](https://drive.usercontent.google.com/download?id=13phHyDzIsb0MHyJr6q-B-qIa9P2tM135&export=download&confirm=t)：保留 `persuade_2.0_human_scores_demo_id_github_train.csv`。
- [Ghostbuster 固定版本 tar.gz](https://codeload.github.com/vivek3141/ghostbuster-data/tar.gz/86ebd72590556a81622986fab736ab9227a948af)：存到 `raw/` 上一级的 `ghostbuster.tar.gz`。

所有来源及候选权重的校验和均在脚本中固定。用后端 Python 环境在仓库根目录按以下顺序执行：

```sh
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
python scripts/evaluate_paraphrase.py prepare
for split in dev test; do
  for model in baseline desklib tropa-mini; do
    python scripts/evaluate_paraphrase.py score "$split" "$model" || exit 1
  done
  if [ "$split" = dev ]; then python scripts/evaluate_paraphrase.py freeze || exit 1; fi
done
python scripts/evaluate_paraphrase.py report > experiments/benchmark-private/paraphrase-v3/report.json
```
