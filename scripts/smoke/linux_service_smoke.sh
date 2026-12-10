#!/usr/bin/env bash
# Linux service smoke, on a Linux host with Docker, from the repo root:
#   bash scripts/smoke/linux_service_smoke.sh
# 1. builds NotesMCP 0.1.0 and 0.1.1 AppImages in ubuntu:22.04, signed with a throwaway key;
# 2. in a systemd container (no FUSE): --install-service as root with scripted answers,
#    the service answers, a key works from the network, a note survives restart and reboot,
#    the server installs 0.1.1 from a folder feed at its update hour,
#    --uninstall-service keeps /var/lib/notesmcp and --delete-data removes it.
set -euo pipefail
WORK=$(mktemp -d)
NAME=notesmcp-service-smoke
BASE=${BASE:-public.ecr.aws/ubuntu/ubuntu:22.04}
# KEEP=1 keeps the container and the build folder for a look after a failure.
trap '[ "${KEEP:-}" = 1 ] && echo "kept $NAME and $WORK" || { docker rm -f $NAME >/dev/null 2>&1; rm -rf "$WORK"; }' EXIT
if git rev-parse --git-dir >/dev/null 2>&1; then
  git ls-files -co --exclude-standard -z | tar czf "$WORK/src.tgz" --null -T -
else  # an unpacked copy of the tree
  tar czf "$WORK/src.tgz" --exclude=./.venv --exclude=./dist --exclude=./build --exclude=./Releases .
fi

echo "== build AppImages"
cat > "$WORK/build.sh" <<'IN'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq >/dev/null
apt-get install -y -qq curl ca-certificates binutils libicu70 git squashfs-tools zstd >/dev/null
curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1
curl -LsSf https://dot.net/v1/dotnet-install.sh -o /tmp/dotnet-install.sh
bash /tmp/dotnet-install.sh --channel 9.0 --install-dir /opt/dotnet >/dev/null
export DOTNET_ROOT=/opt/dotnet PATH=/opt/dotnet:/root/.dotnet/tools:/root/.local/bin:$PATH
dotnet tool install -g vpk --version 1.2.161 >/dev/null
mkdir /work && cd /work && tar xzf /io/src.tgz
uv python install 3.12 >/dev/null 2>&1
uv sync -q --python 3.12 --extra build >/dev/null 2>&1
export NOTESMCP_RELEASE_KEY=/io/smoke.key
uv run python scripts/release.py keygen
for v in 0.1.0 0.1.1; do
  uv run python scripts/release.py build --version $v --update-source /feed > /io/build-$v.log 2>&1 \
    || { tail -40 /io/build-$v.log; exit 1; }
  uv run python scripts/release.py pack --version $v > /io/pack-$v.log 2>&1 \
    || { tail -40 /io/pack-$v.log; exit 1; }
  cp Releases/linux/*.AppImage /io/NotesMCP-$v.AppImage
done
cp -r Releases/linux /io/feed
ls /io/feed
chown -R "$HOST_UID" /io
IN
docker run --rm -e HOST_UID="$(id -u):$(id -g)" -v "$WORK:/io" "$BASE" bash /io/build.sh

echo "== systemd container"
cat > "$WORK/Dockerfile" <<'IN'
FROM BASE_IMAGE
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq systemd systemd-sysv sudo curl ca-certificates iproute2 >/dev/null && rm -f /lib/systemd/system/multi-user.target.wants/* /etc/systemd/system/*.wants/*
CMD ["/sbin/init"]
IN
sed -i "s|BASE_IMAGE|$BASE|" "$WORK/Dockerfile"
docker build -q -t $NAME "$WORK" >/dev/null
docker run -d --name $NAME --privileged --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup:rw \
  --tmpfs /run --tmpfs /run/lock -v "$WORK:/io:ro" $NAME >/dev/null
inside() { docker exec $NAME bash -c "$1"; }
for i in $(seq 1 30); do inside "systemctl is-system-running 2>/dev/null | grep -qE 'running|degraded'" && break; sleep 1; done
inside "mkdir -p /root/Downloads /feed && cp /io/NotesMCP-0.1.0.AppImage /root/Downloads/NotesMCP.AppImage && chmod +x /root/Downloads/NotesMCP.AppImage"
has_note() {
  local ip body
  ip=$(inside "hostname -I | awk '{print \$1}'")
  body=$(inside "curl -s -H 'Authorization: Bearer $KEY' 'http://$ip:8765/api/v1/queries/find-items?q=Survives'")
  echo "$body" | grep -q '"Survives restarts"' && echo "note is there" || { echo "note missing: $body"; return 1; }
}
wait_up() { for i in $(seq 1 90); do inside "curl -sf -o /dev/null 127.0.0.1:8765/healthz" && return 0; sleep 1; done; inside "journalctl -u notesmcp --no-pager | tail -30"; return 1; }

echo "== --install-service (as root, answers on stdin)"
PW='smoke password long'
OUT=$(inside "cd /root/Downloads && printf '%s\n%s\n2\n1\n' '$PW' '$PW' | APPIMAGE_EXTRACT_AND_RUN=1 ./NotesMCP.AppImage --install-service 2>&1")
echo "$OUT" | grep -vE '^\s+[0-9]\)|Key \(shown' || true
KEY=$(echo "$OUT" | sed -n 's/^Key (shown only now): //p')
[ -n "$KEY" ] || { echo "no key printed"; exit 1; }
inside "systemctl is-active notesmcp"
inside "id notesmcp; stat -c '%U %a %n' /opt/notesmcp/NotesMCP.AppImage /var/lib/notesmcp /var/lib/notesmcp/config.toml /var/lib/notesmcp/master.key"
wait_up
IP=$(inside "hostname -I | awk '{print \$1}'")
echo "from the network without a key: $(inside "curl -s -o /dev/null -w '%{http_code}' http://$IP:8765/api/v1/projects")"
echo "from the network with the key:  $(inside "curl -s -o /dev/null -w '%{http_code}' -H 'Authorization: Bearer $KEY' http://$IP:8765/api/v1/projects")"
inside "curl -s -X POST -H 'Authorization: Bearer $KEY' -H 'Content-Type: application/json' -d '{\"title\":\"Survives restarts\"}' http://$IP:8765/api/v1/items" | head -c 120; echo

echo "== restart and reboot keep the note"
inside "systemctl restart notesmcp"; wait_up
docker restart $NAME >/dev/null; sleep 3; wait_up
inside "systemctl is-enabled notesmcp; systemctl is-active notesmcp"
has_note

echo "== the service installs 0.1.1 from the folder feed it was built with"
inside "cp /io/feed/* /feed/ && chmod -R a+rX /feed"
ADMIN=$(inside "cd /tmp && sudo -u notesmcp env NOTESMCP_CONFIG_DIR=/var/lib/notesmcp NOTESMCP_SQLITE_PATH=/var/lib/notesmcp/notes.db APPIMAGE_EXTRACT_AND_RUN=1 /opt/notesmcp/NotesMCP.AppImage --mint-key smoke-admin --scope admin --kind person 2>/dev/null | tail -1")
AUTH="-H 'Authorization: Bearer $ADMIN'"
inside "curl -s -X POST $AUTH 127.0.0.1:8765/api/v1/settings/update/check"; echo
inside "curl -s -o /dev/null -w 'install: %{http_code}\n' -X POST $AUTH 127.0.0.1:8765/api/v1/settings/update/install"
for i in $(seq 1 120); do
  inside "curl -s $AUTH 127.0.0.1:8765/api/v1/settings/update 2>/dev/null" | grep -q '"current":"0.1.1"' && break; sleep 2
done
inside "curl -s $AUTH 127.0.0.1:8765/api/v1/settings/update"; echo
inside "systemctl is-active notesmcp; systemctl show notesmcp -p NRestarts"
has_note
inside "pgrep -fc 'NotesMCP --serve'"

echo "== own domain through Caddy, with its internal CA"
inside "echo '127.0.0.1 notes.test' >> /etc/hosts"
SETUP_ENV="NOTESMCP_CONFIG_DIR=/var/lib/notesmcp NOTESMCP_SQLITE_PATH=/var/lib/notesmcp/notes.db APPIMAGE_EXTRACT_AND_RUN=1"
# Keep the password, the internet, own domain, its address, no new key.
inside "cd /root && printf '\n3\n1\nhttps://notes.test\n3\n' | env $SETUP_ENV /opt/notesmcp/NotesMCP.AppImage --setup 2>&1" | grep -E 'HTTPS|Not saved|Saved|anywhere'
inside "ls -l /var/lib/notesmcp/caddy"
inside "echo 'caddy_internal_ca = true' >> /var/lib/notesmcp/config.toml && chown -R notesmcp:notesmcp /var/lib/notesmcp && systemctl restart notesmcp"
wait_up
CA=/var/lib/notesmcp/caddy/data/caddy/pki/authorities/local/root.crt
for i in $(seq 1 60); do inside "curl -sf -o /dev/null --cacert $CA https://notes.test/healthz" && break; sleep 1; done
inside "ss -ltn | awk 'NR>1{print \$4}' | sort -u | grep -E ':(80|443|8765|8766)\$'"
echo "https without a key: $(inside "curl -s -o /dev/null -w '%{http_code}' --cacert $CA https://notes.test/api/v1/projects")"
echo "https with the key:  $(inside "curl -s -o /dev/null -w '%{http_code}' --cacert $CA -H 'Authorization: Bearer $KEY' https://notes.test/api/v1/projects")"
echo "spoofed loopback:    $(inside "curl -s -o /dev/null -w '%{http_code}' --cacert $CA -H 'X-Forwarded-For: 127.0.0.1' https://notes.test/api/v1/projects")"
echo "public port direct:  $(inside "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8766/api/v1/projects")"
echo "http redirects:      $(inside "curl -s -o /dev/null -w '%{http_code} %{redirect_url}' http://notes.test/")"
inside "curl -s $AUTH 127.0.0.1:8765/api/v1/settings/reach" | grep -o '"https_problem":[^,}]*'

echo "== --uninstall-service keeps the data, --delete-data removes it"
inside "cp /opt/notesmcp/NotesMCP.AppImage /root/NotesMCP.AppImage"
inside "cd /root && APPIMAGE_EXTRACT_AND_RUN=1 ./NotesMCP.AppImage --uninstall-service"
inside "systemctl is-active notesmcp || true; ls /var/lib/notesmcp; ls /opt/notesmcp 2>&1 || true; id notesmcp 2>&1 || true"
inside "cd /root && APPIMAGE_EXTRACT_AND_RUN=1 ./NotesMCP.AppImage --uninstall-service --delete-data"
inside "ls /var/lib/notesmcp 2>&1 || true"
echo "== done"
