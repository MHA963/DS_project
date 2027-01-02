#!/bin/bash
# Reproduce Task 1-3 measurements and regenerate summaries/figures.
# Usage: ./run_all.sh <dataset_dir>
set -e

D=${1:-dataset_real}
mkdir -p results sweep

python3 - "$D" <<'PY'
import sys, os, glob
src = open(sorted(glob.glob(sys.argv[1] + "/*_v1.*"))[0], "rb").read()
for stem, size in [("s0100k", 100_000), ("s0500k", 500_000), ("s1000k", 1_000_000),
                   ("s2000k", 2_000_000), ("s5000k", 5_000_000), ("s10000k", 10_000_000)]:
    if size <= len(src):
        open(f"sweep/{stem}_v1.txt", "wb").write(src[:size])
PY

# A. Task 1: real v1 files, unthrottled
for N in 6 12 24; do
    python3 bench.py --data "$D" --nodes "$N" --mode parallel --reps 100 \
        --out "results/real_par_N${N}.json"
done
python3 bench.py --data "$D" --nodes 6 --mode sequential --reps 100 \
    --out results/real_seq_N6.json

# B. Task 1: file-size sweep, unthrottled
for N in 6 12 24; do
    python3 bench.py --data sweep --nodes "$N" --mode parallel --reps 100 \
        --out "results/sweep_par_N${N}.json"
done
python3 bench.py --data sweep --nodes 6 --mode sequential --reps 100 \
    --out results/sweep_seq_N6.json

# C. Task 1: emulated link rates
F=s0100k,s1000k,s10000k
for M in parallel sequential; do
    python3 bench.py --data sweep --nodes 6 --mode "$M" --rate 400e6 --reps 100 \
        --files "$F" --out "results/R400_${M}_N6.json"
done
python3 bench.py --data sweep --nodes 24 --mode parallel --rate 400e6 --reps 100 \
    --files "$F" --out results/R400_parallel_N24.json
for M in parallel sequential; do
    python3 bench.py --data sweep --nodes 6 --mode "$M" --rate 100e6 --reps 100 \
        --files s10000k --out "results/R100_${M}_N6.json"
done

# D. Task 2: zlib compression of the ten v1 fruit files
for N in 6 12 24; do
    python3 bench.py --data "$D" --nodes "$N" --mode parallel \
        --codec zip --reps 100 --files all \
        --out "results/zip_par_N${N}.json"
done

# E. Task 3: delta codecs, apple versions v1-v5
for N in 6 12 24; do
    for CODEC in delta_v1 delta_prev; do
        if [ "$CODEC" = "delta_v1" ]; then REF=v1; else REF=prev; fi
        python3 bench.py --data "$D" --nodes "$N" --mode parallel --codec "$CODEC" \
            --reps 100 --files apple \
            --out "results/task3_${REF}_apple_N${N}.json"
    done
done

# F. Recompute summary data and figures
python3 analysis.py
echo DONE
