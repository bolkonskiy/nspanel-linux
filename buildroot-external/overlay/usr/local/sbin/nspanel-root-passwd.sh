#!/bin/sh
# Factory root password is toor. A replacement is stored as a hash in
# /data/etc/root.passwd.hash and applied here, because / is read-only.
set -eu

HASH_FILE=/data/etc/root.passwd.hash

apply_hash() {
    hash=$1
    case "$hash" in
        \$5\$*|\$6\$*) ;;
        *)
            echo "bad hash" >&2
            return 1
            ;;
    esac
    mount -o remount,rw /
    python3 - "$hash" << 'PY'
import sys
h = sys.argv[1]
path = "/etc/shadow"
lines = open(path, encoding="utf-8").read().splitlines()
out = []
found = False
for line in lines:
    if line.startswith("root:"):
        parts = line.split(":")
        while len(parts) < 9:
            parts.append("")
        parts[1] = h
        if not parts[2]:
            parts[2] = "20000"
        line = ":".join(parts[:9])
        found = True
    out.append(line)
if not found:
    out.append(f"root:{h}:20000:0:99999:7:::")
with open(path, "w", encoding="utf-8") as fh:
    fh.write("\n".join(out) + "\n")
PY
    chmod 640 /etc/shadow 2>/dev/null || chmod 600 /etc/shadow
    mount -o remount,ro /
}

cmd=${1:-apply}
if [ "$cmd" = "set" ]; then
    pw=$(cat)
    n=$(printf '%s' "$pw" | wc -c)
    if [ "$n" -lt 4 ] || [ "$n" -gt 64 ]; then
        echo "password length 4..64" >&2
        exit 1
    fi
    hash=$(printf '%s' "$pw" | python3 -c 'import crypt,sys; print(crypt.crypt(sys.stdin.read(), crypt.METHOD_SHA512))')
    mkdir -p /data/etc
    umask 077
    printf '%s\n' "$hash" > "$HASH_FILE"
    chmod 600 "$HASH_FILE"
    apply_hash "$hash"
elif [ -s "$HASH_FILE" ]; then
    apply_hash "$(head -n 1 "$HASH_FILE" | tr -d '\r\n')"
fi
