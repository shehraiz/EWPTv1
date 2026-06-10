#!/usr/bin/env bash
# fetch_srtm.sh — Fetch SRTM1 .hgt tiles for a given location or tile name.
# Usage:
#   ./scripts/fetch_srtm.sh --at 33.9741 72.9261    # tile + 8 neighbours
#   ./scripts/fetch_srtm.sh N33E072                   # specific tile by name
#
# Tiles are public-domain (NASA SRTM on AWS, no auth required).

set -e

SRTM_DIR="$(cd "$(dirname "$0")/.." && pwd)/data/srtm"
mkdir -p "$SRTM_DIR"

tile_name() {
    local lat=$1 lon=$2
    local ns="N" ew="E"
    if (( $(echo "$lat < 0" | bc -l) )); then ns="S"; fi
    if (( $(echo "$lon < 0" | bc -l) )); then ew="W"; fi
    printf "%s%02d%s%03d" "$ns" "$(echo "$lat" | awk '{print int($1)}')" \
                            "$ew" "$(echo "$lon" | awk '{print int($1)}')"
}

fetch_tile() {
    local name=$1
    local url="https://elevation-tiles-prod.s3.amazonaws.com/skadi/${name:0:3}/${name}.hgt.gz"
    local target="$SRTM_DIR/${name}.hgt"

    if [ -f "$target" ]; then
        echo "  Already have: $name"
        return
    fi

    echo -n "  Fetching $name... "
    if curl -sf "$url" -o "${target}.gz" 2>/dev/null; then
        gunzip -f "${target}.gz" 2>/dev/null && echo "OK" || echo "DECOMPRESS FAILED"
    else
        rm -f "${target}.gz"
        echo "NOT AVAILABLE (may not exist at this location)"
    fi
}

if [ "$1" = "--at" ] && [ -n "$2" ] && [ -n "$3" ]; then
    LAT=$2
    LON=$3
    echo "Fetching SRTM tiles around ${LAT}, ${LON}..."

    # Center tile + 8 neighbours
    for dlat in -1 0 1; do
        for dlon in -1 0 1; do
            tlat=$(echo "$LAT + $dlat" | bc)
            tlon=$(echo "$LON + $dlon" | bc)
            name=$(tile_name "$tlat" "$tlon")
            fetch_tile "$name"
        done
    done

elif [ -n "$1" ]; then
    echo "Fetching tile: $1"
    fetch_tile "$1"
else
    echo "Usage:"
    echo "  $0 --at <lat> <lon>    # Fetch tile + 8 neighbours"
    echo "  $0 <tile_name>         # e.g. N33E072"
    exit 1
fi

echo ""
echo "Tiles stored in: $SRTM_DIR"
ls -la "$SRTM_DIR"/*.hgt 2>/dev/null || echo "(no .hgt files yet — using synthetic terrain)"
