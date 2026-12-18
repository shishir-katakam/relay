#!/bin/sh
# Only touches a new container with an anonymous volume. No host ports.
set -eu
cd "$(dirname "$0")"
if [ "$#" -eq 0 ]; then
    image="relay-local:check"
    docker build -t "$image" .
else
    image="$1"
fi
id=$(docker run -d --network none --read-only --tmpfs /tmp:size=96m,mode=1777 \
    --cap-drop ALL --security-opt no-new-privileges --pids-limit 180 --memory 1536m \
    --volume /data -e ALLOW_DEMO=1 -e SECURE_COOKIE=0 -e OPENBLAS_NUM_THREADS=1 "$image")
cleanup() { docker rm -fv "$id" >/dev/null; }
trap cleanup EXIT
trap 'exit 130' INT TERM
docker inspect --format 'User={{.Config.User}} ReadOnly={{.HostConfig.ReadonlyRootfs}} CapDrop={{.HostConfig.CapDrop}} Network={{.HostConfig.NetworkMode}}' "$id"
docker exec "$id" python runtime_probe.py || { docker logs --tail 15 "$id"; exit 1; }
