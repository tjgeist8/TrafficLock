#!/usr/bin/env bash

# --- Benchmark input --------------------------------------------------
# Usage: ./run_geist.sh <benchmark_verilog_file>
BENCH_FILE="$1"

if [ -z "$BENCH_FILE" ]; then
    echo "Usage: $0 <benchmark_verilog_file>"
    exit 1
fi

if [ ! -f "$BENCH_FILE" ]; then
    echo "Error: benchmark file not found: $BENCH_FILE"
    exit 1
fi

BENCH_NAME=$(basename "$BENCH_FILE" .v)

# One directory per benchmark, holding everything this pipeline produces:
# the log, a copy of the input netlist, the adjacency list -- and later,
# once prompt generation is wired up, the prompt .txt too.
OUTDIR="$BENCH_NAME"
mkdir -p "$OUTDIR"

# Log file lives inside the benchmark's own directory
LOGFILE="$OUTDIR/session_$(date +%Y%m%d_%H%M%S).txt"

# Save all stdout and stderr to both terminal and log
exec > >(tee -a "$LOGFILE") 2>&1

echo "=== Session started at $(date) ==="

# ------------------------------------------------------------------
echo

echo "Current directory:"
pwd

echo

echo "Listing files:"
ls -lah

echo

echo "Current user:"
whoami

echo

echo "Using benchmark: $BENCH_FILE (module: $BENCH_NAME)"
echo "Output directory: $OUTDIR"
echo

# Keep a copy of the original benchmark file alongside this run's outputs
cp "$BENCH_FILE" "$OUTDIR/"

# --- Run geist_ss.py: benchmark netlist -> prompt + crucial nodes ----
PROMPT_FILE="$OUTDIR/${BENCH_NAME}_prompt.txt"
python3 geist_ss.py "$BENCH_FILE" --save "$PROMPT_FILE"
GEIST_EXIT_CODE=$?

if [ "$GEIST_EXIT_CODE" -ne 0 ]; then
    echo
    echo "!!! ERROR: geist_ss.py exited with code $GEIST_EXIT_CODE."
    exit 1
fi

if [ ! -f "$PROMPT_FILE" ]; then
    echo
    echo "!!! ERROR: geist_ss.py reported success but $PROMPT_FILE was not created."
    exit 1
fi

echo
echo "Prompt saved to: $PROMPT_FILE"

# ------------------------------------------------------------------

echo "=== Session finished at $(date) ==="

# Stop command tracing
set +x

# Clear the terminal before exiting
clear