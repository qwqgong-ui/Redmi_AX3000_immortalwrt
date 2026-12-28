#!/usr/bin/env bash
# Idempotent, c123-safe sysupgrade flasher and live verifier for Redmi AX3000.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DEFAULT_BUILD_WORK="$(cd "$REPO_ROOT/.." && pwd)/Redmi_AX3000_build/work/master-6.18"
DEFAULT_IMAGE="$DEFAULT_BUILD_WORK/tree/bin/targets/qualcommax/ipq50xx/immortalwrt-qualcommax-ipq50xx-redmi_ax3000-squashfs-factory.ubi"

HOST="192.168.50.1"
IMAGE="$DEFAULT_IMAGE"
BACKUP_DIR=""
ENSURE_ENO1=0
SKIP_VERIFY=0
PING_SECS=60
TRAFFIC_SECS=30

usage() {
	cat <<'EOF'
Usage: flash-ax3000.sh [options]
  --host <ip>          Target router IP (default: 192.168.50.1)
  --image <path>       Path to squashfs-factory.ubi (or sysupgrade image)
  --backup-dir <dir>   Backup directory (default: ../Redmi_AX3000_build/work/master-6.18/flash-backup-<ts>)
  --ensure-eno1        Reconnect host eno1 via nmcli if LAN drops during reboot
  --skip-verify        Skip running verify-ax3000-live.sh after recovery
  --ping-secs <N>      Passed to verify-ax3000-live.sh (default: 60)
  --traffic-secs <N>   Passed to verify-ax3000-live.sh (default: 30)
  -h, --help           Show this help
EOF
}

while [ $# -gt 0 ]; do
	case "$1" in
		--host) HOST="$2"; shift 2 ;;
		--image) IMAGE="$2"; shift 2 ;;
		--backup-dir) BACKUP_DIR="$2"; shift 2 ;;
		--ensure-eno1) ENSURE_ENO1=1; shift ;;
		--skip-verify) SKIP_VERIFY=1; shift ;;
		--ping-secs) PING_SECS="$2"; shift 2 ;;
		--traffic-secs) TRAFFIC_SECS="$2"; shift 2 ;;
		-h|--help) usage; exit 0 ;;
		*) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
	esac
done

SSH_OPTS=(
	-o BatchMode=yes
	-o ConnectTimeout=5
	-o ServerAliveInterval=5
	-o ServerAliveCountMax=2
	-o StrictHostKeyChecking=accept-new
)

rssh() {
	ssh "${SSH_OPTS[@]}" "root@${HOST}" "$@"
}

log() {
	printf '[flash-ax3000 %s] %s\n' "$(date +%H:%M:%S)" "$*"
}

die() {
	printf '[flash-ax3000 ERROR] %s\n' "$*" >&2
	exit 1
}

[ -f "$IMAGE" ] || die "Firmware image not found: $IMAGE"
IMAGE_DIR="$(cd "$(dirname "$IMAGE")" && pwd)"
IMAGE_BASE="$(basename "$IMAGE")"
LOCAL_SHA="$(sha256sum "$IMAGE" | awk '{print $1}')"
log "Image: $IMAGE (sha256=$LOCAL_SHA)"

if [ -f "$IMAGE_DIR/sha256sums" ]; then
	EXPECTED_SHA="$(awk -v f="$IMAGE_BASE" '$2 == "*"f || $2 == f {print $1; exit}' "$IMAGE_DIR/sha256sums")"
	if [ -n "$EXPECTED_SHA" ]; then
		[ "$LOCAL_SHA" = "$EXPECTED_SHA" ] || die "Local SHA256 mismatch vs sha256sums ($LOCAL_SHA != $EXPECTED_SHA)"
		log "Verified image against $IMAGE_DIR/sha256sums"
	fi
fi

log "Checking target router root@${HOST}..."
BOARD_NAME="$(rssh 'cat /tmp/sysinfo/board_name 2>/dev/null' || true)"
[ "$BOARD_NAME" = "redmi,ax3000" ] || die "Unexpected board_name '$BOARD_NAME' (expected redmi,ax3000)"
OLD_BOOT_ID="$(rssh 'cat /proc/sys/kernel/random/boot_id')"
OLD_REV="$(rssh '. /etc/openwrt_release 2>/dev/null; printf "%s" "${DISTRIB_REVISION:-unknown}"')"
OLD_UNAME="$(rssh 'uname -a')"
log "Connected: board=$BOARD_NAME rev=$OLD_REV boot_id=$OLD_BOOT_ID"
log "Current kernel: $OLD_UNAME"

if [ -z "$BACKUP_DIR" ]; then
	BACKUP_DIR="$DEFAULT_BUILD_WORK/flash-backup-$(date +%Y%m%d%H%M%S)"
fi
(umask 077 && mkdir -p "$BACKUP_DIR")
log "Backup directory: $BACKUP_DIR"

log "Backing up router sysupgrade config..."
rssh 'sysupgrade -b -' > "$BACKUP_DIR/sysupgrade-backup.tar.gz"
gzip -t "$BACKUP_DIR/sysupgrade-backup.tar.gz" || die "Corrupt sysupgrade-backup.tar.gz"
log "Saved sysupgrade-backup.tar.gz ($(du -h "$BACKUP_DIR/sysupgrade-backup.tar.gz" | awk '{print $1}'))"

HAD_C123=0
if rssh '[ -x /opt/c123/c123 ]'; then
	HAD_C123=1
	log "Backing up /opt/c123 (excluded from sysupgrade.conf to prevent /tmp OOM)..."
	rssh 'tar -cf - /opt/c123' > "$BACKUP_DIR/opt-c123.tar"
	tar -tf "$BACKUP_DIR/opt-c123.tar" | awk '/(^|\/)opt\/c123\/c123$/ {found=1} END {exit !found}' || die "opt-c123.tar integrity check failed: missing opt/c123/c123"
	log "Verified opt-c123.tar ($(du -h "$BACKUP_DIR/opt-c123.tar" | awk '{print $1}'))"
else
	log "Notice: /opt/c123/c123 not present on router; skipping /opt/c123 backup"
fi

if [ -x "$SCRIPT_DIR/verify-ax3000-live.sh" ]; then
	log "Capturing pre-flash baseline snapshot to $BACKUP_DIR/baseline-before.json..."
	bash "$SCRIPT_DIR/verify-ax3000-live.sh" --host "$HOST" --snapshot-only "$BACKUP_DIR/baseline-before.json" || \
		log "Warning: pre-flash baseline snapshot returned non-zero; continuing"
fi

log "Uploading firmware to /tmp/firmware.ubi..."
scp -O "${SSH_OPTS[@]}" "$IMAGE" "root@${HOST}:/tmp/firmware.ubi"
REMOTE_SHA="$(rssh 'sha256sum /tmp/firmware.ubi' | awk '{print $1}')"
[ "$LOCAL_SHA" = "$REMOTE_SHA" ] || die "Remote SHA256 mismatch ($REMOTE_SHA != $LOCAL_SHA)"
log "Remote SHA256 verified."

log "Validating firmware with sysupgrade -T..."
rssh 'sysupgrade -T /tmp/firmware.ubi'

if [ "$HAD_C123" -eq 1 ]; then
	log "Stopping c123 and dropping caches before sysupgrade to maximize free RAM..."
	rssh '/etc/init.d/c123 stop 2>/dev/null || true; sleep 2; killall c123 2>/dev/null || true; sync; echo 3 > /proc/sys/vm/drop_caches'
else
	rssh 'sync; echo 3 > /proc/sys/vm/drop_caches'
fi

log "Triggering sysupgrade -v /tmp/firmware.ubi (disconnect expected)..."
set +e
rssh 'sysupgrade -v /tmp/firmware.ubi'
UPG_RC=$?
set -e
log "sysupgrade SSH exited with code $UPG_RC (255/0 expected on reboot)"

log "Waiting for router to flash and reboot (up to 180s)..."
sleep 20
DEADLINE=$((SECONDS + 180))
REBOOTED=0
while [ $SECONDS -lt $DEADLINE ]; do
	if [ "$ENSURE_ENO1" -eq 1 ] && command -v nmcli >/dev/null 2>&1; then
		if ! ip -4 addr show dev eno1 2>/dev/null | grep -q 'inet '; then
			log "eno1 has no IPv4; attempting nmcli device connect eno1..."
			nmcli device connect eno1 >/dev/null 2>&1 || true
		fi
	fi
	NEW_BOOT_ID="$(rssh 'cat /proc/sys/kernel/random/boot_id 2>/dev/null' 2>/dev/null || true)"
	if [ -n "$NEW_BOOT_ID" ] && [ "$NEW_BOOT_ID" != "$OLD_BOOT_ID" ]; then
		REBOOTED=1
		break
	fi
	sleep 3
done
[ "$REBOOTED" -eq 1 ] || die "Timed out waiting for router reboot (boot_id still $OLD_BOOT_ID)"

NEW_BOARD="$(rssh 'cat /tmp/sysinfo/board_name 2>/dev/null')"
NEW_REV="$(rssh '. /etc/openwrt_release 2>/dev/null; printf "%s" "${DISTRIB_REVISION:-unknown}"')"
NEW_UNAME="$(rssh 'uname -a')"
[ "$NEW_BOARD" = "redmi,ax3000" ] || die "Unexpected post-flash board_name: $NEW_BOARD"
log "Router is back! new_boot_id=$NEW_BOOT_ID rev=$NEW_REV"
log "New kernel: $NEW_UNAME"

if [ "$HAD_C123" -eq 1 ]; then
	log "Restoring /opt/c123 using BusyBox-compatible tar -xf - -C / ..."
	rssh 'tar -xf - -C /' < "$BACKUP_DIR/opt-c123.tar"
	rssh 'TOKIO_WORKER_THREADS=2 /usr/bin/c123 -c /etc/c123/config.yaml --check' || die "c123 --check failed after restore!"
	log "c123 --check passed; starting /etc/init.d/c123..."
	rssh '/etc/init.d/c123 restart'
	C123_READY=0
	for _ in $(seq 1 35); do
		if rssh 'pidof c123 >/dev/null 2>&1 && netstat -lnt 2>/dev/null | awk "\$4 ~ /:1789[45]\$/ {found=1} END {exit !found}" && netstat -lnu 2>/dev/null | awk "\$4 ~ /:1789[45]\$/ {found=1} END {exit !found}"'; then
			C123_READY=1
			break
		fi
		sleep 1
	done
	[ "$C123_READY" -eq 1 ] || die "c123 did not become ready on port 17894/17895 within 35s"
	log "c123 restored, verified, and listening on TCP+UDP :17894/17895."
fi

log "Waiting for phy1-sta0, qca-dwmac-nss (eth1), qca-dsa-nss, and jailed dnsmasq/ntpd readiness..."
NET_READY=0
for _ in $(seq 1 45); do
	if rssh 'iw dev phy1-sta0 link 2>/dev/null | grep -q "^Connected to" && grep -q "dev=eth1 fw_link=up" /sys/kernel/debug/qca-dwmac-nss/status 2>/dev/null && [ "$(cat /sys/module/qca_dsa_nss/parameters/ready 2>/dev/null)" = "Y" ] && pidof dnsmasq >/dev/null 2>&1 && netstat -lnu 2>/dev/null | awk "\$4 ~ /:67\$/ {found=1} END {exit !found}"'; then
		NET_READY=1
		break
	fi
	sleep 1
done
[ "$NET_READY" -eq 1 ] || die "Timed out waiting for phy1-sta0 + eth1 fw_link=up + qca-dsa-nss ready=Y + dnsmasq UDP:67"
log "Data plane and LAN DHCP ready (phy1-sta0 connected, eth1 fw_link=up, qca-dsa-nss ready=Y, dnsmasq UDP:67)."

if [ "$SKIP_VERIFY" -eq 0 ]; then
	log "Running live strict hard-gate verification..."
	exec bash "$SCRIPT_DIR/verify-ax3000-live.sh" \
		--host "$HOST" \
		--baseline "$BACKUP_DIR/baseline-before.json" \
		--ping-secs "$PING_SECS" \
		--traffic-secs "$TRAFFIC_SECS"
fi

log "Flash and recovery complete (--skip-verify set)."
