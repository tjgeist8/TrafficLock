#!/usr/bin/env bash

# Exit on errors
set -e

# ------------------------------------------------------------------
# Benchmarks to process (in order)
BENCHMARKS=(
    c17
    c432
    c499
    c880
    c1355
    c1908
    c2670
    c3540
    c5315
    c6288
    c7552
)

# ------------------------------------------------------------------
# Output directory and log
OUTDIR="tests"
mkdir -p "$OUTDIR"

LOGFILE="$OUTDIR/session_$(date +%Y%m%d_%H%M%S).txt"

# Log everything to terminal and file
exec > >(tee -a "$LOGFILE") 2>&1

echo "======================================================"
echo "Batch run started: $(date)"
echo "Output directory: $OUTDIR"
echo "======================================================"
echo

# ------------------------------------------------------------------
# Process each benchmark
for BENCH in "${BENCHMARKS[@]}"; do

    BENCH_FILE="${BENCH}/${BENCH}.v"

    echo "------------------------------------------------------"
    echo "Processing $BENCH_FILE"
    echo "Started: $(date)"
    echo "------------------------------------------------------"

    if [ ! -f "$BENCH_FILE" ]; then
        echo "WARNING: File not found: $BENCH_FILE"
        echo
        continue
    fi

    # Keep a copy of the original Verilog
    cp "$BENCH_FILE" "$OUTDIR/"

    # Output adjacency list
    AL_FILE="$OUTDIR/${BENCH}_al.txt"

    python3 geist_ss.py "$BENCH_FILE" --save "$AL_FILE"
    EXIT_CODE=$?

    if [ "$EXIT_CODE" -ne 0 ]; then
        echo "ERROR: geist_ss.py failed on $BENCH (exit code $EXIT_CODE)"
        echo
        continue
    fi

    if [ ! -f "$AL_FILE" ]; then
        echo "ERROR: Expected output not created: $AL_FILE"
        echo
        continue
    fi

    echo "Finished $BENCH"
    echo

done

echo "======================================================"
echo "Batch run completed: $(date)"
echo "======================================================"