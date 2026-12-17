# 计划审核与满足率联查 v1

计划员和复审员都可以在计划表的物料号、物料名称上悬停查看近期满足率，或在物料详情中展开「满足率与缺件订单」核对订单。计划审核负责计划访问权限、仓库市场和原始物料号。满足率服务负责有效订单、截止日、快照、主判定和两段统计。联查只读，不写入计划，不进入数量、预警、审核或放行规则。两个系统各自维护数据库、登录和发布周期。

## 接口与口径

- 浏览器使用现有会话读取 `GET {plan}/api/v1/versions/{version_id}/items/{row_id}/fulfillment`。后端核对可见范围和行归属，从计划取仓库和料号。请求中不接受用户指定的市场或料号。
- 悬停 280 毫秒后，浏览器在上述计划接口加上 `?summary=1`，只接收供货市场、统计口径、截止日、预览标记和两个区间的计数，不带订单号或导出链接。当前用户的当前计划表最多在内存保留 48 条成功摘要，每条 30 秒。切换物料或收起浮层会取消尚未完成的请求。展开详情时独立请求最新数据。
- 后端调用 `GET {fulfillment}/api/v1/plan-evidence?country=英国&sku=000123`，按需附带 `snapshot` 和 `offset`。服务间使用单独的只读凭据 `X-Plan-Evidence-Token`，只对这一条 GET 有效。桌面版可通过本机网关读取。浏览器不接触服务凭据。两端不共享数据库、会话、同步令牌或挂载业务卷。
- 版本号为 1。一次返回两个区间及最近 50 条未满足订单行。后续按 `offset` 取下一页，固定同一快照。区间共享结束日，30 天是 90 天的子集。最近的订单在前。同一订单的不同记录分别计数。导出走满足率系统自己的浏览器网关、身份和原始 CSV 接口，固定相同快照并覆盖该料号所有有效日期。

| 字段 | 来源与规则 |
| --- | --- |
| country / sku | 仓库市场映射到供货台账，完整物料号保留前导零。GB 与 UK 均对应英国。按供货台账查询，不按目的国。 |
| scope | 英国、荷兰、乌兹用本仓 stock，德、法、意、西、波、瑞士、瑞典用合仓 combined。 |
| snapshot / cutoff | 满足率已发布的同一个快照与共同截止日，按源系统业务日期计算，含首尾日，不按浏览器时区换算。 |
| periods.30 / periods.90 | 仅净备件、共同截止内的有效订单行。分别返回 start、met、missed、unknown。比例为满足行数除以总行数，遇到无样本或缺判定时不显示。 |
| misses | 仅含订单记录 id、审核日 day、订单号 order。无客户、备注、数量和原文件。 |
| preview | 源系统标记预览、正式口径未齐或历史未确认时为 true。 |

接口按需读取，无定时同步、游标补写或后台重试。收起、切换物料会取消前端请求。连接中断、权限异常、未配置、快照失效均不显示假比例。用户可显式重试。

## Linux 公司部署

两个项目分别构建镜像。先更新满足率的 `app/plan_evidence.py` 与 `app/service.py`，再启用计划审核。原有镜像若缺少 v1 接口，工作台会提示接口不匹配。两种服务可独立升级。联查本身无需额外建表，计划主程序升级仍要按版本执行数据库迁移。以下示例假定共用已存在的 `proxy-net` 和 EASPhub 网关。

1. 在公司密钥管理目录准备一个新文件，写入至少 32 字节随机值的十六进制文本。仅允许这两个 Web 容器的运行用户读取。请勿复用同步密钥、登录凭据或数据库密码。在两个项目各自的外部环境文件中设置 `PLAN_EVIDENCE_HOST_FILE` 为文件在对应主机上的绝对路径。跨主机时分发同一份只读密钥，使用内网 HTTPS 地址及受信的证书。
2. 满足率项目用 `deploy/compose.company.yml` 叠加 `deploy/compose.plan-review.yml`。计划项目用 `deploy/compose.company.yml` 叠加 `deploy/compose.fulfillment.yml`。两个 overlay 都只将独立密钥挂到 web 的 `/run/secrets/plan_evidence`，用 `PLAN_EVIDENCE_TOKEN_FILE` 指定容器内路径。保持网关原有登录、访问范围和服务前缀。不要向公网开放容器端口。
3. 计划审核的 `PLAN_REVIEW_FULFILLMENT_URL` 为后端访问地址，默认 `http://fulfillment-company-web:8080/apps/fulfillment`。如反向代理改变对外路径，另设 `PLAN_REVIEW_FULFILLMENT_PUBLIC_PATH`，默认 `/apps/fulfillment`，它是浏览器同源路径，仅用于用户主动导出。服务端主机名和凭据均不下发给浏览器。
4. 在各项目根目录分别执行以下命令检查配置。两个 env 文件保留各自现有环境变量，`APP_IMAGE` 分别指向新构建的对应镜像。按原有发布流程依次更新两个项目的 web。保持原有卷、数据库和工作进程不变。

```sh
# 满足率目录
docker compose --env-file "$FFR_ENV" -f deploy/compose.company.yml -f deploy/compose.plan-review.yml config --quiet
# 计划审核目录
docker compose --env-file "$PLAN_ENV" -f deploy/compose.company.yml -f deploy/compose.fulfillment.yml config --quiet
```

## 验收与排查

新容器就绪后，可在计划项目根目录用下列只读探针检查 DNS、凭据、接口版本和快照。示例料号可以没有订单。探针只打印口径和快照信息，不打印密钥、客户、订单或料号。

```sh
docker compose --env-file "$PLAN_ENV" -f deploy/compose.company.yml -f deploy/compose.fulfillment.yml exec -T web \
  python -c 'from backend.fulfillment import lookup; d=lookup("UK","CHECK-NO-ORDERS"); print({k:d[k] for k in ("version","scope","cutoff","snapshot","preview")})'
```

再以有权限的计划员或复审员登录，打开英国和德国各一条有样本的物料。在详情里展开「满足率与缺件订单」，切换 30 天和 90 天。按相同截止日和审核日期筛选导出的有效行，比对满足、未满足和缺少判定数量。若订单超过 50 行，加载下一页时快照号应保持不变。关闭再展开可读取最新快照。计划员对草稿的改动不参与查询。

| 结果 | 处理 |
| --- | --- |
| disabled / configuration | 检查 overlay、服务地址和只读密钥路径、权限。 |
| access | 核对密钥是否一致，不能使用同步密钥代替。 |
| incompatible | 检查接口版本、前缀、返回范围和截止日。 |
| offline | 检查 DNS、端口、证书以及满足率服务的就绪状态，连接和读取超时均为 4 秒。 |
| expired | 源快照已不可用，重新查询最新快照。 |
| unmapped / invalid_part | 核对仓库的市场代码以及物料号。 |

恢复单独运行时先撤掉计划端的联查 overlay 并更新 web，再撤掉满足率端的 overlay。不可用时，用户仍可编制、保存和复审。轮换密钥后验证两端均能读取新文件。常规健康检查保持独立。

桌面模式下，计划审核默认走同机的 `http://127.0.0.1:18086/apps/fulfillment`，由本机满足率服务提供网关身份。若该服务未运行，浮层和详情会提示暂时无法连接。启动本机满足率服务后，移开鼠标再悬停，或在详情点「重试」。此回环地址仅用于桌面模式。

## 计划审核离线包

离线包已包含 `deploy/compose.fulfillment.yml`。默认关闭联查。启用前先确认满足率服务已支持上述 v1 接口。

1. 在计划服务的 `STATE_DIR/app.env` 中设置 `PLAN_EVIDENCE_HOST_FILE`，旧版配置缺少该行时可以追加。只填写宿主机上只读密钥文件的绝对路径。两个 Web 服务必须互相可达。默认离线网络与 `proxy-net` 分离，只有在两个 Web 容器共享网络时才使用默认别名。否则填写计划容器可访问的内网 HTTPS 地址 `PLAN_REVIEW_FULFILLMENT_URL`，带上服务前缀。
2. 从新版解压目录使用原来的 `STATE_DIR` 执行 `sudo sh server.sh start`。脚本有密钥路径时自动加载联查配置。使用非默认状态目录时请执行 `sudo env STATE_DIR=/实际状态目录 sh server.sh start`。
3. 若要关闭，清空 `PLAN_EVIDENCE_HOST_FILE` 并再次执行上述启动命令。已有数据库、计划和审核规则保持不变。
