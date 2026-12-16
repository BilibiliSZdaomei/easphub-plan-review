# EASPhub 计划审核

[下载正式版 v2.8.0](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/tag/v2.8.0) · [操作手册](操作手册.md) · [Linux 部署与账号恢复](deploy/offline/服务器Agent.md) · [离线运维说明](deploy/offline/部署说明.md)

欧洲备件仓库的补货计划审核平台。计划员按月提交海运、空运数量，复审员可逐行或批量审核、转交、放行和退回。平台支持中英文和公司 SMTP 节点邮件。

## 视频与图文手册

[下载 64 秒演示视频](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.7.0/EASPhub-Plan-Review.mp4) · [在线阅读图文手册](docs/guide/v2.7.0/README.md) · [下载手册合集](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.7.0/EASPhub-Guide-v2.7.0-kit.zip)

跟着英国中心仓的 50 行模拟计划，查看[为什么要改量](docs/guide/v2.7.0/README.md#p11)、[如何复审](docs/guide/v2.7.0/README.md#p17)和[放行后按哪一版备料](docs/guide/v2.7.0/README.md#p24)。手册含 29 张界面截图和 6 道练习。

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

从 v2.7.x 升级时，数据库由 0024 迁到 0025，新增 DMS 版本和物料表，保留已有计划。启用邮件时请提前核对收件人，已超时的在审计划也可能触发提醒。Linux 离线安装会停服冷备。请先让复审员保存决定、核对已审行数并暂停操作，升级后刷新页面，再核对计划版本和已审行数。

### v2.7 系列功能

工作台沿用原版布局，首份计划默认展开。通知预览收进右上角铃铛，刷新按钮保留旋转箭头。草稿页支持自定义常驻筛选。复审页直接展示各分类及已审、待审数量。

已合并[刷新找回未保存数量](docs/experiments/07-draft-recovery.md)和[物料满足率联查](docs/experiments/08-fulfillment-evidence.md)。计划服务可独立运行。联查使用满足率服务的只读 v1 接口，部署说明见[联查配置与验收](docs/PLAN_FULFILLMENT.md)。

本版包含计划工作台、复审进度与专注模式、物料主数据、工作记录分析、日期和分页控件的更新。V4 沿用 2026 年 12 月 12 日修订版，库存下限为 0 时保留 0，历史计划沿用绑定版本。公开仓库使用合成测试数据，真实账号、业务工作簿和基础数据留在各自的运行环境中。

已有环境升级前请备份数据库、上传文件及配置。独立试装请使用单独的测试机和数据目录。

## 公司服务器升级

新服务器需要沿用团队原账号和密码时，请按[服务器 Agent 部署与账号恢复](deploy/offline/服务器Agent.md)领取账号配置，在首次启动时导入。已有服务器使用原状态目录升级。

服务器需要 **Linux x86-64、Docker Engine、Docker Compose v2 和 flock**。离线包随附应用与 MySQL 8.4.8 镜像、Python 运行依赖、已编译的前端和五份空白 Excel 模板。公司同事用浏览器访问服务器的 `/apps/plan-review/`。

下载[服务器离线包](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.8.0/EASPhub-Plan-Review-v2.8.0-linux-amd64.tar.gz)和[校验清单](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.8.0/SHA256SUMS.txt)，放在同一个**新的程序目录**。从此目录执行以下命令。已有安装继续使用原业务数据目录；下例使用发行包的默认目录。

```sh
sha256sum --check --ignore-missing SHA256SUMS.txt
tar -xzf EASPhub-Plan-Review-v2.8.0-linux-amd64.tar.gz
cd EASPhub-Plan-Review-Server
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh install
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh status
```

原安装如自定义了 `STATE_DIR`，请将两条命令中的路径换成原值。首次安装会在指定目录创建数据库。显式提供账号配置时恢复原登录，普通空白安装生成初始管理员。跨版本升级会暂停服务，先冷备原数据、附件、配置和密钥，再执行迁移。请预留备份空间，保留旧版程序目录用于恢复。默认冷备位置为 `/var/lib/easphub-plan-review.backups/`。HTTPS、域名和反向代理由服务器维护人员配置。

**升级后请核对两个业务设置。**

- 每人一个角色，可授权多个仓库。计划员负责提报，复审员另有规则、主数据、快照与复审权限，管理员再负责账号。旧多角色账号保留最高业务角色；只有旧技术或只读角色的账号停用、标为待分配。管理员可在「人员与权限」重新指定后启用。
- 欧洲十仓新计划使用 2026 年 12 月 12 日修订的 V4，历史计划继续使用原标准。审核用的价格、体积来源表以及计算计划方量用的包装体积主数据，可按[服务器部署指引](deploy/offline/服务器Agent.md)在公司内部导入。

## Windows 工作电脑

下载 [Windows x64 离线包](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.8.0/PlanReview-v2.8.0-Windows-x64.zip)，完整解压到本机短路径，例如 `C:\Apps\PlanReview-2.8.0`。运行 `PlanReview-Windows-x64\Verify.cmd` 校验文件，再运行 `Start.cmd`。入口为 `http://127.0.0.1:3350/plan-review/`。首次初始化后运行 `Admin.cmd` 查看这台电脑生成的管理员凭据。

Windows 便携版同一 Windows 用户的数据目录为 `%LOCALAPPDATA%\EASPhubPlanReview\workspace`。更新时先关闭旧版，再启动新版；建议先备份该工作区。要处理公司服务器上的同一份计划，请使用公司的 HTTPS 入口。

## 模板与日常流程

- **完整计划模板（V4-1211 或历史 V3）**从所选计划下载，销量列跟随计划月份；海运和空运至少填一项。确认完整导入会替换草稿明细。系统按计划绑定的标准重算。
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
