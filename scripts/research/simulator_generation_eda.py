"""docs/simulator_generation.md §8(생성 데이터 EDA, #302 · #330) 표를 다시 만든다. 시스템 팀 must_not_read.

생성 라벨(Persona)로 나누므로 결과는 저장소에 두지 않는다 — 출력 경로가 저장소 안이면 거부한다.
보정 seed 42 세계만 받는다(세계 meta.json 의 seed 와 대조, 확인 seed 47~51 은 거부).

재현 순서 (저장소 루트, $W · $T · $OUT 은 저장소 밖 경로):
  1. 세계 생성
     PYTHONPATH=. python scripts/research/run_world.py --seed 42 --customers 13000 \
         --out $W --profile reference --days 315 --assign-day 180
  2. §8.2 · §8.3 · §8.4 · §8.5(F4 · F6 · F9 · F11 · F12 밖의 행) · Persona 분해 값
     PYTHONPATH=. python scripts/research/simulator_generation_eda.py eda $W $OUT/eda.json
  3. Day 0~179 로 자른 세계 — 자르는 규칙은 cut() 주석
     PYTHONPATH=. python scripts/research/simulator_generation_eda.py cut $W $T
  4. realism F4 · F6 · F9 · F11 · F12 — (a) 315일 전체, (b) 자른 세계. **`--exchange` 를 빼면 F11 이 교환 묶음
     없는 대체 정의로 계산돼 값이 달라진다** — 두 실행 모두 넣는다.
     (a) python scripts/research/realism_check.py --events $W/raw/main --exchange $W/raw/simulator_exchange \
             --assignments $W/assignments.json --out-json $OUT/rc_full.json
     (b) python scripts/research/realism_check.py --events $T/main --exchange $T/ex \
             --assignments $W/assignments.json --out-json $OUT/rc_cut.json
     F4 · F6 · F9 는 (b), F11 · F12 는 추적 기간이 필요해 (a) 로 판정하고 F11 의 (b) 는 참고로만 쓴다(§8.5 표 머리).

정의 (§8 과 같다):
  - 구간 Day 0~179(배정 전), 대상 Day 180 전 가입 고객.
  - 월 주문 수 = 고객별 (주문 수 ÷ 가입 뒤 개월), 1개월 = 30.4375일. `freq_buyers` 는 산 고객만.
  - Day 179 상태 = 그때까지 산 고객의 마지막 구매 뒤 경과일 <28 Active · 28~41 At Risk · ≥42 Churn(data_spec).
  - 라벨 이탈률 = T0 − 60일 전에 가입하고 T0 전에 산 고객 중 [T0, T0+42) 무구매. `label14` 는 T0 기준 마지막
    구매가 14일 이상 전인 고객만.
  - 구매 간격 분위수 = Persona 안 모든 연속 주문 간격을 모아서 낸다.
  - 세션 분모 = 세션 전체(`session_start` + `return_visit` 으로 열린 세션).
  - CS = 1,000 고객 · 일당(가입일부터 Day 179 까지). CS 는 세션 밖 사건이라 세션이 아닌 고객 · 일로 나눈다.
  - 가드레일 모집단 ① = `guardrails.py` 와 같은 [T0−42, T0)(T0 = Day 138) 안에 산 고객, 이탈 = [T0, T0+42) 에
    구매 없음. **이벤트 로그로 잰 대용값이다** — 공식 SIM-005 는 T0 팔(무처치) 잠재결과로 잰다. 가입 60일 이상으로
    좁힌 값도 함께 낸다.
  - 구매 간격 = 4회 이상 산 고객의 평균 간격(30일 절단 · 절단 없음), 그 중앙값.
"""

import datetime as dt
import json
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from realism_check import _read_part  # noqa: E402 — 저장 형식(parquet · jsonl.gz · jsonl)을 realism 과 같게 읽는다

from src.simulator._internal import genconfig, persona  # noqa: E402

SEED, ASSIGN, T0 = 42, 180, 138
START = dt.date(2025, 1, 1)
CUT = (START + dt.timedelta(days=ASSIGN)).isoformat()
REPO = Path(__file__).resolve().parents[2]


def day(text: str) -> int:
    return (dt.date.fromisoformat(text[:10]) - START).days


def check_world(world: Path) -> None:
    seed = json.loads((world / "meta.json").read_text(encoding="utf-8")).get("seed")
    if seed != SEED:
        sys.exit(f"거부: 세계 seed {seed} — 보정 seed {SEED} 세계만 받는다(확인 seed 47~51 은 GATE 1 실측용)")


def outside_repo(path: Path) -> Path:
    path = path.resolve()
    if path == REPO or REPO in path.parents:
        sys.exit(f"거부: {path} 는 저장소 안이다 — 생성 라벨로 나눈 결과라 저장소 밖에 쓴다")
    return path


def jsonl(path: Path):
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def cut(world: Path, out: Path) -> None:
    """Day 0~179 만 남긴 세계. 이벤트는 파트 폴더 날짜(date=YYYY-MM-DD) < Day 180, customers 는 가입일 < Day 180,
    orders 는 ordered_at < Day 180, order_items 는 남은 주문의 order_id 만."""
    if out.exists():
        sys.exit(f"거부: {out} 가 이미 있다")
    (out / "main" / "events").mkdir(parents=True)
    for d in sorted((world / "raw" / "main" / "events").glob("date=*")):
        if d.name[5:15] < CUT:
            shutil.copytree(d, out / "main" / "events" / d.name)
    src, ex = world / "raw" / "simulator_exchange", out / "ex"
    ex.mkdir()
    keep = {"customers": lambda r: r["signup_date"][:10] < CUT, "orders": lambda r: r["ordered_at"][:10] < CUT}
    oids = set()
    for name in ("customers", "orders"):
        with (ex / f"{name}.jsonl").open("w", encoding="utf-8") as fh:
            for r in jsonl(src / f"{name}.jsonl"):
                if keep[name](r):
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
                    if name == "orders":
                        oids.add(r["order_id"])
    with (ex / "order_items.jsonl").open("w", encoding="utf-8") as fh:
        for r in jsonl(src / "order_items.jsonl"):
            if r["order_id"] in oids:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def eda(world: Path, out_path: Path) -> None:
    cfg = genconfig.load()
    ex = world / "raw" / "simulator_exchange"
    cust = list(jsonl(ex / "customers.jsonl"))
    pid = {c["customer_id"]: persona.generate(SEED, c["customer_id"], cfg)[0] for c in cust}
    signup = {c["customer_id"]: day(c["signup_date"]) for c in cust}
    ids = {c for c in pid if signup[c] < ASSIGN}

    days, amounts = defaultdict(list), defaultdict(list)
    for o in jsonl(ex / "orders.jsonl"):
        if day(o["ordered_at"]) < ASSIGN:
            days[o["customer_id"]].append(day(o["ordered_at"]))
            amounts[o["customer_id"]].append(o["order_amount"])

    sess, opener = defaultdict(set), Counter()
    cnt, cart_s, buy_s = defaultdict(Counter), defaultdict(set), defaultdict(set)
    for f in sorted((world / "raw" / "main" / "events").glob("date=*/part-*")):
        if f.parent.name[5:15] >= CUT:
            continue
        df = _read_part(f)
        for c, t, s in zip(df["customer_id"], df["event_type"], df["session_id"]):
            if c not in ids:
                continue
            p = pid[c]
            s = s if isinstance(s, str) else None  # 읽기 형식에 따라 빈 값이 None 또는 NaN 이다
            if s:
                sess[p].add(s)
            if t in ("session_start", "return_visit"):
                opener[(p, t)] += 1
            cnt[p][t] += 1
            if t == "add_to_cart":
                cart_s[p].add(s)
            if t == "purchase":
                buy_s[p].add(s)

    def freq(c):
        return len(days[c]) / ((ASSIGN - max(signup[c], 0)) / 30.4375)

    def churn(cs):
        return float(np.mean([not any(T0 <= d < T0 + 42 for d in days[c]) for c in cs])) if cs else None

    def label_pop(cs):
        lab = [c for c in cs if days[c] and signup[c] <= T0 - 60 and min(days[c]) < T0]
        l14 = [c for c in lab if T0 - max(d for d in days[c] if d < T0) >= 14]
        return dict(label=churn(lab), n_label=len(lab), label14=churn(l14), n_label14=len(l14))

    revenue = {c: sum(amounts[c]) for c in ids}
    total = sum(revenue.values())
    out = {}
    for p in sorted(set(pid[c] for c in ids)):
        cs = [c for c in ids if pid[c] == p]
        buyers = [c for c in cs if days[c]]
        gaps = np.concatenate([np.diff(sorted(days[c])) for c in buyers if len(days[c]) > 1])
        recency = np.array([ASSIGN - 1 - max(days[c]) for c in buyers])
        out[p] = dict(
            n=len(cs), no_buy=1 - len(buyers) / len(cs),
            freq=float(np.mean([freq(c) for c in cs])), freq_buyers=float(np.mean([freq(c) for c in buyers])),
            aov_median=float(np.median([a for c in cs for a in amounts[c]])),
            gap_p50_p75_p90=np.percentile(gaps, [50, 75, 90]).tolist(), gap_ge42=float((gaps >= 42).mean()),
            status_active_atrisk_churn=[float((recency < 28).mean()), float(((recency >= 28) & (recency < 42)).mean()),
                                        float((recency >= 42).mean())],
            revenue_share=sum(revenue[c] for c in cs) / total,
            repeat2=float(np.mean([len(days[c]) >= 2 for c in buyers])),
            **label_pop(cs),
        )
    for p in sorted(sess):
        n = len(sess[p])
        ss, rv = opener[(p, "session_start")], opener[(p, "return_visit")]
        cust_days = sum(ASSIGN - max(signup[c], 0) for c in ids if pid[c] == p)
        out[p].update(
            sessions=n, rv_share=rv / (ss + rv),
            search=cnt[p]["search"] / n, views=cnt[p]["product_view"] / n,
            purchase=cnt[p]["purchase"] / n,
            cart_abandon=len(cart_s[p] - buy_s[p]) / len(cart_s[p]),
            review_per_purchase=cnt[p]["review"] / cnt[p]["purchase"],
            cs_per_1000_cust_days=cnt[p]["cs_contact"] / cust_days * 1000,
        )

    act = [c for c in ids if any(T0 - 42 <= d < T0 for d in days[c])]  # guardrails.py ① 와 같은 42일 창
    act60 = [c for c in act if signup[c] <= T0 - 60]
    gaps = [np.diff(sorted(days[c])) for c in ids if len(days[c]) >= 4]
    share = Counter(pid[c] for c in ids)
    every = [a for c in ids for a in amounts[c]]
    out["_pop"] = dict(
        n_ids=len(ids), **label_pop(ids),
        freq_buyers=float(np.mean([freq(c) for c in ids if days[c]])), freq_all=float(np.mean([freq(c) for c in ids])),
        aov_mean=float(np.mean(every)), aov_median=float(np.median(every)),
        guard_active42=churn(act), n_act=len(act),
        guard_active42_tenure60=churn(act60), n_act60=len(act60),
        gap_median=float(np.median([g.mean() for g in gaps])),
        gap30_median=float(np.median([np.minimum(g, 30).mean() for g in gaps])),
        share={k: v / len(ids) for k, v in sorted(share.items())},
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in ("eda", "cut"):
        sys.exit("사용: simulator_generation_eda.py eda <세계> <출력.json> | cut <세계> <자른 세계 디렉터리>")
    world = Path(sys.argv[2])
    check_world(world)
    (eda if sys.argv[1] == "eda" else cut)(world, outside_repo(Path(sys.argv[3])))
