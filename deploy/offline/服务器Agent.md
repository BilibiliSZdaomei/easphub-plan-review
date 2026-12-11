# 服务器 Agent 部署 v2.6.0

适用 Linux x86-64。服务器需已有 Docker Engine、Docker Compose v2 和 flock。以下命令在 Bash 中运行。

## 获取已含依赖的程序

选择一个新的私有工作目录，下载同一发行版的 Linux 包及校验清单。若服务器离线，可在联网电脑下载这两个文件后传入。

```bash
set -euo pipefail
umask 077
mkdir -p "$HOME/plan-review-releases"
cd "$(mktemp -d "$HOME/plan-review-releases/v2.6.0.XXXXXXXX")"
gh release download v2.6.0 --repo BilibiliSZdaomei/easphub-plan-review \
  --pattern 'EASPhub-Plan-Review-v2.6.0-linux-amd64.tar.gz' --pattern SHA256SUMS.txt
sha256sum --check --ignore-missing SHA256SUMS.txt
tar -xzf EASPhub-Plan-Review-v2.6.0-linux-amd64.tar.gz
cd EASPhub-Plan-Review-Server
```

## 选择安装方式

**已有正式实例。** 使用先前的状态目录，在维护窗口执行升级。状态目录示例为默认值。先核对路径与可用备份空间。

```bash
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh install
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh status
```

**新实例沿用已有登录。** 通过已授权的 GitHub CLI 和 OpenSSL，在本机产生一次性收件密钥。GitHub 身份需要本仓库的 Actions 读写权限；GitHub 细粒度令牌请仅授予此仓库，下载发行包另需 Contents 读权限。领取目录须尚不存在。离线服务器可由有权限的运维在联网电脑领取，再通过公司批准的渠道交付这两个文件。

```bash
config_dir="$HOME/plan-review-accounts-v2.6.0"
bash fetch-accounts.sh "$config_dir"
sudo sh server.sh install "$config_dir/accounts.easphub" "$config_dir/accounts.key"
sudo sh server.sh status
```

账号配置包含导出时的登录校验值、角色、授权仓库、启停状态、通知邮箱和头像设置。服务器上直接使用原密码登录。账号配置单独导入，业务计划、库存快照、复审记录和会话由原有业务数据目录或备份恢复。

已安装实例如确需补入账号，先备份，再执行 `sudo sh server.sh restore-accounts "$config_dir/accounts.easphub" "$config_dir/accounts.key"`。完全一致的账号会跳过。同名不同账号、设置冲突会整批停止，现有库不会被覆盖。请将配置包和解密文件按公司凭据管理制度保管。

## 本次升级后的业务配置

- **分类清单**　在“管理 → 分类清单”选择现行欧洲标准。若三张清单待初始化，向业务侧取得原始 1130 工作簿，在服务器内部执行下面的命令。命令一次导入保养件、油液和用品精品清单。已有清单会跳过。今后的修订由复审员在页面维护、预览并发布。
- **邮件收件人**　在原状态目录的 `app.env` 中设置 `PLAN_REVIEW_SUPERVISOR_ACCOUNT` 和 `PLAN_REVIEW_SECOND_REVIEWER_ACCOUNT`，值分别填写本系统主管和第二复审员的登录账号。也可沿用数据目录中已有的 `workflow-recipients.json`。沿用公司的 SMTP 设置。修改环境配置后运行 `server.sh start`，让 Web 服务读入新值。

```bash
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh init-catalogs /实际内部路径/计划审核逻辑V3-1130.xlsx
```

V4 审核使用 1211 原表中的价格、体积表。计划和工作记录里的方量使用按生效日期保存的单件包装体积。两类数据分别导入，已有相同数据可跳过。用公司内部文件的实际路径替换示例，日期改为包装数据的生效日。包装 CSV 支持欧洲 DMS 导出，或仅有「物料编码」「单件体积(cm³)」的两列表。公开包中的工作簿为空模板。

```bash
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh init-v4 /内部路径/计划审核逻辑V4-1211.xlsx
sudo env STATE_DIR=/var/lib/easphub-plan-review sh server.sh import-volumes /内部路径/包装体积.csv 2026-12-01
```

## 验收

1. `server.sh status` 中数据库、Web 和 Worker 均应正常。在服务器上打开 `http://127.0.0.1:3350/apps/plan-review/`。通过既有 HTTPS 反向代理向员工提供服务。 打开 `/apps/plan-review/api/v1/health`，确认 `status` 为 `ok`、`version` 为 `2.6.0`。如调整过端口，请使用原实例的端口。
2. 用已有账号和原密码登录，核对角色和授权仓库。管理员可在「团队工作记录」切换全部、市场和人员。计划员和复审员在「我的工作记录」查看自己的记录。打开一份旧计划核对原标准，再新建草稿核对 V4-1211。
3. 需要节点邮件时填写公司 SMTP 主机、发件地址和认证设置，再提交一份测试计划核对实际收件。见[离线部署说明](部署说明.md)。

GitHub 只向手动触发的授权工作流提供账号 Secret。返回给服务器的解密文件按当次公钥包装，加密下载件一天后过期；后续部署可重新领取。公开下载程序即可离线运行，领取组织账号需单独授权。
