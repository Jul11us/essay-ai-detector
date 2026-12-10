# 更新记录 / Changelog

## 2026-12-10

- **全站统一叫法**：档位一律叫“全文判定”，数字一律叫“模型原始分”。此前结果卡片和 HTML 报告已经这样写，但批量表、班级汇总表、Word 报告还写“AI 倾向分数”，复核侧栏、写作时间线、版本对比写“模型估计”或“AI 写作倾向（模型估计）”。现在都收进 `copy.ts` 的同一组常量；数值、档位和阈值都没有变。班级汇总表的列名相应改为“模型原始分（%）”“全文判定”，仍是纯数字，Excel 照样可排序。
- **本机接口只接受本机页面**：浏览器里打开的其他网站可以向 `127.0.0.1:8000` 提交表单（这类请求浏览器不做预检），让这台电脑白跑模型推理；DNS 重绑定还能读到结果。现在带 `Origin` 的写请求只有来自 `127.0.0.1`、`localhost`、`::1` 时才放行，其余直接回 403（`forbidden_origin`），不读请求体。命令行工具不带 `Origin`，不受影响；`DETECTOR_ALLOWED_ORIGINS` 可显式加白名单。

## 2026-11-04

- **评测流程**：`benchmark.py` 每评完一份就写入预测文件，中途出错或按 Ctrl-C 都保留进度，`--resume` 续跑且不重算；`--wait-for-models` 等模型加载完再开始；`--summary-out` 生成可读的 `summary.md`（不含作文正文和样本 ID）。出错时只显示样本 ID、HTTP 状态和本站的固定错误代码。
- **修复**：接口识别不出权重版本时，整批推理跑完后生成报告会失败，而且预测此前要等报告生成后才写入，会全部丢失；现在记为 `unknown`，报告照常生成，校准会把它列为不能启用的原因。
- **自己的作文**：新增 `scripts/build_manifest.py`，从一个文件夹加 `metadata.csv` 生成评测清单（SHA-256、按组确定性划分校准/测试集、逐行报错）；只接受 `experiments/benchmark-private/` 下的文件夹。
- **校准绑定推理库版本**：模型修订指纹此前只包含权重、分词器和运行方式，不包含 transformers / tokenizers / torch（或 onnxruntime）的版本；依赖虽已固定版本，本机环境仍可能装成别的版本，那时原来的校准会被悄悄沿用。现在指纹包含它们的主版本.次版本，`/api/status` 显示 `inference_stack`，评测报告和 `summary.md` 记下评测时的版本。分片保存的权重（带 `*.index.json`）现在也能算出指纹，不再记为未知。CI 准确率门禁的基线会随之更新；门禁遇到指纹不一致时，现在会打印新旧指纹和计数表，方便评审后重新录制。
- **文档**：`docs/benchmark.md` 补上完整操作步骤，以及私人作文在现行策略下最多只能是 `candidate` 的说明。

## 2026-10-08

- **本机任务**：任务中心新增「清空全部本机任务」（需确认，不能撤销，有任务运行时不可用），一次清掉保存在浏览器里的全部原文、原文件、结果与批注。
- **措辞**：结果页、批量表、复制文字、HTML 和 Word 报告里的“AI 率（模型估计）”改为“AI 倾向分数（模型原始分数）”。“率”容易被读成 AI 所写文字的占比或作者为 AI 的概率，而这个数字是各段模型打分按字数加权的平均值，尚未校准；标签自己写明来源，截图或导出时脚注丢了也不会误导。数值和档位没有变化。
- **文档**：README 拆成简短总览，完整功能说明移到 `docs/features.md` / `docs/features.en.md`。
- **内部整理**：校准拟合和评测统计移入 `app` 包，后端不再依赖运行时的工作目录；没有功能变化。

## 2026-10-03

- **批量检测**：自动识别中英文及混合文档，失败重试、取消后继续、筛选和排序；局部重测结果随对应文件保留。
- **评测与校准**：带标签样本清单、公开 HC3 语料准备工具、来源与组别统计、置信区间、校准／测试分组隔离，以及独立验证后的全文阈值配置。
- **可视化与报告**：样本评测面板、可编辑 Word 标注报告，支持中英合并、原生评论和人工复核记录。
- **Writing Lens 体验**：重新设计输入区与结果层级、紧凑语言切换、原文上下文侧栏、手机复核抽屉、批注自动保存和撤销。
- **本机任务与范围**：上传后选择评分段落，核对文件指纹；任务搜索、筛选、排序、重命名和刷新后手动恢复。
- **版本与过程**：命名保存、文字增删与分数对比、旧稿恢复；实际操作时间线可查看历史批注与稿件。各结果保留 20 份快照和最多 200 个时间线节点。

检测仍在本机运行，分数是模型估计。时间线记录本站操作，不追踪外部写作；本次更新不代表学生作文准确率已获独立验证。

This update adds batch recovery, labelled evaluation and calibration tools, an evaluation dashboard, Word annotation reports, the Writing Lens interface, scoped detection, local task persistence, version comparison and a writing-operation timeline. Inference remains local. Model scores are estimates; the timeline records in-app actions rather than external writing or authorship proof.
