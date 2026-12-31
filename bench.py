"""Benchmark: upload & download latency per file, >=100 repetitions, for a given cluster config.
python bench.py --nodes 6 --mode parallel --rate 0 --reps 100 --files all --out results/x.json"""
import argparse, glob, json, os, statistics as st, time
from cluster import Cluster
from client import Client
import zlib, common
import tempfile

def summarize(xs):
    xs = sorted(xs); return dict(avg=st.fmean(xs), median=st.median(xs), min=xs[0], max=xs[-1],
                                 stdev=st.pstdev(xs), p95=xs[int(0.95 * (len(xs) - 1))])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nodes", type=int, default=6); ap.add_argument("--mode", default="parallel")
    ap.add_argument("--rate", type=float, default=0, help="link rate R in bit/s (0 = unthrottled loopback)")
    ap.add_argument("--reps", type=int, default=100); ap.add_argument("--data", default="dataset")
    ap.add_argument("--files", default="all", help="'all' or comma list of stems e.g. notes,archive")
    ap.add_argument("--placement", default="random"); ap.add_argument("--out", required=True)
    ap.add_argument("--codec", default="raw")
    a = ap.parse_args()
    is_delta = a.codec in ("delta_v1", "delta_prev", "delta")
    if is_delta:
        all_paths = sorted(glob.glob(f"{a.data}/*_v*.*"))
        if a.files != "all":
            wanted = set(a.files.split(","))
            all_paths = [p for p in all_paths if os.path.basename(p).split("_v")[0] in wanted]
        groups = {}
        for p in all_paths:
            stem = os.path.basename(p).split("_v")[0]
            groups.setdefault(stem, []).append(p)
        for stem in groups:
            groups[stem].sort(key=lambda p: int(os.path.basename(p).split("_v")[1].split(".")[0]))
    else:
        paths = sorted(glob.glob(f"{a.data}/*_v1.*"))
        if a.files != "all": paths = [p for p in paths if os.path.basename(p).split("_v1")[0] in a.files.split(",")]
    res = dict(config=vars(a), files={}); retries = 0
    workdir = tempfile.mkdtemp(prefix="mp_bench_")
    with Cluster(a.nodes, workdir, a.mode, a.rate, a.placement, a.codec) as cl:
        c = Client(rate_bps=a.rate or None); c_dl = Client()
        for p in paths:
            data = open(p, "rb").read(); stem, ext = os.path.basename(p).split("_v1")
            up, down = [], []
            for rep in range(-3, a.reps):                      # 3 warm-up rounds, not recorded
                name = f"b{rep + 3}_{stem}_v1{ext}"
                for attempt in range(4):                        # a dropped keep-alive connection is retried, the failed round is discarded
                    try:
                        t0 = time.perf_counter(); r = c.store(name, data); t1 = time.perf_counter()
                        assert r.status_code == 201, r.text
                        t2 = time.perf_counter(); g = c_dl.retrieve(name); t3 = time.perf_counter()
                        assert g.content == data
                        break
                    except Exception as e:
                        retries += 1; print("  retry after", repr(e)[:300], "| procs:", len(os.popen("pgrep -f 'node.py|lead.py'").read().split()), flush=True)
                        c, c_dl = Client(rate_bps=a.rate or None), Client()
                        try: c.delete(name)
                        except Exception: pass
                        name = f"b{rep + 3}r{attempt}_{stem}_v1{ext}"
                else: raise RuntimeError("repeated failure")

                c.delete(name)                                  # untimed cleanup
                if rep >= 0: up.append(t1 - t0); down.append(t3 - t2)

            enc_raw, dec_raw = [], []
            for rep in range(-3, a.reps):  # same 3 warm-ups
                t0 = time.perf_counter()
                blob = zlib.compress(data, common.ZLEVEL)
                t1 = time.perf_counter()

                restored = zlib.decompress(blob)
                t2 = time.perf_counter()
                assert restored == data

                if rep >= 0:
                    enc_raw.append(t1 - t0)
                    dec_raw.append(t2 - t1)
                    
            res["files"][os.path.basename(p)] = dict(
            size=len(data),
            zsize=r.json().get("stored_size"),
            up_raw=up,
            down_raw=down,
            compress_raw=enc_raw,
            decompress_raw=dec_raw,
            up=summarize(up),
            down=summarize(down),
            compress=summarize(enc_raw),
            decompress=summarize(dec_raw),
)
            print(f"N={a.nodes} {a.mode} R={a.rate:g} {stem+ext:12s} {len(data):>8d} B  up avg {st.fmean(up)*1e3:8.2f} ms  down avg {st.fmean(down)*1e3:8.2f} ms", flush=True)
        if is_delta:
            for stem, vpaths in groups.items():
                vdata = [(p, open(p, "rb").read(), int(os.path.basename(p).split("_v")[1].split(".")[0]), os.path.splitext(p)[1]) for p in vpaths]
                ext = vdata[0][3]
                up_by_v = {p: [] for p, _, _, _ in vdata}
                down_by_v = {p: [] for p, _, _, _ in vdata}
                zsize_by_v = {}
                for rep in range(-3, a.reps):
                    run_stem = f"b{rep + 3}_{stem}"
                    for attempt in range(4):
                        try:
                            tmp_up, tmp_down = {}, {}
                            for p, data, ver, _ in vdata:
                                name = f"{run_stem}_v{ver}{ext}"
                                t0 = time.perf_counter(); r = c.store(name, data); t1 = time.perf_counter()
                                assert r.status_code == 201, r.text
                                t2 = time.perf_counter(); g = c_dl.retrieve(name); t3 = time.perf_counter()
                                assert g.content == data
                                tmp_up[p] = t1 - t0; tmp_down[p] = t3 - t2
                                zsize_by_v[p] = r.json().get("stored_size")
                            break
                        except Exception as e:
                            retries += 1; print("  retry after", repr(e)[:300], flush=True)
                            c, c_dl = Client(rate_bps=a.rate or None), Client()
                            try: c.delete(f"{run_stem}{ext}")
                            except Exception: pass
                            run_stem = f"b{rep + 3}r{attempt}_{stem}"
                    else: raise RuntimeError("repeated failure")
                    c.delete(f"{run_stem}{ext}")
                    if rep >= 0:
                        for p, _, _, _ in vdata:
                            up_by_v[p].append(tmp_up[p]); down_by_v[p].append(tmp_down[p])
                for p, data, ver, _ in vdata:
                    bname = os.path.basename(p)
                    up, down = up_by_v[p], down_by_v[p]
                    res["files"][bname] = dict(size=len(data), zsize=zsize_by_v[p], up_raw=up, down_raw=down,
                                               up=summarize(up), down=summarize(down))
                    print(f"N={a.nodes} {a.mode} {a.codec} R={a.rate:g} {bname:15s} {len(data):>8d} B -> {zsize_by_v[p]:>8d} B  up avg {st.fmean(up)*1e3:8.2f} ms  down avg {st.fmean(down)*1e3:8.2f} ms", flush=True)
        else:
            for p in paths:
                data = open(p, "rb").read(); stem, ext = os.path.basename(p).split("_v1")
                up, down = [], []
                for rep in range(-3, a.reps):                      # 3 warm-up rounds, not recorded
                    name = f"b{rep + 3}_{stem}_v1{ext}"
                    for attempt in range(4):                        # a dropped keep-alive connection is retried, the failed round is discarded
                        try:
                            t0 = time.perf_counter(); r = c.store(name, data); t1 = time.perf_counter()
                            assert r.status_code == 201, r.text
                            t2 = time.perf_counter(); g = c_dl.retrieve(name); t3 = time.perf_counter()
                            assert g.content == data
                            break
                        except Exception as e:
                            retries += 1; print("  retry after", repr(e)[:300], "| procs:", len(os.popen("pgrep -f 'node.py|lead.py'").read().split()), flush=True)
                            c, c_dl = Client(rate_bps=a.rate or None), Client()
                            try: c.delete(name)
                            except Exception: pass
                            name = f"b{rep + 3}r{attempt}_{stem}_v1{ext}"
                    else: raise RuntimeError("repeated failure")
                    c.delete(name)                                  # untimed cleanup
                    if rep >= 0: up.append(t1 - t0); down.append(t3 - t2)
                res["files"][os.path.basename(p)] = dict(size=len(data), zsize=r.json().get("stored_size"), up_raw=up, down_raw=down,
                                                        up=summarize(up), down=summarize(down))
                print(f"N={a.nodes} {a.mode} R={a.rate:g} {stem+ext:12s} {len(data):>8d} B  up avg {st.fmean(up)*1e3:8.2f} ms  down avg {st.fmean(down)*1e3:8.2f} ms", flush=True)
    res["retries"] = retries
    json.dump(res, open(a.out, "w"))
if __name__ == "__main__": main()
