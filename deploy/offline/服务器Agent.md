# 公司服务器部署 · 2.9.6 · UI 118 · 数据库 0027

**试验分支 · v2.9.6 · UI 124**　此分支仅用于单独试验空运审核限制、同期物料提示和 ERP 查重。按原版本的启动方式从当前源码构建，仅在测试计划中验证。已发布安装包不包含本分支的改动。

适用 Linux x86-64 和 Bash。构建机需能获取锁定的基础镜像与依赖。服务器需已有 Docker Engine、支持 `up --wait` 的 Docker Compose v2 和 flock。已拿到本版离线包的同事可直接从第二步开始。

通过原有 HTTPS 入口登录，在「导入计划」中下载完整计划模板。浏览器会显示下载进度。首次加速下载后，同页可复用相同的价格和体积数据。

**导入计划 · UI 118**　选好文件后点「检查文件」，可查看上传进度、排队和检查状态。支持加速的浏览器会压缩大表再上传。服务端校验还原后的价格和体积表，保留单独修改的值。

请沿用现有 HTTPS 入口。压缩上传时服务端校验还原后的工作表，归档 Excel 的 ZIP 压缩方式和整体哈希可能改变。服务端用实际归档文件的 SHA-256 校验来源，并额外保留浏览器报告的原始文件哈希。文件大小和解压限制保持不变。

## 1. 选择安装包

**公司现有服务器**　已导入过 1217 价格和体积的服务器，请使用内部提供的 `EASPhub-Plan-Review-v2.9.6-company-linux-amd64.tar.gz`。此包只在公司内部交付。直接进入第 2 步，使用原 STATE_DIR。安装会先检查原库和补充资料，然后冷备、升级、补齐八表模板和现行分类清单。无需准备 1130 或 1217 原文件，无需另外执行导入命令。

**公开包**　适用于原库中已经装有 1217 八表模板的实例。已配置完整八表模板的服务器沿用原 STATE_DIR 正常升级即可，无需再导入模板。全新安装或数据库缺少价格和体积时，可在安装前把未经修改的《计划审核逻辑V4-1217.xlsx》放在解压后的 server.sh 旁或原 STATE_DIR 中。程序只接受已核验的原文件。公开包不含公司清单，缺少资料时不会生成残缺的 V4-1217 模板。


下载 [Linux x86-64 离线包](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.9.6/EASPhub-Plan-Review-v2.9.6-linux-amd64.tar.gz) 和 [SHA256SUMS.txt](https://github.com/BilibiliSZdaomei/easphub-plan-review/releases/download/v2.9.6/SHA256SUMS.txt)。将两个文件放在同一目录，直接进入第二步。

### 可选 · 从正式版源码构建

在计划审核仓库根目录执行。已有改动时先保留工作内容，使用干净的检出目录。使用对应提交的源码压缩包时，解压后从 `out=` 这行开始。

```bash
set -euo pipefail
git fetch origin tag v2.9.6
git switch --detach v2.9.6
git rev-parse HEAD
out=$(mktemp -d "$HOME/plan-review-build.XXXXXXXX")
sh deploy/offline/build-server-release.sh "$out"
cd "$out"
sha256sum -c SHA256SUMS.txt
```

将生成的 Linux 压缩包和同目录的 `SHA256SUMS.txt` 一起交付到目标服务器，保持应用包、启动脚本和校验清单版本一致。

### 升级前的业务检查

- 通知所有用户保存改动并等待回执，记录复审中计划的编号、版次和已审行数后暂停操作。保持原 STATE_DIR，确认有足够空间冷备。旧版历史记录不会自动重算。
- 已配置邮件服务时，核对收件人与邮件配置。升级后后台会检查仍在办理的旧计划，提交 24 小时未领取或领取后连续 48 小时无复审操作的计划可能发送提醒。
- DMS 导入文件上限为 64 MiB。若原代理请求上限为 33m，按实际需求把该应用路径的 client_max_body_size 调到 65m，检查配置后再重载。原有计划文件上传限制不变。

## 2. 在目标服务器核验并解压

进入上述两个文件所在目录执行。每次解压都使用新目录，保留旧程序和原有数据目录。

```bash
set -euo pipefail
umask 077
sha256sum --check --ignore-missing SHA256SUMS.txt
archive=EASPhub-Plan-Review-v2.9.6-linux-amd64.tar.gz
if [ -f EASPhub-Plan-Review-v2.9.6-company-linux-amd64.tar.gz ]; then
    archive=EASPhub-Plan-Review-v2.9.6-company-linux-amd64.tar.gz
fi
grep -F "  $archive" SHA256SUMS.txt | sha256sum --check
release=$(mktemp -d "$HOME/plan-review-test.XXXXXXXX")
tar -xzf "$archive" -C "$release"
cd "$release/EASPhub-Plan-Review-Server"
```

## 3. 选择安装方式

**独立试装。** 在没有计划审核实例的测试机执行 `sudo sh server.sh install`，再执行 `sudo sh server.sh status`。初始密码由本机生成，位置见《部署说明.md》。安装脚本固定使用同一个 Compose 项目名。同一 Docker 主机已有实例时，另换数据目录或端口仍会影响现有容器，请使用单独测试机或按升级流程操作。

**已有正式实例。** 先核对本机实际使用的 `STATE_DIR`、备份空间及维护时间。以下命令示例使用默认路径，自定义过目录时必须换成原路径。请勿在复审员操作期间执行安装。

1. 升级前请复审员保存决定，等待成功回执。记下计划编号、版本、经办人、已审和待审行数，确认团队已暂停上传、提交和复审。无需提前整单通过。
2. 切换应用版本时，脚本会停止 Web、Worker 和 MySQL，冷备原数据，再迁移并启动。从 v2.7.x 升级时先从 0024 迁移到 0025，增加 DMS 物料库。原 v2.8.0 使用 0025。再迁移到 0026，新增 order_rounds 和 order_entries。0027 为已启用的 V4-1212 标准发布 V4-1217，原计划保持绑定。升级前的放行默认待核对，禁止用过去的导出次数推算已下单量。升级后核对数据库版本、工作台「待下单」入口和原计划的行数，检查历史放行未直接进入待下单清单。回滚时须同时恢复升级前的数据库冷备和匹配的旧程序。
3. 服务恢复后，刷新原页面，必要时重新登录。核对上述信息与最后一次操作记录，再继续复审。若停服时有提交未收到回执，先查该行和操作记录，确认未保存后再提交。

```bash
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh install
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh status
```

**新实例沿用已有登录。** 通过已授权的 GitHub CLI 和 OpenSSL，在本机产生一次性收件密钥。GitHub 身份需要本仓库的 Actions 读写权限；GitHub 细粒度令牌请仅授予此仓库，下载发行包另需 Contents 读权限。领取目录须尚不存在。离线服务器可由有权限的运维在联网电脑领取，再通过公司批准的渠道交付这两个文件。

```bash
config_dir="$HOME/plan-review-accounts-$(date +%s)"
bash fetch-accounts.sh "$config_dir"
sudo sh server.sh install "$config_dir/accounts.easphub" "$config_dir/accounts.key"
sudo sh server.sh status
```

账号配置包含导出时的登录校验值、角色、授权仓库、启停状态、通知邮箱和头像设置。服务器上直接使用原密码登录。账号配置单独导入，业务计划、库存快照、复审记录和会话由原有业务数据目录或备份恢复。

已安装实例如确需补入账号，先备份，再执行 `sudo sh server.sh restore-accounts "$config_dir/accounts.easphub" "$config_dir/accounts.key"`。完全一致的账号会跳过。同名不同账号、设置冲突会整批停止，现有库不会被覆盖。请将配置包和解密文件按公司凭据管理制度保管。

## 4. 本次升级后的业务配置

- **分类清单**　在「管理 → 分类清单」选择当前使用的欧洲通用 V4-1217 标准。原始清单为保养件 20 行、油液 17 行、用品精品 1,098 行。升级只补缺失的表，优先保留原标准传下来的人工修订。刻意清空的已发布表、维护草稿和旧标准保持原样。清单恢复不触发重新计算。
- **邮件收件人**　在原状态目录的 `app.env` 中设置 `PLAN_REVIEW_SUPERVISOR_ACCOUNT` 和 `PLAN_REVIEW_SECOND_REVIEWER_ACCOUNT`，值分别填写本系统主管和第二复审员的登录账号。也可沿用数据目录中已有的 `workflow-recipients.json`。沿用公司的 SMTP 设置。修改环境配置后运行 `server.sh start`，让 Web 服务读入新值。

在「数据中心」下载 100 行的 V4-1217 完整模板，核对工作表顺序为审核表、说明、Review Logic、保养件清单、油液清单、用品精品清单、价格、体积。仅审核表按选定行数生成。若提示模板资料不完整，请核对原文件及当前实例的 STATE_DIR。

再按一个物料导出筛选。完整模板和筛选导出都应保留「价格」表的 A 至 N 列和 57,892 条数据，以及「体积」表的 A 至 BI 列和 59,148 条数据，包括未参与计划的物料。

系统默认按计划工作簿 M、N 列分别计算美元与欧元货值，按 AM 列计算方量。原包装台账仍保留，只有显式设置 Web 与 Worker 环境变量 `PLAN_REVIEW_VOLUME_SOURCE=legacy` 才会切回旧方量口径。

## 5. 验收

1. `server.sh status` 中数据库、Web 和 Worker 均应正常。在服务器上打开 `http://127.0.0.1:3350/apps/plan-review/`。通过既有 HTTPS 反向代理向员工提供服务。 打开 `/apps/plan-review/api/v1/health`，确认 `status` 为 `ok`、`version` 为 `2.9.6`。确认健康接口的 ui_revision 和「个人账户 → 系统版本」都显示 118。如调整过端口，请使用原实例的端口。
2. 用已有账号和原密码登录，核对角色和授权仓库。管理员可在「团队工作记录」切换全部、市场和人员。计划员和复审员在「我的工作记录」查看自己的记录。打开一份旧计划核对原标准，再新建草稿核对 2026-12-17 修订的 V4。
3. 需要节点邮件时填写公司 SMTP 主机、发件地址和认证设置，再提交一份测试计划核对实际收件。见[离线部署说明](部署说明.md)。

GitHub 只向手动触发的授权工作流提供账号 Secret。返回给服务器的解密文件按当次公钥包装，加密下载件一天后过期；后续部署可重新领取。公开下载程序即可离线运行，领取组织账号需单独授权。

### 本次更新的核验项

- 核对数据库迁移版本为 0027。计划员打开工作台应看到「待下单」。升级前放行的版本先在「待核对」查看，按 ERP 实际结果补登记再确认，不能直接把旧放行当成新订单。
- 在隔离的测试计划上分两次放行。先登记首轮实际下单量，再核对第二轮待下单清单中只出现未下单余量。海运、空运分开检查。平台不向 ERP 发单，不会因导出而标记已下单。

- 升级后先让已打开网页的用户刷新一次，载入新版页面。用两个不同角色的测试账号，在独立浏览器中打开同一份模拟计划。复审员退回后留在原页，计划员将一行海运从 8 改为 36、空运从 0 改为 4，保存并重提给该复审员。
- 保持页面可见，关闭弹窗。复审页每 15 秒检查更新，工作台和计划列表每 30 秒检查。复审页应进入「待领取」，明细应显示 36 和 4。展开「上版意见与本轮修改」核对改量。只用模拟单测试，切勿用在审业务单试退回。
- 进入「通知中心」核对新旧版本，旧版应显示「历史版本」。再次退回并重提，在历史页面点「返回最新版」应直接打开当前轮次。

- 打开「物料名称」表头筛选，确认有「特殊物料」。导出后核对末列「特殊物料标签」。检查「管理 → 物料主数据」的 DMS 物料库，无需发布任何数据。
- 打开复审中的测试计划，分别在普通和专注模式查看分类下的已审、待审数量。筛选并勾选几行后确认「批量复审」仍在，两个入口「批量复审」和「复审所选」都应打开相同范围的确认框。核对行数后关闭即可。

- 在 `sudo sh server.sh status` 的输出里找到服务 web 对应的容器名，替换下方命令中的 WEB_NAME。检查运行容器里的 `base_path` 是否为 `/apps/plan-review`。

  ```bash
  sudo docker exec WEB_NAME cat /app/frontend/dist/app-build.json
  ```

- 基础版本为 2.9.6，界面编号为 118。用源码构建时，以对应提交的 `frontend/package.json` 中的 `planReview.ui_revision` 为准，核对它与运行容器、健康接口和页面的编号是否一致。页面单独落后时，保存编辑后刷新该标签页。
- 工作台只显示原版，首份计划默认展开。铃铛可再次点击收起，刷新完成保留箭头。用计划员的测试草稿检查常驻筛选的收起和恢复。
- 在测试草稿中修改海运或空运数量，保存前刷新，检查恢复提示、恢复后的数值及保存结果。复审页刷新后仍应停在原计划。
- 选配满足率联查时，按同目录《PLAN_FULFILLMENT.md》核对两个服务、网络和只读密钥。请计划员和复审员分别在物料号、名称上悬停，将近 30 天和 90 天数据与物料详情逐项比对。未启用联查也能独立审核。


## 内部打包人员

已拿到公司升级包的同事不需要执行本节。只在有权限的构建机使用原始工作簿和已校验的正式 Linux 包。将产物放在代码库及同步目录以外的独立受限目录中。

```bash
python release/company_upgrade.py --linux "$linux_archive" --workbook "$internal_workbook" --out "$empty_private_directory"
```

公司包只增加说明、Review Logic、三张物料清单和相关样式。价格和体积取自原库。不得将公司包、补充资料或原始工作簿上传到公开仓库或公开发行页。
