# 计划审核 · 15 项工作流试验

基线为 [UI 80 · 8bb6215](https://github.com/BilibiliSZdaomei/easphub-plan-review/commit/8bb6215e3096d12c77ad1bdf650142d59609fdab)，完整试验在 [lab/workflow-preview](https://github.com/BilibiliSZdaomei/easphub-plan-review/tree/lab/workflow-preview)。15 个分支分别从基线开始。你可以独立试用、保留、调整或放弃任意一项。

文中的料号、角色和数量均为合成验收样例。使用自己的测试环境时，请换成同类测试记录。验收台及样例登录工具仅用于本机验证，未包含在公开代码中。

## 最值得改的五个断点

我会用三件事判断一项交互值不值得长期留下。使用者能不能迅速确认自己在处理哪一版，能不能接着上次的进度做下去，能不能在真正提交前发现误操作。

| 工作节点 | 原来使用者要自己记住什么 | 可能付出的代价 | 本轮试验 |
| --- | --- | --- | --- |
| 开始工作 | 旧单编号、上次的仓库筛选、哪一份等得最久 | 重建草稿、漏看久等的计划、反复翻页 | 01 续办、02 办理顺序、03 常用筛选 |
| 查找与编制 | Excel 里的一串料号、刚才改过的格子、页面中断前的数值 | 逐个搜索、改错一格却撤掉一批、刷新后重录 | 04 反查、05 整列核对、06 逐格还原、07 找回数量 |
| 判断与取证 | 客户缺过什么、依据来自哪个市场、哪个时间段 | 在报表之间反复切换，容易把缺失数据当成 0% | 08 按物料看订单、15 由未满足订单反查计划 |
| 暂停与交接 | 哪几行要回来再看、上个班次做到了哪里、哪些通知属于同一份计划 | 把临时标记和批量勾选混用，重复问进度或导出整表 | 09 私人标记、10 交接摘要、11 跨页复制、13 同单通知 |
| 提交和完成 | 哪些行有同类提醒、整单完成后还有什么可做 | 逐条退出重进，或重新回队列找下一份 | 12 提醒分组、14 接续下一份 |

这些是从操作路径推断的成本。下文把已验证的行为和需要靠实际试用确认的收益分开记录。

### 我会怎样取舍

1. **先看 06、07、12。** 计划员改过 20 个数量后发现第 3 个填错，能否只还原这一格，再找出同类提醒？这三项最直接地减少重做。07 的前提是用户理解副本还没保存，版本变化时能看懂为什么停止恢复。
2. **业务拓展优先看 15 和 08。** 一个用未满足订单找本次计划中没出现的料号，一个让复审员从已列入的料号回看订单依据。用 05 可以连起来。两类查询都要能说清供货市场、时间范围和计数单位。历史未满足也可能源于已过期需求、替代关系或在途补货，需要人继续核实。
3. **按工作节奏选 02 和 14。** 02 适合进来先排整批工作，14 适合连续终审。若两者只能留一项，记录一次连续处理五份计划的实际用时。留意按剩余行数排序是否让大单一直排在最后。
4. **按合作方式选 09、10、11、13。** 私人标记只解决本人中断。转交摘要解决主动说明，通知解决接手人回看。单人团队可优先试 09，跨班次团队可重点试 10 和 13。有外部协作表格再评估 11。
5. **控制入口数量。** 01 只在有同仓同期计划时出现，06 只在有待保存修改时出现，14 只在本人本次完成终审后出现。试用时也要观察没用到功能的人，若常用操作被挤走或找不到，应先调整入口。

## 四条连续验收路径

### 从缺件订单回到计划 · 15 → 05 → 08

用英国仓合成草稿打开「更多 → 缺件覆盖核对」，选取满足率订单明细 CSV。先看「计划中未找到」，记录一个需要进一步确认的料号。切到「已在计划」，点「提取料号」，全选复制，关掉窗口。点物料搜索框旁的剪贴板，粘贴清单并筛选，打开 LAB-001，展开「满足率与缺件订单」。切换到 90 天，核对截止日、分母和具体未满足订单。

样例中 1,458 行有效订单有 365 行未满足，去重后有 79 种未满足料号，其中 32 种已列入、47 种未找到。英国仓 LAB-001 在 30 天窗口为 77.1%，德国仓同料号为 88.6%。前两组计数针对文件里的全部有效日期，百分比针对单一料号的时间窗口，不能拿两者直接相除。上述数字只描述合成样例。

- **08 在线查询**在用户展开时读取同源满足率服务，默认路径为 `/apps/fulfillment`，构建时可通过 `VITE_FULFILLMENT_BASE_PATH` 配置。按供货市场和完整料号读取净备件订单行，固定快照，按源系统共同截止日计算。英国、荷兰、乌兹看本仓，其他七个市场看合仓。完整接入仍需目标环境的同源路由与访问权限。
- **15 文件核对**使用满足率系统导出的中英文订单明细 CSV。解析在浏览器后台线程完成，按记录 ID 去重，分开列出其他市场、范围外和缺少判定的行。核对只覆盖文件内容，文件过期时要先重新导出。
- **人工判断**保留在原来的工作节点。查缺只比较料号是否出现，未出现不能直接推定要补货，已出现也不能说明数量足够。两项都不会写数量、加行、调整建议或提交审批。

### 从找旧单到改完再核对 · 01 → 06 → 07 → 12

先填一个新标题，选择与已有草稿相同的仓库和月份，另开原草稿。检查创建表单还在。改两格数量，只还原第一格，刷新后确认恢复另一格。此时应当仍待保存。按原流程保存后打开提交窗口，选择一种提醒，检查上下条都属于该组。关掉弹窗，确认没有误提交。

### 从中途暂停到同事接手 · 09 → 11 → 10 → 13

在两页里分别标记物料，核对批量勾选数没变。再手工勾选两行复制到表格。打开转交弹窗并复制摘要，先取消一次，确认原复审员仍可继续。第二次确认转交后，让接手人打开计划查看进度。分别检查个人标记和同一计划的通知，私人标记不随计划转交，通知只显示本人收到的记录。

### 从待办到接续下一份 · 03 → 02 → 04 → 14

保存一个仓库视图，清空后恢复。用办理顺序比较等待时间和剩余行数。用 LAB-005 反查可见计划，检查范围和版次。最后在一份等待终审的练习单上确认整单通过，停留观察，再手动进入下一份。确认跳转前没有自动领取或审批下一单。

## 分支索引

| 编号 | 功能与设计说明 | 主要角色 | 独立变更 |
| --- | --- | --- | --- |
| 01 | [同仓同期直接续办](experiments/01-period-resume.md) | 计划员 | [experiment/01-period-resume](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/01-period-resume) |
| 02 | [按等待时间排办理顺序](experiments/02-action-desk.md) | 复审员 | [experiment/02-action-desk](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/02-action-desk) |
| 03 | [保存常用筛选组合](experiments/03-queue-views.md) | 计划员 | [experiment/03-queue-views](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/03-queue-views) |
| 04 | [从料号反查计划](experiments/04-material-lookup.md) | 复审员 | [experiment/04-material-lookup](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/04-material-lookup) |
| 05 | [粘贴一列料号核对缺项](experiments/05-paste-parts.md) | 复审员 | [experiment/05-paste-parts](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/05-paste-parts) |
| 06 | [逐格核对未保存修改](experiments/06-change-receipt.md) | 计划员 | [experiment/06-change-receipt](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/06-change-receipt) |
| 07 | [意外刷新后找回数量](experiments/07-draft-recovery.md) | 计划员 | [experiment/07-draft-recovery](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/07-draft-recovery) |
| 08 | [物料旁联查满足率](experiments/08-fulfillment-evidence.md) | 复审员 | [experiment/08-fulfillment-evidence](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/08-fulfillment-evidence) |
| 09 | [需要再看的物料单独标记](experiments/09-revisit-list.md) | 复审员 | [experiment/09-revisit-list](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/09-revisit-list) |
| 10 | [转交时生成可复制的交接摘要](experiments/10-handoff-brief.md) | 复审员 | [experiment/10-handoff-brief](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/10-handoff-brief) |
| 11 | [跨页选中明细复制到 Excel](experiments/11-selection-export.md) | 复审员 | [experiment/11-selection-export](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/11-selection-export) |
| 12 | [按原因集中处理审核提醒](experiments/12-alert-batches.md) | 计划员 | [experiment/12-alert-batches](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/12-alert-batches) |
| 13 | [按计划串起收件箱通知](experiments/13-notification-thread.md) | 复审员 | [experiment/13-notification-thread](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/13-notification-thread) |
| 14 | [终审完成后接续下一份](experiments/14-next-review.md) | 复审员 | [experiment/14-next-review](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/14-next-review) |
| 15 | [用满足率明细核对计划漏项](experiments/15-shortage-coverage.md) | 计划员 | [experiment/15-shortage-coverage](https://github.com/BilibiliSZdaomei/easphub-plan-review/compare/8bb6215e3096d12c77ad1bdf650142d59609fdab...experiment/15-shortage-coverage) |

## 验收记录与合并建议

| 已验证的范围 | 结果 |
| --- | --- |
| 基线 | 应用 354 项、前端 18 项通过。部署检查 7 项通过，独立 MySQL 空库测试跳过。SQLite 迁移、备份和恢复跑通。 |
| 单项 | 15 个分支都从同一基线独立提交，逐项运行前端测试、类型检查和构建，逐项在浏览器中执行主场景。 |
| 组合 | 15 项试合并无代码冲突。应用 356 项、前端 20 项通过，15 条主场景在组合界面再次通过。 |
| 交叉操作 | 实际转交并切换接手人、双标签修订冲突、跨页复制 80 行、未知判定和无样本、满足率不可用。验证了 15 → 05 → 08 的复制、筛选和查证全过程。 |
| 业务边界 | 相对基线，后端只增加按料号读取可见版本和按计划过滤本人通知的支持。没有修改审核计算、状态迁移、审批权限、数据库结构或原有写入规则。 |

浏览器验证使用本机 Chrome 和合成数据。满足率样例复用了源项目的明细查询和 CSV 导出代码，未接入业务服务器。独立源码分支可以逐项合并。试用台的单项前端共用组合版样例后端，原版对照也使用这套样例数据。04、13 合并时需要各自分支中的后端读取接口。08 的线上对接需另验网关、认证和快照。没有完成 Linux 目标机部署验收或真实团队的效益测量。

### 怎样判断值得保留

- 选用同一组任务和相近行数的两份样例。先用原版完成一遍，再换单项，下一位试用者反过来操作。记录首个正确结果出现前的时间、页面往返次数和是否误动其他数据。
- 先看能否做对。出现误提交、误覆盖、越权可见或分母错误，应暂停该项合并。再看是否减少重复动作，尤其关注大单、无结果和第二次进入时的体验。
- 记录能独立复现的一件事，例如“筛出 32 个料号以后，我还要把原来的筛选重新设置一遍”。反馈比单纯说“挺好”更容易转成下一次修改。
- 按编号逐项评审。每个 `experiment/*` 分支只有本项相对基线的改动。只选通过验收的分支合并，再对选中组合复测。组合预览分支用于观察叠加效果，不建议整体并入主分支。
