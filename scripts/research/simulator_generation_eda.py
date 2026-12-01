"""docs/simulator_generation.md §8(생성 데이터 EDA, #302 · #330) 표를 다시 만든다. 시스템 팀 must_not_read.

생성 라벨(Persona)로 나누므로 결과는 저장소에 두지 않는다 — 출력 JSON 은 작업 폴더에만 쓴다.

재현 순서 (저장소 루트, seed 42 보정 세계):
  1. 세계 생성
     PYTHONPATH=. python scripts/research/run_world.py --seed 42 --customers 13000 \
         --out $W --profile reference --days 315 --assign-day 180
  2. 이 스크립트 — §8.2 · §8.3 · §8.4 · §8.5(F4 · F6 · F9 · F11 · F12 밖의 행) · Persona 분해 값
     PYTHONPATH=. python scripts/research/simulator_generation_eda.py $W out.json
  3. realism F4 · F6 · F9 · F11 · F12 — `scripts/research/realism_check.py` 를
     (a) 315일 전체 세계, (b) Day 0~179 로 자른 세계(이벤트 · 교환 파일 모두 Day 180 전만 남김)에 돌린다.
     F11 · F12 는 추적 기간이 필요해 (a) 로 판정하고 (b) 는 참고로만 쓴다(§8.5 표 머리).

정의 (§8 과 같다):
  - 구간 Day 0~179(배정 전), 대상 Day 180 전 가입 고객.
  - 월 주문 수 = 고객별 (주문 수 ÷ 가입 뒤 개월), 1개월 = 30.4375일. `freq_buyers` 는 산 고객만.
  - Day 179 상태 = 그때까지 산 고객의 마지막 구매 뒤 경과일 <28 Active · 28~41 At Risk · ≥42 Churn(data_spec).
  - 라벨 이탈률 = T0 − 60일 전에 가입하고 T0 전에 산 고객 중 [T0, T0+42) 무구매. `label14` 는 T0 기준 마지막
    구매가 14일 이상 전인 고객만.
  - 구매 간격 분위수 = Persona 안 모든 연속 주문 간격을 모아서 낸다.
  - 세션 분모 = 세션 전체(`session_start` + `return_visit` 으로 열린 세션).
  - CS = 1,000 고객 · 일당(가입일부터 Day 179 까지).
  - 가드레일 모집단 ① = T0(Day 138) 기준 최근 42일 안에 마지막으로 산 고객(realism_check 의 active42 와 같은
    [T0-41, T0)), 이탈 = [T0, T0+42) 에 구매 없음(DR-194). 가입 60일 이상으로 좁힌 값도 함께 낸다.
  - 구매 간격 = 4회 이상 산 고객의 평균 간격(30일 절단 · 절단 없음), 그 중앙값.
"""

import datetime as dt
import glob
import gzip
import json
import sys
from collections import Counter, defaultdict

import numpy as np

from src.simulator._internal import genconfig, persona

SEED, ASSIGN, T0 = 42, 180, 138
START = dt.date(2025, 1, 1)
CUT = (START + dt.timedelta(days=ASSIGN)).isoformat()


def day(text: str) -> int:
    return (dt.date.fromisoformat(text[:10]) - START).days


def main(world: str, out_path: str) -> None:
    cfg = genconfig.load()
    cust = [json.loads(line) for line in open(f"{world}/raw/simulator_exchange/customers.jsonl")]
    pid = {c["customer_id"]: persona.generate(SEED, c["customer_id"], cfg)[0] for c in cust}
    signup = {c["customer_id"]: day(c["signup_date"]) for c in cust}
    ids = {c for c in pid if signup[c] < ASSIGN}

    days, amounts = defaultdict(list), defaultdict(list)
    for line in open(f"{world}/raw/simulator_exchange/orders.jsonl"):
        o = json.loads(line)
        if day(o["ordered_at"]) < ASSIGN:
            days[o["customer_id"]].append(day(o["ordered_at"]))
            amounts[o["customer_id"]].append(o["order_amount"])

    sess, opener = defaultdict(set), Counter()
    cnt, cart_s, buy_s = defaultdict(Counter), defaultdict(set), defaultdict(set)
    for f in sorted(glob.glob(f"{world}/raw/main/events/date=*/part-*")):
        if f.split("date=")[1][:10] >= CUT:
            continue
        for line in gzip.open(f, "rt"):
            e = json.loads(line)
            c = e["customer_id"]
            if c not in ids:
                continue
            p, t, s = pid[c], e["event_type"], e.get("session_id")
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

    act = [c for c in ids if any(T0 - 41 <= d < T0 for d in days[c])]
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
    json.dump(out, open(out_path, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
