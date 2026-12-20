#!/bin/sh
# Offline Linux/amd64 launcher for EASPhub Plan Review.
set -eu
umask 077
release_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
state_dir=${STATE_DIR:-/var/lib/easphub-plan-review}
action=${1:-install}
backup=''
die() { printf '%s\n' "$*" >&2; exit 1; }
if [ "$(id -u)" != 0 ]; then die '请使用 sudo sh server.sh 运行。'; fi
case "$state_dir" in /|*/../*|*/..|*/./*|*//*|*[!A-Za-z0-9_./-]*|'') die 'STATE_DIR 须为专用绝对路径。';; /*) ;; *) die 'STATE_DIR 需要绝对路径。';; esac
case "$action" in install|start|stop|status|check-fulfillment|logs|restore-accounts|init-catalogs|init-v4|import-volumes) ;; *) die '支持 install、start、stop、status、check-fulfillment、logs、restore-accounts、init-catalogs、init-v4、import-volumes。';; esac
account_bundle=''
account_key=''
case "$action" in
    init-catalogs)
        [ "$#" -eq 2 ] || die '用法：sudo sh server.sh init-catalogs /path/to/1130.xlsx'
        [ -f "$2" ] && [ -r "$2" ] || die '无法读取原始 1130 工作簿。' ;;
    init-v4)
        [ "$#" -eq 2 ] && [ -f "$2" ] && [ -r "$2" ] || die '用法：sudo sh server.sh init-v4 /path/to/1217.xlsx' ;;
    import-volumes)
        [ "$#" -eq 3 ] && [ -f "$2" ] && [ -r "$2" ] || die '用法：sudo sh server.sh import-volumes /path/to/volumes.csv YYYY-MM-DD' ;;
    install|restore-accounts)
        if [ "$#" -eq 3 ]; then
            account_bundle=$2
            account_key=$3
            [ -f "$2" ] && [ -s "$2" ] && [ -f "$3" ] && [ -s "$3" ] && [ "$2" != "$3" ] || die '请分别提供已有的加密账号包和独立密钥文件。'
        elif [ "$#" -gt 1 ] || [ "$action" = restore-accounts ]; then
            die '用法：sudo sh server.sh install [账号包 密钥文件]；或者 sudo sh server.sh restore-accounts 账号包 密钥文件'
        fi ;;
esac
command -v docker >/dev/null && docker compose version >/dev/null || die '请先安装 Docker Engine 和 Compose v2。'
case "$(docker info --format '{{.OSType}}/{{.Architecture}}')" in linux/x86_64|linux/amd64) ;; *) die '需要 Linux x86_64 Docker Engine。';; esac
marker="$state_dir/.plan-review-offline"
config="$state_dir/app.env"
supplement="$release_dir/v4-1217-sheets.zip"
original=''
if [ "$action" = install ]; then
    for candidate in "$state_dir/计划审核逻辑V4-1217.xlsx" "$release_dir/计划审核逻辑V4-1217.xlsx"; do
        if [ -f "$candidate" ] && [ ! -L "$candidate" ]; then
            actual=$(sha256sum "$candidate" | cut -d' ' -f1)
            [ "$actual" = 49a4c29b5eec172370860641e0011ed485090619f47798aa5dbcf3ff329d7c38 ] || die '原表校验失败，未更改运行中的版本。'
            original=$candidate
            break
        fi
    done
    if [ -e "$supplement" ]; then
        [ -f "$supplement" ] && [ ! -L "$supplement" ] && [ -s "$supplement" ] || die '补充资料异常。'
        [ -s "$config" ] || [ -n "$original" ] || die '此包用于升级。找不到旧配置，请核对原 STATE_DIR。'
    fi
    mkdir -p -- "$state_dir"
    [ "$(realpath "$state_dir")" = "$state_dir" ] || die 'STATE_DIR 请使用实际路径。'
    if [ ! -f "$marker" ]; then
        [ -z "$(ls -A "$state_dir")" ] || die '这个目录已有其他文件，请指定空的专用 STATE_DIR。'
        chmod 700 "$state_dir"
        printf 'plan-review offline\n' >"$marker"
    fi
fi
[ -f "$marker" ] || die '此目录尚未安装。请先运行 install。'
exec 9>"$state_dir/.operation.lock"
flock 9
compose() {
    if grep -Eq '^PLAN_EVIDENCE_HOST_FILE=.+' "$config"; then
        set -- -f "$release_dir/deploy/compose.fulfillment.yml" "$@"
    fi
    if grep -Eq '^PLAN_REVIEW_SMTP_HOST=.+' "$config"; then
        if grep -Eq '^PLAN_REVIEW_SMTP_USER=.+' "$config"; then
            set -- -f "$release_dir/deploy/compose.smtp-auth.yml" "$@"
        fi
        set -- -f "$release_dir/deploy/compose.smtp.yml" "$@"
    fi
    docker compose --project-name easphub-plan-review-company --env-file "$config" \
        -f "$release_dir/deploy/compose.company.yml" -f "$release_dir/deploy/offline.yml" "$@"
}
import_images() {
    [ -s "$release_dir/images.tar" ] || die '缺少 images.tar，请完整解压服务器包。'
    (cd "$release_dir" && sha256sum -c SHA256SUMS)
    docker load -i "$release_dir/images.tar"
    while read -r img expected; do
        layers=$(docker image inspect --format '{{range .RootFS.Layers}}{{println .}}{{end}}' "$img")
        actual=$(printf '%s\n' "$layers" | sha256sum | cut -d' ' -f1)
        [ "$actual" = "$expected" ] || die "镜像校验失败 $img"
    done < "$release_dir/IMAGE-IDS"
    app_image=$(awk '$1 ~ /^easphub-plan-review-app:[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z][0-9A-Za-z.-]*)?$/ {print $1}' "$release_dir/IMAGE-IDS")
    [ -n "$app_image" ] && [ "$(printf '%s\n' "$app_image" | wc -l)" -eq 1 ] || die '包内缺少唯一的应用镜像版本。'
}
check_backup_space() {
    # Use apparent bytes. Tar may expand sparse files. Check while services still run.
    sizes=$(cd / && du -sk --apparent-size -- "$@") || die '不能估算冷备大小，未停止服务。'
    need=$(printf '%s\n' "$sizes" | awk '{n+=$1} END{printf "%.0f", n}')
    avail=$(df -Pk -- "$backup_dir" | awk 'END{print $4}')
    case "$avail" in ''|*[!0-9]*) die '不能确认备份盘剩余空间，未停止服务。';; esac
    required=$((need + need / 10 + 1048576))
    [ "$need" -gt 0 ] && [ "$avail" -ge "$required" ] ||
        die "升级冷备空间不足，需要约 $required KiB，剩余 $avail KiB。未停止服务或清理旧备份。"
}
verified_set() (
    base=${1##*/}
    printf '%s\n' "$base" | LC_ALL=C grep -Eq '^pre-upgrade-[0-9]{8}T[0-9]{6}Z-[a-zA-Z0-9]{8}\.tar\.gz$' || exit 1
    [ "${#base}" -eq 44 ] || exit 1
    for part in "$1" "$1.sha256" "$1.managed"; do
        [ -f "$part" ] && [ ! -L "$part" ] && [ "$(stat -c %h -- "$part")" -eq 1 ] || exit 1
    done
    [ "$(stat -c %s -- "$1.managed")" -le 128 ] && [ "$(stat -c %s -- "$1.sha256")" -le 160 ] || exit 1
    [ "$(cat "$1.managed")" = "plan-review-v1 $base" ] || exit 1
    cd -- "$(dirname -- "$1")" || exit 1
    sum=$(sha256sum -- "$base") || exit 1
    [ "$sum" = "$(cat "$base.sha256")" ]
)
archive_set() (
    # No copy leaves the backup directory unless a separate private mount is configured.
    remote=$1
    original=$2
    base=${original##*/}
    [ -d "$remote" ] && [ ! -L "$remote" ] && [ "$(realpath "$remote")" = "$remote" ] || exit 1
    [ "$(stat -c %a -- "$remote")" = 700 ] && [ "$(stat -c %u -- "$remote")" = 0 ] || exit 1
    [ "$(stat -c %d -- "$remote")" != "$(stat -c %d -- "$backup_dir")" ] || exit 1
    if ! verified_set "$remote/$base"; then
        for suffix in '' .sha256 .managed; do
            dst="$remote/$base$suffix"
            [ ! -e "$dst" ] && [ ! -L "$dst" ] || exit 1
            (set -C; cat -- "$original$suffix" > "$dst") || exit 1
        done
        verified_set "$remote/$base" || exit 1
    fi
    cmp -s -- "$original.sha256" "$remote/$base.sha256"
)
finish_backups() (
    # Only called after migration and the new web/worker health checks succeeded.
    set -eu
    export LC_ALL=C
    keep=3
    copied=0
    archive_dir=${PLAN_REVIEW_BACKUP_ARCHIVE_DIR:-}
    base=${backup##*/}
    (set -C; printf 'plan-review-v1 %s\n' "$base" > "$backup.managed")
    verified_set "$backup" || exit 1
    if [ -n "$archive_dir" ]; then
        archive_set "$archive_dir" "$backup" || exit 1
        copied=1
    fi
    # Visit known-good older archives newest first. Protect this run even if a clock changed.
    set --
    for old in "$backup_dir"/pre-upgrade-*.tar.gz; do
        [ "$old" != "$backup" ] && [ -f "$old.managed" ] || continue
        set -- "$old" "$@"
    done
    kept=1
    for old do
        if ! verified_set "$old"; then
            printf '%s\n' '旧冷备未通过校验，已保留。' >&2
            continue
        fi
        if [ "$kept" -lt "$keep" ]; then
            kept=$((kept+1))
        else
            if [ -n "$archive_dir" ]; then archive_set "$archive_dir" "$old" || exit 1; fi
            rm -- "$old" "$old.sha256" "$old.managed"
        fi
    done
    count=0
    bytes=0
    for old in "$backup_dir"/pre-upgrade-*.tar.gz; do
        [ -f "$old" ] && [ ! -L "$old" ] || continue
        n=$(stat -c %s -- "$old")
        bytes=$((bytes+n))
        count=$((count+1))
    done
    app_data=$(sed -n 's/^APP_DATA_HOST_PATH=//p' "$config")
    [ -d "$app_data" ] && [ "$(realpath "$app_data")" = "$app_data" ] || exit 1
    report=$(mktemp "$app_data/.upgrade-storage.XXXXXXXX")
    printf '{"count":%s,"bytes":%s,"verified_at":%s,"keep":%s,"copied":%s}\n' "$count" "$bytes" "$(date -u +%s)" "$keep" "$copied" > "$report"
    chmod 644 "$report"
    mv -T -- "$report" "$app_data/upgrade-storage.json"
    printf '冷备盘点共 %s 份，合计 %s 字节。仅轮换本功能校验并管理的备份。\n' "$count" "$bytes"
)
backup_before_upgrade() {
    backup_dir="${state_dir}.backups"
    [ ! -L "$backup_dir" ] || die '冷备目录须为实际路径。'
    mkdir -p "$backup_dir"
    [ "$(realpath "$backup_dir")" = "$backup_dir" ] || die '冷备目录须为实际路径。'
    chmod 700 "$backup_dir"
    # Archive the state directory and any externally configured bind mounts.
    set -- "${state_dir#/}"
    for field in APP_DATA_HOST_PATH MYSQL_DATA_HOST_PATH DATABASE_PASSWORD_FILE DATABASE_ROOT_PASSWORD_FILE MYSQL_CLIENT_FILE; do
        input=$(sed -n "s/^$field=//p" "$config")
        case "$input" in /|*/../*|*/..|''|*[!A-Za-z0-9_./-]*) die "冷备无法识别 $field 路径。";; /*) ;; *) die "冷备需要绝对路径 $field。";; esac
        [ -e "$input" ] && [ "$(realpath "$input")" = "$input" ] || die "冷备找不到实际路径 $field。"
        case "$backup_dir/" in "$input/"*) die '冷备目录位于业务数据路径内。';; esac
        case "$input" in "$state_dir"|"$state_dir"/*) ;; *) set -- "$@" "${input#/}";; esac
    done
    check_backup_space "$@"
    tmp=$(mktemp "$backup_dir/.pending.XXXXXXXX")
    running_services=$(compose ps --services --status running)
    compose stop web worker database
    backup="$backup_dir/pre-upgrade-$(date -u +%Y%m%dT%H%M%SZ)-${tmp##*.}.tar.gz"
    if tar -C / -czf "$tmp" "$@" && tar -tzf "$tmp" >/dev/null &&
       [ ! -e "$backup" ] && [ ! -L "$backup" ] && mv -T -- "$tmp" "$backup" &&
       (cd "$backup_dir" && set -C && sha256sum "${backup##*/}" > "${backup##*/}.sha256" &&
        sha256sum -c --status "${backup##*/}.sha256"); then
        printf '升级前冷备已保存 %s\n' "$backup"
    else
        rm -f "$tmp"
        # Before migration the old configuration is still usable.
        if [ -n "$running_services" ]; then compose start $running_services; fi
        die '冷备失败；数据库未迁移。请核对备份空间和读取权限。'
    fi
}
restore_accounts() {
    key_size=$(wc -c < "$account_key")
    [ "$key_size" -le 65536 ] || die '密钥文件大小无效。'
    # Pipe the host files into the non-root container. Temporary copies live only in tmpfs.
    { printf '%s\n' "$key_size"; cat -- "$account_key" "$account_bundle"; } | compose run --rm --no-deps -T migrate python -c '
import shutil, subprocess, sys, tempfile
from pathlib import Path
stream = sys.stdin.buffer
size = int(stream.readline(16))
if not 0 < size <= 65536:
    raise SystemExit("Invalid key length")
with tempfile.TemporaryDirectory(dir="/tmp") as directory:
    key = Path(directory) / "accounts.key"
    bundle = Path(directory) / "accounts.easphub"
    key.write_bytes(stream.read(size))
    with bundle.open("wb") as out:
        shutil.copyfileobj(stream, out)
    sys.exit(subprocess.call([sys.executable, "scripts/restore_accounts.py", "restore", "--key-file", str(key), "--bundle", str(bundle)]))
'
}
random_secret() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; printf '\n'; }
create_secret() {
    f="$1"
    if [ ! -f "$f" ]; then random_secret >"$f.new"; chmod 444 "$f.new"; mv "$f.new" "$f"; fi
    [ -s "$f" ] || die '密钥为空，请核查运行目录。'
}
if [ "$action" = install ]; then
    import_images
    if [ ! -f "$config" ]; then
        proxy_network=${PROXY_NETWORK:-easphub-plan-review-proxy}
        port=${HTTP_PORT:-3350}
        case "$proxy_network" in ''|-*|*[!A-Za-z0-9_.-]*) die 'PROXY_NETWORK 名称无效。';; esac
        case "$port" in ''|*[!0-9]*) die 'HTTP_PORT 须为 1 至 65535。';; esac
        [ "$port" -ge 1 ] && [ "$port" -le 65535 ] || die 'HTTP_PORT 须为 1 至 65535。'
        mkdir -p "$state_dir/app" "$state_dir/mysql" "$state_dir/secrets"
        chmod 700 "$state_dir/secrets"
        chown 10001:10001 "$state_dir/app"
        chown 999:999 "$state_dir/mysql"
        create_secret "$state_dir/secrets/database_password"
        create_secret "$state_dir/secrets/database_root_password"
        if [ ! -f "$state_dir/secrets/mysql_client" ]; then
            { printf '[client]\nuser=plan_review\nhost=127.0.0.1\nprotocol=tcp\npassword='; cat "$state_dir/secrets/database_password"; } > "$state_dir/secrets/mysql_client.new"
            chmod 444 "$state_dir/secrets/mysql_client.new"
            mv "$state_dir/secrets/mysql_client.new" "$state_dir/secrets/mysql_client"
        fi
        if [ -z "$account_bundle" ] && [ ! -f "$state_dir/secrets/initial-admin-password" ]; then
            random_secret > "$state_dir/secrets/initial-admin-password.new"
            chmod 400 "$state_dir/secrets/initial-admin-password.new"
            mv "$state_dir/secrets/initial-admin-password.new" "$state_dir/secrets/initial-admin-password"
        fi
        cat > "$config.new" <<ENV
APP_IMAGE=$app_image
MYSQL_IMAGE=easphub-plan-review-mysql:8.4.8
TZ=Europe/Budapest
APP_DATA_HOST_PATH=$state_dir/app
MYSQL_DATA_HOST_PATH=$state_dir/mysql
DATABASE_PASSWORD_FILE=$state_dir/secrets/database_password
DATABASE_ROOT_PASSWORD_FILE=$state_dir/secrets/database_root_password
MYSQL_CLIENT_FILE=$state_dir/secrets/mysql_client
PROXY_NETWORK=$proxy_network
HTTP_PORT=$port
# Optional read-only fulfillment lookup. See PLAN_FULFILLMENT.md.
PLAN_EVIDENCE_HOST_FILE=
# Optional company SMTP service; set the values and run server.sh start.
PLAN_REVIEW_SMTP_HOST=
PLAN_REVIEW_SMTP_FROM=
PLAN_REVIEW_SMTP_MODE=starttls
PLAN_REVIEW_SMTP_PORT=
PLAN_REVIEW_SMTP_NETWORK=
PLAN_REVIEW_PUBLIC_URL=
PLAN_REVIEW_SUPERVISOR_ACCOUNT=
PLAN_REVIEW_SECOND_REVIEWER_ACCOUNT=
PLAN_REVIEW_SMTP_USER=
PLAN_REVIEW_SMTP_PASSWORD_HOST_FILE=
ENV
        mv "$config.new" "$config"
    fi
    proxy_network=$(sed -n 's/^PROXY_NETWORK=//p' "$config")
    docker network inspect "$proxy_network" >/dev/null 2>&1 || docker network create "$proxy_network" >/dev/null
    compose config --quiet
    if [ -f "$supplement" ] && [ -z "$original" ]; then
        # The old image can lack --supplement. Run only the check in the new image before the cold backup.
        compose up -d --no-recreate --wait --wait-timeout 300 database
        (export APP_IMAGE="$app_image"
         compose run --rm --no-deps -T migrate python scripts/import_v4_reference.py --supplement --check /dev/stdin < "$supplement")
    fi
    if ! grep -Fxq "APP_IMAGE=$app_image" "$config"; then
        grep -q '^APP_IMAGE=' "$config" || die '现有配置缺少 APP_IMAGE。'
        backup_before_upgrade
        sed "s|^APP_IMAGE=.*$|APP_IMAGE=$app_image|" "$config" > "$config.new"
        mv "$config.new" "$config"
    fi
    compose up -d --wait --wait-timeout 300 database
    compose run --rm --no-deps -T migrate
    if [ -n "$account_bundle" ]; then
        restore_accounts
    else
        admin_input="$state_dir/secrets/initial-admin-password"
    [ -s "$admin_input" ] || admin_input=/dev/null
    compose run --rm --no-deps -T migrate python -c '
from pathlib import Path
import sys
from backend.db import transaction, User
from backend.markets import warehouse_config
from scripts.bootstrap import bootstrap
with transaction() as db:
    existing = db.query(User).first() is not None
if not existing:
    bootstrap("admin", "系统管理员", sys.stdin.readline().strip(), warehouse_config())
    print("初始管理员已建立。")
' < "$admin_input"
    fi
    if [ -n "$original" ]; then
        compose run --rm --no-deps -T migrate python scripts/import_v4_reference.py /dev/stdin < "$original"
    elif [ -f "$supplement" ]; then
        compose run --rm --no-deps -T migrate python scripts/import_v4_reference.py --supplement /dev/stdin < "$supplement"
    fi
    compose up -d --wait --wait-timeout 300 database web worker
    printf '%s\n' '服务已就绪。'
    if [ -n "$backup" ]; then
        trap 'printf "%s\n" "服务已就绪，备份轮换未完成。请检查冷备和可选归档盘。" >&2' EXIT
        finish_backups
        trap - EXIT
    fi
    if [ -z "$account_bundle" ] && [ -s "$state_dir/secrets/initial-admin-password" ]; then
        printf '%s\n' '独立初始化的站点可由管理员读取初始密码文件。' "$state_dir/secrets/initial-admin-password"
    fi
else
    [ -f "$config" ] || die '配置缺失，请先运行 install。'
    case "$action" in
        init-catalogs) compose run --rm --no-deps -T migrate python scripts/initialize_classification_catalogs.py --workbook /dev/stdin < "$2" ;;
        init-v4) compose run --rm --no-deps -T migrate python scripts/import_v4_reference.py /dev/stdin < "$2" ;;
        import-volumes) compose run --rm --no-deps -T migrate python scripts/import_part_volumes.py /dev/stdin --as-of "$3" < "$2" ;;
        restore-accounts) restore_accounts ;;
        start) compose up -d --wait --wait-timeout 300 database web worker ;;
        stop) compose stop web worker database ;;
        status) compose ps ;;
        check-fulfillment)
            compose exec -T web python -c 'from backend.fulfillment import check_link; raise SystemExit(check_link())' ;;
        logs) compose logs --tail 80 web worker database ;;
    esac
fi
