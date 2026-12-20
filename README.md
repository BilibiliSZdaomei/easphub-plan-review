# EASPhub 计划审核

**试验分支 · v2.9.6 · UI 124**　此分支仅用于单独试验空运审核限制、同期物料提示和 ERP 查重。按原版本的启动方式从当前源码构建，仅在测试计划中验证。已发布安装包不包含本分支的改动。

[查看试验范围与操作方法](操作手册.md#本分支的操作变化)

## 原版本信息

[下载正式版 v2.9.6](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/tag/v2.9.6) · [操作手册](操作手册.md) · [Linux 部署与账号恢复](deploy/offline/服务器Agent.md) · [离线运维说明](deploy/offline/部署说明.md)

欧洲备件仓库的补货计划审核平台。计划员按月提交海运、空运数量，复审员可逐行或批量审核、转交、放行和退回。平台支持中英文和公司 SMTP 节点邮件。

## 视频与图文手册

[下载 64 秒演示视频](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.7.0/EASPhub-Plan-Review.mp4) · [在线阅读图文手册](docs/guide/v2.7.0/README.md) · [下载手册合集](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.7.0/EASPhub-Guide-v2.7.0-kit.zip)

跟着英国中心仓的 50 行模拟计划，查看[为什么要改量](docs/guide/v2.7.0/README.md#p11)、[如何复审](docs/guide/v2.7.0/README.md#p17)和[放行后按哪一版备料](docs/guide/v2.7.0/README.md#p24)。手册含 29 张界面截图和 6 道练习。

## 核对运行版本

基础版本使用 **UI 118、数据库 0027**。当前源码构建的界面编号见 [frontend/package.json](frontend/package.json) 中的 `planReview.ui_revision`。启动后，打开「个人账户 → 系统版本」，与健康检查返回的 `version` 和 `ui_revision` 核对。旧版没有显示界面编号时，以镜像内的 `frontend/dist/app-build.json` 为准。

## v2.9.6 · UI 118

**导入计划 · UI 118**　选好文件后点「检查文件」，可查看上传进度、排队和检查状态。支持加速的浏览器会压缩大表再上传。服务端校验还原后的价格和体积表，保留单独修改的值。 小文件和不兼容的浏览器沿用普通上传。

**完整计划模板**　「导入计划」和「数据中心」的下载按钮会显示进度。标准 V4-1217 模板首次下载时压缩传输，后续下载在当前页面复用相同的价格和体积数据。浏览器不兼容、计划使用自带工作簿或价格和体积另有修改时，自动使用普通下载。重新加载页面或退出账号后会清除缓存。保存的 Excel 仍含全部八张工作表。

**分类清单**　升级已有 1217 价格、体积的实例时，使用公司内部升级包，按原流程执行一次 `server.sh install`。安装程序会在停服前核验旧库，随升级补齐八表模板和「管理 → 分类清单」。已安装完整模板的站点也会在启动时检查缺少的分类清单。不覆盖已发布的修改或草稿。公开包不含公司物料资料。

**物料满足率 · UI 116**　计划员和复审员把鼠标停在物料号或物料名称上，就能对比近 30 天和 90 天的满足率、满足行数和未满足行数。点击物料名称，在详情里展开「满足率与缺件订单」可核对具体订单。

**首轮放行率 · UI 115**　首轮逐行审核完成后，工作台先显示「首轮通过率（待终审）」。首轮终审后就能看到实际放行率，退回重提时也能同时查看本轮复审进度。

**V4-1217 完整模板**　「数据中心」和「导入本次计划」下载的完整模板按原版顺序保留审核表、说明、Review Logic、保养件清单、油液清单、用品精品清单、价格、体积。只有审核表按所选行数生成。完整工作表取自本实例或内部升级包。详见[服务器初始化说明](deploy/offline/服务器Agent.md)和 [Windows 说明](release/windows/README.windows.txt)。

**自定义补货类型 · UI 114**　新建或复制计划时，选择「自定义」后只需填写补货类型。输入框下方会持续提示，系统会自动将日期、市场和姓名补充到计划名称中。

## v2.9.2 · UI 113

**下载模板 · UI 113**　在「数据中心」或「导入本次计划」选择 100、500、1,000、2,000 行，默认 100 行。仅更新数量模板沿用所选行数。已有计划按实际明细导出，V4-1217 的价格、体积表保持完整。

**工作台 · UI 112**　计划列表和概览不再显示待核对数量。历史放行仍可在「待下单 → 待核对」查看。

**计划价格与方量 · UI 111**　概览和明细显示 USD 与 EUR。美元单价取「价格」M 列，欧元单价取 N 列，单件体积取「体积」AM 列。V4 下载模板、导出全部、导出筛选都保留「价格」「体积」两张完整工作表。原有完整价格和体积表继续沿用。

- 计划明细、复审界面和 Excel 模板仅保留分运输方式的调整量。旧文件回传时忽略合计列。
- 「列设置」可单独或批量显示、隐藏全部列，包括物料名称和物料号。点「已隐藏」可找回列。
- V4-1217 新增可筛选的「销量趋势」与「是否可以空运」。保留海运调整后数量和空运调整后数量。升级至 0027 后，旧计划按原标准回看。公司环境使用内部升级包自动补齐清单，详见[服务器部署指引](deploy/offline/服务器Agent.md)。
- 退回稿保留首次申报量和历次提交记录。复审建议由计划员确认，Excel 回传、审核、放行和下单统一使用本版生效数量。
**下单管理**　工作台可按放行版本导出未下单余量、批量登记实际海空运数量和撤销误登记。历史放行默认待核对。平台不向 ERP 发单。详见[放行后先下单，再修改退回行](操作手册.md#放行后先下单再修改退回行)。此版本使用数据库 0027，需同步更新应用和数据库。

- 放行并退回后，计划员能同时查看累计放行、待修改和待下单行数。导出待下单清单只列剩余量，下载不登记下单。历史放行先按 ERP 核对。
- V4 明细分列显示海运调整后数量和空运调整后数量。邮件提醒、重复通知处理和投递状态已更新。
- 工作台、计划列表和历史记录已移除「需关注」列，物料明细仍可按「需关注」筛选。仓库选择器显示国旗。可在「个人账户 → 系统版本」核对实际加载的 UI 编号。
- 从 v2.8.0 升级时，保留原业务数据目录，使用相同版本的应用和迁移脚本。升级前请让用户保存改动并暂停操作，升级后核对在审行数和待下单状态。

## v2.8.0 · UI 98

- 工作台支持按办理状态定位计划。新计划按补货类型、日期、市场和计划员命名，提交后可查看复审进度、催单和首轮放行率。
- 复审分类横向展示，保留已审和待审入口。可取消选中行的复审，自定义冻结和整列高亮，在物料名称表头按特殊标签筛选。完整与筛选导出均附标签。
- 支持管理员共享回收站和计划员个人回收站。管理员可管理所有计划，计划员只能删除自己从未提交的草稿。清空会永久删除回收站内的计划。
- 「物料主数据」支持导入 DMS 汇总表与历史查询。实际数据留在各自的部署环境。

### 退回重提

修复退回重提后复审员仍看到旧数量、待办列表滞后和多轮退回后「返回最新版」停在中间版本的问题。通知中心区分首次提交、重提和历史版本。正在办理的页面跟随最新轮次，主动打开的历史版本保持原样。

[查看复现步骤、影响和处理方法](操作手册.md#退回后重新提交)

### 复审操作

普通模式和专注模式都恢复了展开的复审工具栏。勾选物料后，「批量复审」、分类卡片和搜索框仍可用。也可从蓝色选择栏点「复审所选」。[查看操作示例](操作手册.md#复审)

从 v2.7.x 升级时，数据库由 0024 经 0025、0026 迁到 0027，保留已有计划。启用邮件时请提前核对收件人，已超时的在审计划也可能触发提醒。Linux 离线安装会停服冷备。请先让复审员保存决定、核对已审行数并暂停操作，升级后刷新页面，再核对计划版本和已审行数。

### v2.7 系列功能

工作台沿用原版布局，首份计划默认展开。通知预览收进右上角铃铛，刷新按钮保留旋转箭头。草稿页支持自定义常驻筛选。复审页直接展示各分类及已审、待审数量。

已合并[刷新找回未保存数量](docs/experiments/07-draft-recovery.md)和[物料满足率联查](docs/experiments/08-fulfillment-evidence.md)。计划服务可独立运行。联查使用满足率服务的只读 v1 接口，部署说明见[联查配置与验收](docs/PLAN_FULFILLMENT.md)。

本版包含计划工作台、复审进度与专注模式、物料主数据、工作记录分析、日期和分页控件的更新。V4 沿用 2026 年 12 月 12 日修订版，库存下限为 0 时保留 0，历史计划沿用绑定版本。公开仓库使用合成测试数据，真实账号、业务工作簿和基础数据留在各自的运行环境中。

已有环境升级前请备份数据库、上传文件及配置。独立试装请使用单独的测试机和数据目录。

## 公司服务器升级

新服务器需要沿用团队原账号和密码时，请按[服务器 Agent 部署与账号恢复](deploy/offline/服务器Agent.md)领取账号配置，在首次启动时导入。已有服务器使用原状态目录升级。

服务器需要 **Linux x86-64、Docker Engine、Docker Compose v2 和 flock**。离线包随附应用与 MySQL 8.4.8 镜像、Python 运行依赖、已编译的前端和五份空白 Excel 模板。公司同事用浏览器访问服务器的 `/apps/plan-review/`。

下载[服务器离线包](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.9.6/EASPhub-Plan-Review-v2.9.6-linux-amd64.tar.gz)和[校验清单](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.9.6/SHA256SUMS.txt)，放在同一个**新的程序目录**。从此目录执行以下命令。已有安装继续使用原业务数据目录；下例使用发行包的默认目录。

```sh
sha256sum --check --ignore-missing SHA256SUMS.txt
tar -xzf EASPhub-Plan-Review-v2.9.6-linux-amd64.tar.gz
cd EASPhub-Plan-Review-Server
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh install
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh status
```

原安装如自定义了 `STATE_DIR`，请将两条命令中的路径换成原值。首次安装会在指定目录创建数据库。显式提供账号配置时恢复原登录，普通空白安装生成初始管理员。跨版本升级会暂停服务，先冷备原数据、附件、配置和密钥，再执行迁移。请预留备份空间，保留旧版程序目录用于恢复。默认冷备位置为 `/var/lib/easphub-plan-review.backups/`。HTTPS、域名和反向代理由服务器维护人员配置。

**升级后请核对两个业务设置。**

- 每人一个角色，可授权多个仓库。计划员负责提报，复审员另有规则、主数据、快照与复审权限，管理员再负责账号。旧多角色账号保留最高业务角色；只有旧技术或只读角色的账号停用、标为待分配。管理员可在「人员与权限」重新指定后启用。
- 欧洲十仓新计划使用 2026 年 12 月 17 日修订的 V4，历史计划继续使用原标准。审核和计划概览使用的价格、体积工作表，可按[服务器部署指引](deploy/offline/服务器Agent.md)在公司内部导入。

## Windows 工作电脑

下载 [Windows x64 离线包](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.9.6/PlanReview-v2.9.6-Windows-x64.zip)，完整解压到本机短路径，例如 `C:\Apps\PlanReview-2.9.6`。运行 `PlanReview-Windows-x64\Verify.cmd` 校验文件，再运行 `Start.cmd`。入口为 `http://127.0.0.1:3350/plan-review/`。首次初始化后运行 `Admin.cmd` 查看这台电脑生成的管理员凭据。

Windows 便携版同一 Windows 用户的数据目录为 `%LOCALAPPDATA%\EASPhubPlanReview\workspace`。更新时先关闭旧版，再启动新版；建议先备份该工作区。要处理公司服务器上的同一份计划，请使用公司的 HTTPS 入口。

## 模板与日常流程

- **完整计划模板（V4-1217 或计划绑定的历史版本）**从所选计划下载，销量列跟随计划月份；海运和空运至少填一项。确认完整导入会替换草稿明细。系统按计划绑定的标准重算。
- **仅更新数量模板**按物料号合并。已有行只更新明确填写的一侧，填 0 才清零。模板七个表头都有批注。
- **V2 原表模板**用于兼容旧来源。五份模板都随程序提供。仓库公共快照可选，由复审员或管理员在「数据中心」维护。

## 从源码运行与测试

Windows 便携版与 Linux 公司服务器包包含运行环境。GitHub 的 Source code 压缩包用于开发。

后端依赖分别由 `requirements-lock.txt`、`requirements-linux.lock` 固定，前端使用 Node.js 24 和 `frontend/package-lock.json`。开发者可在仓库外创建 Python 3.12 虚拟环境，激活后从仓库根目录运行以下命令。

```sh
python -m pip install --require-hashes --only-binary=:all: -r requirements-test.lock
python -m pytest -p no:cacheprovider -q tests
python scripts/verify_operations.py
```

从位于普通开发目录的源码副本验证服务器前缀，可使用以下命令。测试使用独立的合成数据库。

```sh
(cd frontend && npm ci && APP_BASE_PATH=/apps/plan-review npm run build)
ADAPTATION_UI_DIR="$PWD/frontend/dist" python -m pytest -p no:cacheprovider -q tests_deployment
```

[Windows 构建说明](release/windows/BUILD.md) · [Linux 构建脚本](deploy/offline/build-server-release.sh)

## 发布核验

在干净的公开源码检出中，使用 Python 3.12 运行 `python release/verify_sync.py <发布文件目录> --local`，目录中放入 Linux 离线包、Windows 安装包和 SHA256SUMS.txt。发布后去掉 `--local` 再运行一次。脚本调用已登录的 GitHub CLI，核对远端 main、标签、最新正式版及三个附件的大小和 SHA-256。公司服务器的实际运行版本需另外核对。
