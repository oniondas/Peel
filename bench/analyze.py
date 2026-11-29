"""Turn runs, judgements and probes into tables, figures and results.json.

    python -m bench.analyze        # writes docs/benchmarks/{figures,results.json,tables.md}
"""

from __future__ import annotations

import itertools
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from scipy import stats  # noqa: E402

from peel.agents.grounding import check_claim  # noqa: E402
from peel.embed import _hash_vec, cosine  # noqa: E402
from peel.models import Claim  # noqa: E402

from .judge import load_runs  # noqa: E402
from .llm import LEDGER  # noqa: E402
from .night import VARIANTS  # noqa: E402
from .probes import rebuild_pack  # noqa: E402
from .topics import TOPICS  # noqa: E402

DOCS = Path("docs/benchmarks")
FIG = DOCS / "figures"
JUDGE = Path("bench/out/judge")
PROBES = Path("bench/out/probes")
RNG = np.random.default_rng(0)

# ---------------------------------------------------------------- style
INK, INK2, GRID, SURF = "#191919", "#666666", "#e6e6e6", "#ffffff"
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET, RED = ("#257de0", "#f47230", "#00b894", "#f2a600",
                                                          "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
NEUTRAL = "#9a9a9a"
LABEL = {"full": "Full pipeline", "no_reflect": "− reflection", "no_tournament": "− Elo tournament",
         "no_evolve": "− evolution", "no_grounding": "− grounding check", "no_dedupe": "− proximity dedupe",
         "no_meta": "− meta-review", "single_call": "Single-call baseline"}
TOPIC_LABEL = {t["slug"]: t["field"] for t in TOPICS}


def vcolor(v: str) -> str:
    return BLUE if v == "full" else ORANGE if v == "single_call" else NEUTRAL


plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.titlesize": 11, "axes.titleweight": "bold",
    "axes.labelcolor": INK, "text.color": INK, "xtick.color": INK2, "ytick.color": INK2,
    "axes.edgecolor": "#bdbdbd", "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "legend.frameon": False, "lines.linewidth": 2,
})


def save(fig, name: str) -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG / f"{name}.png", dpi=200, bbox_inches="tight")
    fig.savefig(FIG / f"{name}.pdf", bbox_inches="tight")
    plt.close(fig)


def boot_ci(x, fn=np.mean, n=2000) -> tuple[float, float, float]:
    x = np.asarray(x, float)
    if len(x) == 0:
        return (math.nan, math.nan, math.nan)
    bs = [fn(RNG.choice(x, len(x))) for _ in range(n)]
    return float(fn(x)), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))


def jl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()] if path.exists() else []


def jload(path: Path):
    return json.loads(path.read_text()) if path.exists() else []


# ---------------------------------------------------------- statistics
def bradley_terry(rows: list[dict], players: list[str], iters: int = 500) -> dict[str, float]:
    """MM algorithm (Hunter 2004) with a weak prior (one virtual win and loss vs a pivot)."""
    w = defaultdict(float)
    n = defaultdict(float)
    for r in rows:
        a, b = r["first"], r["second"]
        win, lose = r["winner"], (b if r["winner"] == a else a)
        w[win] += 1
        n[frozenset((a, b))] += 1
    p = {x: 1.0 for x in players}
    for _ in range(iters):
        new = {}
        for i in players:
            denom = sum(n[frozenset((i, j))] / (p[i] + p[j]) for j in players if j != i) + 2 / (p[i] + 1)
            new[i] = (w[i] + 1) / denom
        g = math.exp(np.mean([math.log(v) for v in new.values()]))
        p = {k: v / g for k, v in new.items()}
    return {k: math.log(v) for k, v in p.items()}


def kendall(a: list[str], b: list[str]) -> float:
    common = [x for x in a if x in b]
    if len(common) < 3:
        return math.nan
    return stats.kendalltau([a.index(x) for x in common], [b.index(x) for x in common]).statistic


def kripp_alpha_ordinal(units: list[list[int]]) -> float:
    """Krippendorff's alpha, ordinal metric, for units rated by >=2 coders."""
    units = [u for u in units if len(u) >= 2]
    vals = sorted({v for u in units for v in u})
    if len(vals) < 2:
        return math.nan
    idx = {v: i for i, v in enumerate(vals)}
    o = np.zeros((len(vals), len(vals)))
    for u in units:
        m = len(u)
        for i, j in itertools.permutations(range(m), 2):
            o[idx[u[i]], idx[u[j]]] += 1 / (m - 1)
    nc = o.sum(1)
    ntot = nc.sum()

    def delta(c, k):
        lo, hi = min(c, k), max(c, k)
        s = nc[lo:hi + 1].sum() - (nc[lo] + nc[hi]) / 2
        return s ** 2

    do = sum(o[c, k] * delta(c, k) for c in range(len(vals)) for k in range(len(vals)))
    de = sum(nc[c] * nc[k] * delta(c, k) for c in range(len(vals)) for k in range(len(vals))) / (ntot - 1)
    return 1 - do / de if de else math.nan


def fleiss_kappa(table: list[list[int]]) -> float:
    t = np.asarray(table, float)
    n = t.sum(1)[0]
    p_j = t.sum(0) / t.sum()
    p_i = ((t * t).sum(1) - n) / (n * (n - 1))
    pe = (p_j ** 2).sum()
    return float((p_i.mean() - pe) / (1 - pe))


# ---------------------------------------------------------------- loading
def runs_by_variant(runs):
    out = defaultdict(list)
    for s in runs:
        out[s["bench"]["variant"]].append(s)
    return out


def llm_calls(run_dir: Path) -> list[dict]:
    out = []
    for line in (run_dir / "trace.jsonl").read_text().splitlines():
        e = json.loads(line)
        if e["kind"] == "llm.call":
            out.append(e)
    return out


def stage(step: str) -> str:
    s = step.split(":")[0]
    return {"match": "tournament", "reflect": "reflection", "generate": "generation", "evolve": "evolution",
            "metareview": "meta-review", "already_done": "already-done", "killtest": "kill-test"}.get(s, s)


# =================================================================== sections
def ablation(runs, R: dict) -> None:
    rub = jl(JUDGE / "rubric.jsonl")
    pw = [r for r in jl(JUDGE / "pairwise.jsonl") if r["first"] in VARIANTS and r["second"] in VARIANTS]
    by = runs_by_variant(runs)
    rows = []
    for v in VARIANTS:
        rs = by.get(v, [])
        top1 = [r["overall"] for r in rub if r["variant"] == v and r["rank"] == 1]
        top3 = [r["overall"] for r in rub if r["variant"] == v and r["rank"] and r["rank"] <= 3]
        crit = {c: boot_ci([r[c] for r in rub if r["variant"] == v and r["rank"] and r["rank"] <= 3])[0]
                for c in ("novelty", "plausibility", "testability", "specificity", "relevance")}
        cost = [s["cost"]["metered_usd"] for s in rs]
        wall = [s["bench"]["wall_s"] for s in rs]
        calls = [s["cost"]["calls"] for s in rs]
        # real citation check on what the brief would show (top 3), even for no_grounding
        g_ok, g_all, uniq = 0, 0, []
        for s in rs:
            pack = rebuild_pack(s)
            hs = {h["hid"]: h for h in s["hypotheses"]}
            top = [hs[x] for x in s["leaderboard"][:3]]
            for h in top:
                for c in h["claims"]:
                    g_all += 1
                    g_ok += check_claim(Claim(text=c["text"], cite=c["cite"], quote=c["quote"]), pack).status == "grounded"
            vecs = [_hash_vec(f"{h['title']}. {h['statement']}") for h in top]
            sims = [cosine(a, b) for a, b in itertools.combinations(vecs, 2)]
            uniq.append(max(sims) if sims else 0)
        vs_full = [r for r in pw if "full" in (r["first"], r["second"]) and v in (r["first"], r["second"]) and v != "full"]
        wins = [1.0 if r["winner"] == v else 0.0 for r in vs_full]
        rows.append({
            "variant": v, "label": LABEL[v], "nights": len(rs),
            "overall_top1": boot_ci(top1), "overall_top3": boot_ci(top3), "criteria_top3": crit,
            "win_rate_vs_full": boot_ci(wins) if wins else None, "n_vs_full": len(wins),
            "usd_per_night": boot_ci(cost), "wall_s": boot_ci(wall), "calls": float(np.mean(calls)) if calls else math.nan,
            "premises_valid_top3": g_ok / g_all if g_all else math.nan, "premises_top3": g_all,
            "max_sim_top3": float(np.mean(uniq)) if uniq else math.nan,
        })
    # Bradley-Terry over all pairwise judgements, bootstrap by (topic, seed) group
    groups = defaultdict(list)
    for r in pw:
        groups[(r["topic"], r["seed"])].append(r)
    keys = list(groups)
    bt = bradley_terry(pw, VARIANTS) if pw else {}
    bts = []
    for _ in range(300):
        sample = [r for k in RNG.choice(len(keys), len(keys)) for r in groups[keys[k]]] if keys else []
        if sample:
            bts.append(bradley_terry(sample, VARIANTS, iters=200))
    for row in rows:
        v = row["variant"]
        if bt:
            xs = [b[v] - b["full"] for b in bts]
            row["bt_vs_full"] = (bt[v] - bt["full"], float(np.percentile(xs, 2.5)), float(np.percentile(xs, 97.5)))
    R["ablation"] = rows

    if not rub:
        return
    # ---- Figure 1: Bradley-Terry strength + top-1 rubric, side by side
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.9), sharey=True)
    order = sorted(rows, key=lambda r: r.get("bt_vs_full", (0,))[0])
    y = np.arange(len(order))
    ax = axes[0]
    for i, r in enumerate(order):
        m, lo, hi = r.get("bt_vs_full", (math.nan,) * 3)
        ax.plot([lo, hi], [i, i], color=vcolor(r["variant"]), lw=2, solid_capstyle="round")
        ax.plot(m, i, "o", ms=8, color=vcolor(r["variant"]), mec=SURF, mew=2)
    ax.axvline(0, color=INK2, lw=1, ls=(0, (3, 3)))
    ax.set_yticks(y, [r["label"] for r in order])
    ax.set_xlabel("Bradley–Terry strength vs full (log-odds)")
    ax.set_title("Blind pairwise preference")
    ax = axes[1]
    for i, r in enumerate(order):
        m, lo, hi = r["overall_top1"]
        ax.plot([lo, hi], [i, i], color=vcolor(r["variant"]), lw=2, solid_capstyle="round")
        ax.plot(m, i, "o", ms=8, color=vcolor(r["variant"]), mec=SURF, mew=2)
    ax.set_xlabel("Judge 'overall' score of #1 hypothesis (1–10)")
    ax.set_title("Absolute rubric score")
    fig.suptitle("Fig. 1  What each stage is worth: ablations vs the full pipeline (95% bootstrap CI)", x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, "fig1_ablations")

    # ---- Figure 2: rubric criteria profile, top-3
    crits = ["novelty", "plausibility", "testability", "specificity", "relevance"]
    fig, ax = plt.subplots(figsize=(10, 3.6))
    vs = [r for r in rows if r["nights"]]
    width = 0.8 / len(vs)
    shades = {v: c for v, c in zip(VARIANTS, ["#257de0", "#5f5f5f", "#777777", "#8f8f8f", "#a7a7a7", "#bdbdbd", "#d0d0d0", "#f47230"])}
    for i, r in enumerate(vs):
        xs = np.arange(len(crits)) + (i - len(vs) / 2 + 0.5) * width
        ax.bar(xs, [r["criteria_top3"][c] for c in crits], width * 0.9, color=shades[r["variant"]], label=r["label"])
    ax.set_xticks(np.arange(len(crits)), crits)
    ax.set_ylabel("Mean judge score, top-3 (1–10)")
    lo = min(r["criteria_top3"][c] for r in vs for c in crits)
    ax.set_ylim(max(0, math.floor(lo) - 1), 10)
    ax.legend(ncol=4, fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.12))
    ax.set_title("Fig. 2  Where the quality comes from: judge criteria by variant", loc="left")
    save(fig, "fig2_criteria")

    # ---- Figure 3: head-to-head win rate against the full pipeline, two judges
    second = jl(JUDGE / "second.jsonl")
    fig, ax = plt.subplots(figsize=(7.6, 3.8))
    abl = sorted([r for r in rows if r["variant"] != "full" and r["win_rate_vs_full"]], key=lambda r: r["win_rate_vs_full"][0])
    for i, r in enumerate(abl):
        m, lo, hi = r["win_rate_vs_full"]
        ax.plot([lo * 100, hi * 100], [i, i], color=vcolor(r["variant"]) if r["variant"] == "single_call" else "#7a7a7a", lw=2, solid_capstyle="round")
        ax.plot(m * 100, i, "o", ms=9, color=vcolor(r["variant"]) if r["variant"] == "single_call" else "#7a7a7a", mec=SURF, mew=2)
        ws = [x["winner"] == r["variant"] for x in second if r["variant"] in (x["first"], x["second"])]
        if ws:
            ax.plot(np.mean(ws) * 100, i, "D", ms=6, color=VIOLET, mec=SURF, mew=1.5, label="Haiku 5.5 judge" if i == 0 else None)
        ax.text(101, i, f"{r['usd_per_night'][0] * 100:.1f}¢/night", va="center", fontsize=8.5, color=INK2)
    ax.plot([], [], "o", ms=9, color="#7a7a7a", label="Sonnet 5.5 judge (95% CI)")
    ax.axvline(50, color=INK2, lw=1, ls=(0, (3, 3)))
    ax.set_yticks(range(len(abl)), [r["label"] for r in abl])
    ax.set_xlim(0, 100)
    ax.set_xlabel("% of blind head-to-heads won against the full pipeline (#1 vs #1, both orders)")
    ax.legend(loc="lower right", fontsize=8.5)
    ax.set_title(f"Fig. 3  Head-to-head against the full pipeline ({R_full_cost(rows)})", loc="left")
    save(fig, "fig3_head_to_head")


def R_full_cost(rows) -> str:
    f = next(r for r in rows if r["variant"] == "full")
    return f"full: {f['usd_per_night'][0] * 100:.1f}¢/night"


def by_topic(runs, R):
    rub = jl(JUDGE / "rubric.jsonl")
    if not rub:
        return
    topics = [t["slug"] for t in TOPICS]
    mat = np.full((len(VARIANTS), len(topics)), np.nan)
    for i, v in enumerate(VARIANTS):
        for j, t in enumerate(topics):
            xs = [r["overall"] for r in rub if r["variant"] == v and r["topic"] == t and r["rank"] and r["rank"] <= 3]
            if xs:
                mat[i, j] = np.mean(xs)
    R["by_topic"] = {"variants": VARIANTS, "topics": topics, "overall_top3": mat.tolist()}
    fig, ax = plt.subplots(figsize=(8.6, 3.9))
    im = ax.imshow(mat, cmap="Blues", aspect="auto", vmin=np.nanmin(mat) - 0.3, vmax=np.nanmax(mat))
    ax.set_xticks(range(len(topics)), [TOPIC_LABEL[t] for t in topics], rotation=20, ha="right")
    ax.set_yticks(range(len(VARIANTS)), [LABEL[v] for v in VARIANTS])
    ax.grid(False)
    for i in range(len(VARIANTS)):
        for j in range(len(topics)):
            if not np.isnan(mat[i, j]):
                ax.text(j, i, f"{mat[i, j]:.1f}", ha="center", va="center", fontsize=8.5,
                        color=SURF if mat[i, j] > np.nanmean(mat) + 0.25 else INK)
    fig.colorbar(im, ax=ax, fraction=0.03, label="Judge overall, top-3")
    ax.set_title("Fig. 4  Per-topic judge score (6 fields)", loc="left")
    save(fig, "fig4_topics")


def elo_section(runs, R):
    full = [s for s in runs if s["bench"]["variant"] == "full"]
    rub = jl(JUDGE / "rubric.jsonl")
    # convergence of the in-night ranking to its own final order
    curves = []
    for s in full:
        final = s["leaderboard"]
        elo = {h["hid"]: 1200.0 for h in s["hypotheses"]}
        born = {}
        pts = []
        ms = sorted(s["matches"], key=lambda m: m["mid"])
        for k, m in enumerate(ms, 1):
            for x in (m["a"], m["b"]):
                born.setdefault(x, k)
            elo[m["a"]], elo[m["b"]] = m["elo_a"][1], m["elo_b"][1]
            ranked = sorted([x for x in final], key=lambda x: (-elo[x], x))
            pts.append((k / len(ms), kendall(ranked, final)))
        curves.append(pts)
    # Elo vs external judge (within night)
    rho = []
    pairs = []
    for s in full:
        b = s["bench"]
        rr = {r["hid"]: r["overall"] for r in rub if r["topic"] == b["topic"] and r["variant"] == "full" and r["seed"] == b["seed"]}
        hs = [h for h in s["hypotheses"] if h["status"] == "active" and h["hid"] in rr]
        if len(hs) >= 5:
            e, j = [h["elo"] for h in hs], [rr[h["hid"]] for h in hs]
            rho.append(stats.spearmanr(e, j).statistic)
            mean_e = np.mean(e)
            pairs += [(x - mean_e, y) for x, y in zip(e, j)]
    # round robin reference (pipeline judge, both orders)
    rrr = jload(PROBES / "elo_roundrobin.json")
    ref = {}
    pos = {"first_won": 0, "n": 0, "consistent": 0, "pairs": 0}
    tau_swiss, sub_curve = [], defaultdict(list)
    for t in {r["topic"] for r in rrr}:
        rows = [r for r in rrr if r["topic"] == t]
        players = sorted({r["first"] for r in rows} | {r["second"] for r in rows})
        bt = bradley_terry(rows, players)
        ref[t] = sorted(players, key=lambda x: -bt[x])
        pos["n"] += len(rows)
        pos["first_won"] += sum(r["winner"] == r["first"] for r in rows)
        d = defaultdict(list)
        for r in rows:
            d[frozenset((r["first"], r["second"]))].append(r["winner"])
        for ws in d.values():
            if len(ws) == 2:
                pos["pairs"] += 1
                pos["consistent"] += ws[0] == ws[1]
        s1 = next((s for s in full if s["bench"]["topic"] == t and s["bench"]["seed"] == 1), None)
        if s1:
            tau_swiss.append(kendall([x for x in s1["leaderboard"] if x in players], ref[t]))
        # how many random matches does Elo need to recover the round-robin order?
        for n_m in (5, 10, 15, 20, 30, 45, 66, 100, 132):
            for rep in range(40):
                rng = random.Random(rep * 1000 + n_m)
                sample = [rng.choice(rows) for _ in range(n_m)] if n_m > len(rows) else rng.sample(rows, n_m)
                e = {p: 1200.0 for p in players}
                for r in sample:
                    w, l = r["winner"], (r["second"] if r["winner"] == r["first"] else r["first"])
                    ex = 1 / (1 + 10 ** ((e[l] - e[w]) / 400))
                    e[w] += 32 * (1 - ex)
                    e[l] -= 32 * (1 - ex)
                sub_curve[n_m].append(kendall(sorted(players, key=lambda x: (-e[x], x)), ref[t]))
    R["elo"] = {
        "spearman_elo_vs_judge": boot_ci(rho) if rho else None, "n_nights": len(rho),
        "swiss_vs_roundrobin_tau": boot_ci(tau_swiss) if tau_swiss else None,
        "pipeline_judge_first_position_win_rate": pos["first_won"] / pos["n"] if pos["n"] else None,
        "pipeline_judge_order_consistency": pos["consistent"] / pos["pairs"] if pos["pairs"] else None,
        "roundrobin_matches": pos["n"],
        "matches_per_night": float(np.mean([len(s["matches"]) for s in full])) if full else None,
        "random_matches_tau": {k: float(np.nanmean(v)) for k, v in sorted(sub_curve.items())},
    }
    if not curves:
        return
    fig, axes = plt.subplots(1, 3, figsize=(12.5, 3.7))
    ax = axes[0]
    grid = np.linspace(0.05, 1, 20)
    interp = np.array([[next((t for f, t in c if f >= g), c[-1][1]) for g in grid] for c in curves], float)
    med = np.nanmedian(interp, 0)
    q1, q3 = np.nanpercentile(interp, 25, 0), np.nanpercentile(interp, 75, 0)
    ax.fill_between(grid * 100, q1, q3, color=BLUE, alpha=0.18, lw=0)
    ax.plot(grid * 100, med, color=BLUE)
    for x in (100 / 3, 200 / 3):
        ax.axvline(x, color=INK2, lw=1, ls=(0, (3, 3)))
    ax.set_xlabel("% of the night's matches played")
    ax.set_ylabel("Kendall τ to final ranking")
    ax.set_title("a. In-night convergence", loc="left")
    ax.set_ylim(-0.2, 1.02)
    ax = axes[1]
    if sub_curve:
        ks = sorted(sub_curve)
        m = [np.nanmean(sub_curve[k]) for k in ks]
        lo = [np.nanpercentile(sub_curve[k], 25) for k in ks]
        hi = [np.nanpercentile(sub_curve[k], 75) for k in ks]
        ax.fill_between(ks, lo, hi, color=BLUE, alpha=0.18, lw=0)
        ax.plot(ks, m, color=BLUE, marker="o", ms=5)
        mpn = R["elo"]["matches_per_night"]
        ax.axvline(mpn, color=ORANGE, lw=1.5, ls=(0, (3, 3)))
        ax.annotate(f"pipeline: {mpn:.0f} matches", (mpn, 0.05), xytext=(5, 0), textcoords="offset points", color=INK, fontsize=8.5)
        ax.set_xscale("log")
        ax.set_xlabel("Random matches played (log)")
        ax.set_ylabel("Kendall τ to round-robin BT order")
    ax.set_title("b. Matches to recover reference order", loc="left")
    ax = axes[2]
    if pairs:
        x, y = zip(*pairs)
        jit = RNG.uniform(-0.18, 0.18, len(y))
        ax.scatter(x, np.array(y) + jit, s=16, color=BLUE, alpha=0.55, edgecolors=SURF, linewidths=0.5)
        sl = stats.linregress(x, y)
        xx = np.linspace(min(x), max(x), 10)
        ax.plot(xx, sl.intercept + sl.slope * xx, color=INK2, lw=1.5)
        r = R["elo"]["spearman_elo_vs_judge"]
        ax.text(0.02, 0.96, f"within-night Spearman ρ = {r[0]:.2f} [{r[1]:.2f}, {r[2]:.2f}]", transform=ax.transAxes, va="top", fontsize=8.5)
        ax.set_xlabel("Elo − night mean")
        ax.set_ylabel("External judge overall (jittered)")
    ax.set_title("c. Elo vs outside judge", loc="left")
    fig.suptitle("Fig. 5  Elo tournament: convergence, sample efficiency and validity", x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, "fig5_elo")


def critics(runs, R):
    full = [s for s in runs if s["bench"]["variant"] in ("full", "no_grounding", "no_dedupe", "no_meta", "no_evolve")]
    dims = ("plausibility", "novelty", "testability", "grounding")
    alpha = {}
    for d in dims:
        units = []
        for s in full:
            for h in s["hypotheses"]:
                if len(h["reviews"]) >= 2:
                    units.append([r["scores"][d] for r in h["reviews"]])
        alpha[d] = kripp_alpha_ordinal(units)
    table = []
    for s in full:
        for h in s["hypotheses"]:
            if len(h["reviews"]) == 3:
                c = Counter(r["verdict"] for r in h["reviews"])
                table.append([c["accept"], c["revise"], c["reject"]])
    kappa = fleiss_kappa(table) if table else math.nan
    # pairwise critic correlations on the mean score
    pc = {}
    crit = ("methodologist", "skeptic", "novelty")
    for a, b in itertools.combinations(crit, 2):
        xa, xb = [], []
        for s in full:
            for h in s["hypotheses"]:
                rv = {r["critic"]: np.mean(list(r["scores"].values())) for r in h["reviews"]}
                if a in rv and b in rv:
                    xa.append(rv[a]), xb.append(rv[b])
        pc[f"{a}~{b}"] = stats.spearmanr(xa, xb).statistic if len(xa) > 5 else math.nan
    # critic mean vs external judge
    rub = {(r["topic"], r["variant"], r["seed"], r["hid"]): r for r in jl(JUDGE / "rubric.jsonl")}
    xs, ys, dimcorr = [], [], {}
    pairs_dim = defaultdict(lambda: ([], []))
    jmap = {"plausibility": "plausibility", "novelty": "novelty", "testability": "testability"}
    for s in runs:
        b = s["bench"]
        for h in s["hypotheses"]:
            r = rub.get((b["topic"], b["variant"], b["seed"], h["hid"]))
            if r and h["reviews"]:
                xs.append(np.mean([np.mean(list(x["scores"].values())) for x in h["reviews"]]))
                ys.append(r["overall"])
                for d, jd in jmap.items():
                    pairs_dim[d][0].append(np.mean([x["scores"][d] for x in h["reviews"]]))
                    pairs_dim[d][1].append(r[jd])
    for d, (a, b) in pairs_dim.items():
        dimcorr[d] = stats.spearmanr(a, b).statistic if len(a) > 5 else math.nan
    spread = Counter()
    for s in full:
        for row in s.get("disagreement", []):
            for d, v in row["dims"].items():
                spread[(d, v["spread"])] += 1
    R["critics"] = {"kripp_alpha": alpha, "fleiss_kappa_verdict": kappa, "n_triples": len(table),
                    "pairwise_spearman": pc, "critic_mean_vs_judge_spearman": stats.spearmanr(xs, ys).statistic if len(xs) > 5 else None,
                    "per_dimension_vs_judge": dimcorr,
                    "split_rate": {d: sum(spread[(d, k)] for k in range(2, 5)) / max(1, sum(spread[(d, k)] for k in range(0, 5))) for d in dims}}
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.4))
    ax = axes[0]
    ds = list(dims)
    ax.barh(range(len(ds)), [alpha[d] for d in ds], color=BLUE, height=0.55)
    for i, d in enumerate(ds):
        ax.text(max(alpha[d], 0) + 0.01, i, f"{alpha[d]:.2f}", va="center", fontsize=9)
    ax.axvline(0.667, color=INK2, lw=1, ls=(0, (3, 3)))
    ax.text(0.672, len(ds) - 0.55, "0.667: 'tentative'\nreliability", fontsize=8, color=INK2, va="top")
    ax.set_yticks(range(len(ds)), ds)
    ax.set_xlim(min(0, min(alpha.values()) - 0.05), 1)
    ax.set_xlabel("Krippendorff's α (ordinal) across 3 critics")
    ax.set_title("a. Do the critics agree?", loc="left")
    ax = axes[1]
    labs = list(pc) + ["critics vs judge"]
    vals = list(pc.values()) + [R["critics"]["critic_mean_vs_judge_spearman"] or 0]
    ax.barh(range(len(labs)), vals, color=[NEUTRAL] * len(pc) + [ORANGE], height=0.55)
    for i, v in enumerate(vals):
        ax.text(v + 0.01, i, f"{v:.2f}", va="center", fontsize=9)
    ax.set_yticks(range(len(labs)), [l.replace("~", " vs ") for l in labs])
    ax.set_xlim(0, 1)
    ax.set_xlabel("Spearman ρ of mean scores")
    ax.set_title("b. Critic–critic and critic–judge correlation", loc="left")
    fig.suptitle("Fig. 6  Reflection: agreement between the three critics", x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, "fig6_critics")


def grounding(runs, R):
    g = jload(PROBES / "grounding.json")
    ent = jload(PROBES / "entail.json")
    # generation-side statistics: why premises were struck
    reasons = Counter()
    per_variant = defaultdict(lambda: [0, 0])
    for s in runs:
        pack = None
        for h in s["hypotheses"]:
            for c in h["claims"]:
                if s["bench"]["variant"] == "no_grounding":
                    pack = pack or rebuild_pack(s)
                    st = check_claim(Claim(text=c["text"], cite=c["cite"], quote=c["quote"]), pack)
                    status, reason = st.status, st.reason
                else:
                    status, reason = c["status"], c["reason"]
                per_variant[s["bench"]["variant"]][0] += status == "grounded"
                per_variant[s["bench"]["variant"]][1] += 1
                if status != "grounded":
                    reasons[reason.split("'")[0].split('"')[0].strip() or "other"] += 1
    kinds = sorted({r["kind"] for r in g}, key=lambda k: (k in ("original", "case_and_spacing", "curly_quotes_punct"), k))
    det = {k: np.mean([r["got"] == r["expect"] for r in g if r["kind"] == k]) for k in kinds}
    ent_t = defaultdict(Counter)
    for r in ent:
        grp = "checker: grounded" if r["status"] == "grounded" else "checker: struck (drift)"
        ent_t[grp][r["judge"]] += 1
    R["grounding"] = {"perturbation_accuracy": det, "n_perturbations": len(g),
                      "struck_reasons": dict(reasons.most_common()),
                      "premise_valid_rate": {v: a / b for v, (a, b) in per_variant.items() if b},
                      "entailment_audit": {k: dict(v) for k, v in ent_t.items()}}
    if not g:
        return
    fig, axes = plt.subplots(1, 3, figsize=(14, 3.9), gridspec_kw={"width_ratios": [1.2, 0.8, 1.1]})
    ax = axes[0]
    nice = {k: k.replace("_", " ") for k in kinds}
    cols = [GREEN if k in ("original", "case_and_spacing", "curly_quotes_punct") else BLUE for k in kinds]
    ax.barh(range(len(kinds)), [det[k] * 100 for k in kinds], color=cols, height=0.6)
    for i, k in enumerate(kinds):
        ax.text(det[k] * 100 + 1, i, f"{det[k] * 100:.1f}%", va="center", fontsize=8.5)
    ax.set_yticks(range(len(kinds)), [nice[k] for k in kinds])
    ax.set_xlim(0, 112)
    ax.set_xlabel("% handled correctly (blue: must strike, green: must pass)")
    ax.set_title("a. Citation checker vs perturbations", loc="left")
    ax = axes[1]
    rs = [r for r, _ in reasons.most_common(5)]
    ax.barh(range(len(rs)), [reasons[r] for r in rs], color=NEUTRAL, height=0.6)
    short = {"premise says something the cited sentence does not": "premise drifts from\nthe cited sentence",
             "quote is not in the cited sentence": "quote not in\nthe sentence", "quote missing or too short to verify": "quote missing\nor too short",
             "cited": "citation does\nnot exist", "no citation": "no citation"}
    ax.set_yticks(range(len(rs)), [short.get(r, r[:20]) for r in rs])
    ax.invert_yaxis()
    ax.set_xlabel("Premises struck (all nights)")
    ax.set_title("b. Why real premises fail", loc="left")
    ax = axes[2]
    labs = ["supported", "partial", "unsupported"]
    colors = [GREEN, YELLOW, RED]
    grps = [k for k in ("checker: grounded", "checker: struck (drift)") if k in ent_t]
    for i, grp in enumerate(grps):
        tot = sum(ent_t[grp][l] for l in labs) or 1
        left = 0
        for l, c in zip(labs, colors):
            w = ent_t[grp][l] / tot * 100
            ax.barh(i, w, left=left, color=c, height=0.55, edgecolor=SURF, linewidth=2, label=l if i == 0 else None)
            if w > 7:
                ax.text(left + w / 2, i, f"{w:.0f}%", ha="center", va="center", fontsize=8.5, color=SURF if c != YELLOW else INK)
            left += w
    ax.set_yticks(range(len(grps)), [f"{g_} (n={sum(ent_t[g_].values())})" for g_ in grps])
    ax.set_xlim(0, 100)
    ax.set_xlabel("Independent judge's label (%)")
    ax.legend(ncol=3, fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.22))
    ax.set_title("c. Is a 'grounded' premise really supported?", loc="left")
    fig.suptitle("Fig. 7  Grounding: the deterministic citation check", x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, "fig7_grounding")


def novelty(R):
    rows = jload(PROBES / "novelty.json")
    if not rows:
        return
    pos = [r for r in rows if r["label"] == "published"]
    neg = [r for r in rows if r["label"] == "novel"]

    def pr(pred):
        tp = sum(pred(r) for r in pos)
        fp = sum(pred(r) for r in neg)
        return {"precision": tp / (tp + fp) if tp + fp else math.nan, "recall": tp / len(pos), "fp_rate": fp / len(neg)}

    res = {
        "n_restated": len(pos), "n_mutated": len(neg),
        "retrieval_hit@1": np.mean([r["retrieval_rank"] == 1 for r in rows]),
        "retrieval_hit@3": np.mean([r["retrieval_rank"] <= 3 for r in rows]),
        "kill (already_published + verified quote)": pr(lambda r: r["killed"]),
        "flag (already_published or partially)": pr(lambda r: r["verdict"] in ("already_published", "partially")),
        "already_published verdict (no quote gate)": pr(lambda r: r["verdict"] == "already_published"),
        "oracle retrieval, already_published": pr(lambda r: r["oracle_verdict"] == "already_published"),
    }
    R["novelty"] = res
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.5), gridspec_kw={"width_ratios": [1.3, 1]})
    ax = axes[0]
    verdicts = ["already_published", "partially", "novel"]
    cols = [RED, YELLOW, GREEN]
    for i, (grp, lab) in enumerate([(pos, "Restated published idea"), (neg, "Mutated (new mechanism)")]):
        left = 0
        for v, c in zip(verdicts, cols):
            w = np.mean([r["verdict"] == v for r in grp]) * 100
            ax.barh(i, w, left=left, color=c, height=0.55, edgecolor=SURF, linewidth=2, label=v.replace("_", " ") if i == 0 else None)
            if w > 7:
                ax.text(left + w / 2, i, f"{w:.0f}%", ha="center", va="center", fontsize=9, color=SURF if c != YELLOW else INK)
            left += w
    ax.set_yticks([0, 1], [f"Restated (n={len(pos)})", f"Mutated (n={len(neg)})"])
    ax.set_xlim(0, 100)
    ax.set_xlabel("'Already done?' verdict (%)")
    ax.legend(ncol=3, fontsize=8.5, loc="upper center", bbox_to_anchor=(0.5, -0.22))
    ax.set_title("a. Verdicts by ground truth", loc="left")
    ax = axes[1]
    names = ["kill (already_published + verified quote)", "already_published verdict (no quote gate)", "flag (already_published or partially)"]
    short = ["Kill\n(verified quote)", "already_published\n(no gate)", "Flag\n(published or partial)"]
    x = np.arange(len(names))
    ax.bar(x - 0.18, [res[n]["precision"] * 100 for n in names], 0.34, color=BLUE, label="precision")
    ax.bar(x + 0.18, [res[n]["recall"] * 100 for n in names], 0.34, color=AQUA, label="recall")
    for i, n in enumerate(names):
        ax.text(i - 0.18, res[n]["precision"] * 100 + 1.5, f"{res[n]['precision'] * 100:.0f}", ha="center", fontsize=8.5)
        ax.text(i + 0.18, res[n]["recall"] * 100 + 1.5, f"{res[n]['recall'] * 100:.0f}", ha="center", fontsize=8.5)
    ax.set_xticks(x, short, fontsize=8.5)
    ax.set_ylim(0, 112)
    ax.set_ylabel("%")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2, fontsize=8.5)
    ax.set_title("b. Precision and recall of each decision", loc="left")
    fig.suptitle(f"Fig. 8  'Already done?' check (retrieval hit@1 {res['retrieval_hit@1'] * 100:.0f}%, hit@3 {res['retrieval_hit@3'] * 100:.0f}%)",
                 x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, "fig8_novelty")


def roc(pos, neg):
    thr = sorted(set(pos + neg), reverse=True)
    pts = [(0.0, 0.0)] + [(np.mean([x >= t for x in neg]), np.mean([x >= t for x in pos])) for t in thr] + [(1.0, 1.0)]
    fpr, tpr = zip(*pts)
    return np.array(fpr), np.array(tpr), float(np.trapezoid(tpr, fpr))


def dedupe(R):
    rows = jload(PROBES / "dedupe.json")
    if not rows:
        return
    res = {}
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.6))
    kinds = ["paraphrase", "different_mechanism", "other_pipeline_hypothesis"]
    kcol = {"paraphrase": BLUE, "different_mechanism": ORANGE, "other_pipeline_hypothesis": NEUTRAL}
    ax = axes[0]
    embs = [("hash_sim", "hash (default)", 0.72), ("bge_sim", "bge-small (fastembed)", 0.92)]
    for j, (k, name, thr) in enumerate(embs):
        if k not in rows[0]:
            continue
        for i, kind in enumerate(kinds):
            xs = [r[k] for r in rows if r["kind"] == kind]
            y = j * 4 + i
            ax.scatter(xs, y + RNG.uniform(-0.25, 0.25, len(xs)), s=10, color=kcol[kind], alpha=0.6, edgecolors="none",
                       label=kind.replace("_", " ") if j == 0 else None)
        ax.plot([thr, thr], [j * 4 - 0.5, j * 4 + 2.5], color=INK, lw=1.5)
        ax.text(thr, j * 4 + 2.7, f"threshold {thr}", ha="center", fontsize=8)
        pos = [r[k] for r in rows if r["dup"]]
        neg = [r[k] for r in rows if not r["dup"]]
        hard = [r[k] for r in rows if r["kind"] == "different_mechanism"]
        fpr, tpr, auc = roc(pos, neg)
        _, _, auc_h = roc(pos, hard)
        res[name] = {"auc": auc, "auc_vs_different_mechanism": auc_h, "threshold": thr,
                     "recall_at_threshold": float(np.mean([x >= thr for x in pos])),
                     "fpr_at_threshold": float(np.mean([x >= thr for x in neg])),
                     "fpr_hard_at_threshold": float(np.mean([x >= thr for x in hard]))}
        axes[1].plot(fpr, tpr, color=[BLUE, VIOLET][j], label=f"{name}: AUC {auc:.2f} (hard negatives {auc_h:.2f})")
    ax.set_yticks([1, 5], ["hash", "bge-small"])
    ax.set_xlabel("Cosine similarity to the original hypothesis")
    ax.legend(fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=3)
    ax.set_title("a. Similarity by pair type", loc="left")
    ax = axes[1]
    ax.plot([0, 1], [0, 1], color=GRID, lw=1)
    ax.set_xlabel("False positive rate")
    ax.set_ylabel("True positive rate (paraphrase caught)")
    ax.legend(fontsize=8, loc="lower right")
    ax.set_title("b. Duplicate detection ROC", loc="left")
    fig.suptitle("Fig. 9  Proximity dedupe: paraphrases vs genuinely different ideas", x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, "fig9_dedupe")
    res["n_pairs"] = Counter(r["kind"] for r in rows)
    R["dedupe"] = res


def cost(runs, R):
    full = [s for s in runs if s["bench"]["variant"] == "full"]
    if not full:
        return
    usd = defaultdict(list)
    lat = defaultdict(list)
    tok = defaultdict(lambda: [0, 0])
    for s in full:
        d = Path("bench/out/runs") / s["bench"]["topic"] / "full" / f"s{s['bench']['seed']}"
        per = defaultdict(float)
        for e in llm_calls(d):
            st = stage(e["step"])
            per[st] += (e["in_tokens"] * 0.10 + e["out_tokens"] * 0.50) / 1e6
            lat[st].append(e["ms"] / 1000)
            tok[st][0] += e["in_tokens"]
            tok[st][1] += e["out_tokens"]
        for k, v in per.items():
            usd[k].append(v)
    order = sorted(usd, key=lambda k: -np.mean(usd[k]))
    walls = [s["bench"]["wall_s"] for s in full]
    R["cost"] = {
        "usd_per_night_full": boot_ci([s["cost"]["metered_usd"] for s in full]),
        "inr_per_night_full": float(np.mean([s["cost"]["metered_inr"] for s in full])),
        "wall_s_full": boot_ci(walls), "calls_full": float(np.mean([s["cost"]["calls"] for s in full])),
        "tokens_full": [float(np.mean([s["cost"]["input_tokens"] for s in full])), float(np.mean([s["cost"]["output_tokens"] for s in full]))],
        "stage_usd": {k: float(np.mean(usd[k])) for k in order},
        "stage_latency_p50_s": {k: float(np.median(lat[k])) for k in order},
        "stage_latency_p90_s": {k: float(np.percentile(lat[k], 90)) for k in order},
    }
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.6))
    ax = axes[0]
    m = [np.mean(usd[k]) * 100 for k in order]
    ax.barh(range(len(order)), m, color=BLUE, height=0.6)
    for i, v in enumerate(m):
        ax.text(v + 0.03, i, f"{v:.2f}¢", va="center", fontsize=8.5)
    ax.set_yticks(range(len(order)), order)
    ax.invert_yaxis()
    ax.set_xlabel("US cents per night (mean over full nights)")
    ax.set_title(f"a. Spend by stage (total {R['cost']['usd_per_night_full'][0] * 100:.1f}¢ ≈ ₹{R['cost']['inr_per_night_full']:.2f})", loc="left")
    ax = axes[1]
    data = [lat[k] for k in order]
    bp = ax.boxplot(data, orientation="horizontal", widths=0.5, patch_artist=True, showfliers=False,
                    medianprops={"color": INK, "lw": 1.5}, boxprops={"facecolor": "#cfe2f8", "edgecolor": BLUE},
                    whiskerprops={"color": BLUE}, capprops={"color": BLUE})
    ax.set_yticks(range(1, len(order) + 1), order)
    ax.invert_yaxis()
    ax.set_xlabel("Seconds per call incl. queueing (whiskers 1.5×IQR, outliers hidden)")
    ax.set_title(f"b. Call latency (night wall-clock median {np.median(walls):.0f} s)", loc="left")
    fig.suptitle("Fig. 10  Cost and latency of one night (Claude Haiku 5.5, effort low)", x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, "fig10_cost")


def judges(R):
    pw = jl(JUDGE / "pairwise.jsonl")
    cross = jl(JUDGE / "cross.jsonl") or jl(JUDGE / "second.jsonl")
    if not pw:
        return
    first = np.mean([r["first_won"] for r in pw])
    both = defaultdict(list)
    for r in pw:
        both[(r["topic"], r["seed"], frozenset((r["first"], r["second"])))].append(r["winner"])
    cons = [ws[0] == ws[1] for ws in both.values() if len(ws) == 2]
    agree = []
    son = {r["id"]: r["winner"] for r in pw}
    for r in cross:
        if r["id"] in son:
            agree.append(son[r["id"]] == r["winner"])
    kappa = None
    if agree:
        # Cohen's kappa on "did `full` win"
        a = [son[r["id"]] == "full" for r in cross if r["id"] in son]
        b = [r["winner"] == "full" for r in cross if r["id"] in son]
        po = np.mean([x == y for x, y in zip(a, b)])
        pe = np.mean(a) * np.mean(b) + (1 - np.mean(a)) * (1 - np.mean(b))
        kappa = (po - pe) / (1 - pe) if pe < 1 else math.nan
    cross_wr = defaultdict(list)
    for r in cross:
        other = r["second"] if r["first"] == "full" else r["first"]
        cross_wr[other].append(r["winner"] == other)
    R["judges"] = {"sonnet_first_position_win_rate": float(first), "sonnet_order_consistency": float(np.mean(cons)) if cons else None,
                   "n_swapped_pairs": len(cons), "second_judge_agreement": float(np.mean(agree)) if agree else None,
                   "second_judge_kappa": kappa, "n_second": len(agree),
                   "second_judge_models": dict(Counter(r["judge"] for r in cross)),
                   "second_judge_win_rate_vs_full": {k: float(np.mean(v)) for k, v in cross_wr.items()}}


def health(run_dir: Path) -> dict:
    calls = bad = 0
    for line in (run_dir / "trace.jsonl").read_text().splitlines():
        e = json.loads(line)
        if e["kind"] == "llm.call":
            calls += 1
        elif e["kind"] == "llm.bad_json":
            bad += 1
    return {"calls": calls, "bad_json": bad}


def scaling_and_fix(runs, R):
    rub = jl(JUDGE / "rubric.jsonl")
    pw = jl(JUDGE / "pairwise.jsonl")
    by = runs_by_variant(runs)
    # ---- test-time compute: rounds 1..6 (seeds 1-2, so compare against `full` seeds 1-2)
    pts = []
    for v, rounds in (("full_r1", 1), ("full_r2", 2), ("full", 3), ("full_r4", 4), ("full_r6", 6)):
        rs = [s for s in by.get(v, []) if s["bench"]["seed"] <= 2]
        if not rs:
            continue
        keys = {(s["bench"]["topic"], s["bench"]["seed"]) for s in rs}
        top1 = [r["overall"] for r in rub if r["variant"] == v and r["rank"] == 1 and (r["topic"], r["seed"]) in keys]
        top3 = [r["overall"] for r in rub if r["variant"] == v and r["rank"] and r["rank"] <= 3 and (r["topic"], r["seed"]) in keys]
        pts.append({"variant": v, "rounds": rounds, "nights": len(rs), "usd": float(np.mean([s["cost"]["metered_usd"] for s in rs])),
                    "calls": float(np.mean([s["cost"]["calls"] for s in rs])), "hyps": float(np.mean([len(s["hypotheses"]) for s in rs])),
                    "top1": boot_ci(top1), "top3": boot_ci(top3)})
    def pair_rate(a, b):
        rows = [r for r in pw if {r["first"], r["second"]} == {a, b}]
        return (boot_ci([r["winner"] == b for r in rows]), len(rows)) if rows else (None, 0)
    R["scaling"] = {"points": pts, "r6_vs_r1": pair_rate("full_r1", "full_r6"), "r3_vs_r1": pair_rate("full_r1", "full")}
    # ---- before/after the fixes
    fx = {}
    for v in ("full", "full_v2"):
        rs = by.get(v, [])
        if not rs:
            continue
        rv = Counter()
        for s in rs:
            for h in s["hypotheses"]:
                if h["status"] == "active" or h["reviews"]:
                    rv[len(h["reviews"])] += 1
        hs = [health(Path("bench/out/runs") / s["bench"]["topic"] / v / f"s{s['bench']['seed']}") for s in rs]
        kt = sum(1 for s in rs for h in s["hypotheses"] if h.get("killtest")) / max(1, sum(min(3, len(s["leaderboard"])) for s in rs))
        fx[v] = {"nights": len(rs), "crashed": 0, "full_review_rate": rv[3] / max(1, sum(rv.values())),
                 "review_counts": dict(rv), "bad_json_rate": sum(h["bad_json"] for h in hs) / max(1, sum(h["calls"] for h in hs)),
                 "killtest_coverage": kt, "usd": float(np.mean([s["cost"]["metered_usd"] for s in rs])),
                 "wall_s": float(np.mean([s["bench"]["wall_s"] for s in rs])),
                 "overall_top3": boot_ci([r["overall"] for r in rub if r["variant"] == v and r["rank"] and r["rank"] <= 3])}
    fx["v2_win_rate_vs_v1"] = pair_rate("full", "full_v2")
    fx["v2_win_rate_vs_single_call"] = pair_rate("single_call", "full_v2")
    R["fix"] = fx
    if "full" in fx and "full_v2" in fx:
        fig, ax = plt.subplots(figsize=(8, 3.2))
        mets = [("full_review_rate", "Hypotheses with all 3 critic reviews"), ("killtest_coverage", "Top-3 with a kill-test"),
                ("bad_json_rate", "Calls needing a JSON repair")]
        y = np.arange(len(mets))
        for j, (v, col, lab) in enumerate((("full", NEUTRAL, "before (v1 caps)"), ("full_v2", BLUE, "after (v2 caps)"))):
            vals = [fx[v][m] * 100 for m, _ in mets]
            ax.barh(y + (j - 0.5) * 0.36, vals, 0.34, color=col, label=lab)
            for i, x in enumerate(vals):
                ax.text(x + 1, y[i] + (j - 0.5) * 0.36, f"{x:.1f}%", va="center", fontsize=8.5)
        ax.set_yticks(y, [l for _, l in mets])
        ax.invert_yaxis()
        ax.set_xlim(0, 112)
        ax.set_xlabel("% (18 full nights each, same topics and seeds)")
        ax.legend(loc="lower right", fontsize=8.5)
        ax.set_title("Fig. 12  Before and after the fixes this benchmark found", loc="left")
        save(fig, "fig12_fix")
    if not pts:
        return
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.6))
    ax = axes[0]
    xs = [p["rounds"] for p in pts]
    for key_, col, lab in (("top1", BLUE, "#1 hypothesis"), ("top3", AQUA, "top-3 mean")):
        m = [p[key_][0] for p in pts]
        lo = [p[key_][1] for p in pts]
        hi = [p[key_][2] for p in pts]
        ax.fill_between(xs, lo, hi, color=col, alpha=0.15, lw=0)
        ax.plot(xs, m, color=col, marker="o", ms=6, label=lab)
    ax.set_xlabel("Rounds of generate/evolve → reflect → tournament")
    ax.set_ylabel("Judge 'overall' (1–10)")
    ax.legend(loc="lower right")
    ax.set_title("a. Quality vs rounds", loc="left")
    ax = axes[1]
    ax.plot(xs, [p["usd"] * 100 for p in pts], color=BLUE, marker="o", ms=6)
    for p in pts:
        ax.annotate(f"{p['calls']:.0f} calls", (p["rounds"], p["usd"] * 100), xytext=(6, -10), textcoords="offset points", fontsize=8.5)
    ax.set_xlabel("Rounds")
    ax.set_ylabel("US cents per night")
    ax.set_title("b. Cost vs rounds", loc="left")
    fig.suptitle("Fig. 11  Test-time compute: more rounds, same model (seeds 1–2)", x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, "fig11_scaling")


def spend(R):
    led = jl(LEDGER)
    runs = load_runs()
    pipe = sum(s["cost"]["metered_usd"] for s in runs)
    by = defaultdict(float)
    for r in led:
        by[r["purpose"]] += r["usd"]
    R["spend_usd"] = {"pipeline_nights": pipe, **dict(by), "total": pipe + sum(by.values())}


def main():
    runs = load_runs()
    R = {"n_nights": len(runs), "variants": VARIANTS, "topics": [t["slug"] for t in TOPICS]}
    for fn in (ablation, by_topic, elo_section, critics, grounding, cost):
        fn(runs, R)
    scaling_and_fix(runs, R)
    novelty(R)
    dedupe(R)
    judges(R)
    spend(R)
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "results.json").write_text(json.dumps(R, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)))
    print(json.dumps({k: R[k] for k in ("n_nights", "spend_usd")}, indent=1, default=str))


if __name__ == "__main__":
    main()
