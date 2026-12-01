#!/bin/sh
# Pin, archive, verify, and restore working OneBot/QQNT container images across hosts.
set -eu

usage() {
    cat >&2 <<'EOF'
Usage:
  sh deploy/onebot_archive.sh save <image_or_container> <out_dir>
  sh deploy/onebot_archive.sh load <archive.tar.gz>
EOF
    exit 2
}

sha256_file() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | awk '{print $1}'
    else
        echo "Error: sha256sum or shasum is required." >&2
        exit 1
    fi
}

cmd=${1:-}
case "$cmd" in
    save)
        target=${2:-}
        out_dir=${3:-}
        [ -n "$target" ] && [ -n "$out_dir" ] || usage
        command -v docker >/dev/null 2>&1 || { echo "Error: docker CLI not found." >&2; exit 1; }

        image="$target"
        image_id=$(docker image inspect --format '{{.Id}}' "$image" 2>/dev/null || true)
        if [ -z "$image_id" ]; then
            image_id=$(docker container inspect --format '{{.Image}}' "$target" 2>/dev/null || true)
            [ -n "$image_id" ] || { echo "Error: image or container is unavailable." >&2; exit 1; }
            image=$(docker container inspect --format '{{.Config.Image}}' "$target")
        fi
        mkdir -p "$out_dir"
        safe_name=$(printf '%s' "$image" | tr '/:@' '___' | tr -cd 'A-Za-z0-9._-')
        [ -n "$safe_name" ] || safe_name="onebot-image"
        stamp=$(date -u +%Y%m%dT%H%M%SZ)
        archive="$out_dir/${safe_name}-${stamp}.tar.gz"
        stage=$(mktemp -d "${out_dir%/}/.onebot-archive.XXXXXX")
        trap 'rm -f "$stage/image.tar" "$stage/image.tar.gz"; rmdir "$stage"' EXIT

        echo "Saving image $image ($image_id) -> $archive"
        docker save -o "$stage/image.tar" "$image_id"
        gzip -c "$stage/image.tar" >"$stage/image.tar.gz"
        mv "$stage/image.tar.gz" "$archive"

        digest=$(sha256_file "$archive")
        base_name=$(basename "$archive")
        printf '%s  %s\n' "$digest" "$base_name" >"${archive}.sha256"

        manifest="$out_dir/manifest.json"
        if command -v python3 >/dev/null 2>&1; then
            IMG_TAG="$image" IMG_ID="$image_id" IMG_TS="$stamp" IMG_SHA="$digest" IMG_FILE="$base_name" \
                python3 -c 'import json, os; print(json.dumps({
                    "image": os.environ["IMG_TAG"],
                    "image_id": os.environ["IMG_ID"],
                    "created_at_utc": os.environ["IMG_TS"],
                    "archive": os.environ["IMG_FILE"],
                    "sha256": os.environ["IMG_SHA"],
                }, indent=2))' >"$manifest"
        else
            esc_img=$(printf '%s' "$image" | sed 's/\\/\\\\/g; s/"/\\"/g')
            cat >"$manifest" <<EOF
{
  "image": "$esc_img",
  "image_id": "$image_id",
  "created_at_utc": "$stamp",
  "archive": "$base_name",
  "sha256": "$digest"
}
EOF
        fi
        echo "Archive ready: $archive (sha256: $digest)"
        ;;
    load)
        archive=${2:-}
        [ -n "$archive" ] && [ -f "$archive" ] || usage
        command -v docker >/dev/null 2>&1 || { echo "Error: docker CLI not found." >&2; exit 1; }

        sum_file="${archive}.sha256"
        [ -f "$sum_file" ] || { echo "Error: SHA-256 sidecar is required." >&2; exit 1; }
        expected=$(awk 'NR==1 {print tolower($1)}' "$sum_file")
        actual=$(sha256_file "$archive")
        if [ "${#expected}" -ne 64 ] || [ "$expected" != "$actual" ]; then
            echo "Error: SHA-256 mismatch." >&2
            exit 1
        fi
        echo "SHA-256 verified: $actual"
        gzip -t "$archive"
        docker load -i "$archive"
        ;;
    *)
        usage
        ;;
esac
