"""`scripts/research/realism_check.py` — 실현 로그 ↔ 외부 stylized fact F1~F17 계산기.

작은 합성 이벤트(측정 계약 형식)로 각 계산기가 정의대로 세는지 본다.
기준 띠(내부 `simulator_generation.md` §7.4)의 사본이 문서와 같은지도 대조한다 — 결과를 보고 띠를 옮기면 여기서 걸린다.
공개 `data_grounding.md` · `README.md` · `sources.json` `used_for` · 공개판 자유 문구에 가드레일 · 처치 효과 띠가
다시 들어오지 않는지도 본다(#338). 표기 변형(대시류 · `3.0` · `5%~20%` · 비율)은 정규화해 비교한다.
관측 통계 F1~F11 · F13 띠는 공개 유지라 막지 않는다(사용자 결정 2026-12-01).

numpy·pandas 가 없으면 계산기 검사는 skip 한다(사유: BLOCKED). skip 은 통과가 아니다. 문서 대조는 의존성 없이 돈다.
"""

from __future__ import annotations

import gzip
import importlib.util
import json
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "research" / "realism_check.py"

try:
    import numpy  # noqa: F401
    import pandas as pd

    _spec = importlib.util.spec_from_file_location("realism_check", SCRIPT)
    rc = importlib.util.module_from_spec(_spec)
    sys.modules["realism_check"] = rc  # dataclass 가 모듈을 찾는다
    _spec.loader.exec_module(rc)
    HAVE_DEPS = True
except ImportError:  # pragma: no cover - 의존성 없는 CI 잡
    HAVE_DEPS = False

KST = timezone(timedelta(hours=9))
DAY0 = datetime(2025, 1, 1, 10, 0, tzinfo=KST)


def ev(cid: int, day: float, etype: str, **kw) -> dict:
    ts = DAY0 + timedelta(days=day)
    row = {
        "event_id": f"00000000-0000-4000-8000-{abs(hash((cid, day, etype, str(kw)))) % 10**12:012d}",
        "customer_id": f"C{cid:08d}",
        "timestamp": ts.isoformat(timespec="milliseconds"),
        "event_type": etype,
        "simulator_version": "sim-test",
        "random_seed": 7,
    }
    row.update(kw)
    return row


def buy(cid: int, day: float, amount: int = 45000, n: list[int] | None = None, session: str | None = None, **kw) -> dict:
    n = n if n is not None else [0]
    n[0] += 1
    ts = DAY0 + timedelta(days=day)
    oid = f"O{ts:%Y%m%d}-{cid % 1000:03d}{int(day * 10) % 1000:03d}"
    return ev(cid, day, "purchase", order_id=oid, order_amount=amount,
              session_id=session or f"S-C{cid:08d}-{int(ts.timestamp() * 1000)}", **kw)


def ctx_of(rows: list[dict], **kw):
    return rc.build_context(rc.normalize_events(pd.DataFrame(rows)), **kw)


@unittest.skipUnless(HAVE_DEPS, "BLOCKED: numpy/pandas 미설치")
class TestJudge(unittest.TestCase):
    def test_band_and_borderline_are_twenty_percent_of_nearest_bound(self):
        self.assertEqual(rc.judge(7, 5, 10), "pass")
        self.assertEqual(rc.judge(5, 5, 10), "pass")
        self.assertEqual(rc.judge(4.0, 5, 10), "borderline")
        self.assertEqual(rc.judge(3.9, 5, 10), "fail")
        self.assertEqual(rc.judge(12.0, 5, 10), "borderline")
        self.assertEqual(rc.judge(12.1, 5, 10), "fail")
        self.assertEqual(rc.judge(None, 5, 10), "no_data")
        self.assertEqual(rc.judge(float("nan"), 5, 10), "no_data")

    def test_open_lower_bound(self):
        self.assertEqual(rc.judge_open_lower(1.2, 1.0), "pass")
        self.assertEqual(rc.judge_open_lower(1.0, 1.0), "borderline")
        self.assertEqual(rc.judge_open_lower(0.79, 1.0), "fail")
        self.assertEqual(rc.judge_open_lower(0.0, 0.0), "fail")
        self.assertEqual(rc.judge_open_lower(0.01, 0.0), "pass")

    def test_partial_measurement_is_never_a_pass(self):
        self.assertEqual(rc.worst(["pass", "no_data"]), "no_data")
        self.assertEqual(rc.worst(["pass", "borderline"]), "borderline")
        self.assertEqual(rc.worst(["borderline", "fail", "pass"]), "fail")
        self.assertEqual(rc.worst([]), "no_data")


# 기준 띠 문구(§7.4 표에 그대로 있어야 한다).
BAND_NEEDLES = {
    "F1": ["**5~10일**", "**9~15일**", "**12~20일**"], "F2": ["**0.45~0.70**"],
    "F3": ["**12~18일**", "**0.5~0.9**"], "F4": ["**2.0~3.2회**", "**38,000~55,000원**"],
    "F5": ["**0.5~1.5**"], "F6": ["**0.53~0.73**", "**0.33~0.50**"],
    "F7": ["**0.4~0.8**", "**0.5~0.8**"], "F8": ["**> 1**"], "F9": ["**50~75%**"],
    "F10": ["**0.50~0.65**"], "F11": ["**0.55~0.75**"], "F12": ["**15~25%**"],
    "F14": ["**3~6%p**"], "F16": ["**8~15%**", "±0.5%p"], "F17": ["**> 0**"],
}

# 공개 문서에 다시 들어오면 안 되는 가드레일 · 처치 효과 띠와 판정 문구(#338, 사용자 결정 2026-12-01).
# 관측 통계 F1~F11 · F13 띠와 경계 규칙(±20%)은 공개 유지라 넣지 않는다(#311 공개판에 실린다).
# 값은 `_normalize` 를 거친 표기로 적는다. 본문도 같은 정규화를 거쳐 비교하므로 표기만 바꾼 재유입도 걸린다.
PRIVATE_NEEDLES = {
    "생성 이탈률 가드레일(F12)": "15~25%",
    "ATE 가드레일(F14)": "3~6%",                 # %p 표기도 이 접두로 걸린다
    "쿠폰 사용률 가드레일(F15)": "5~20%",
    "쿠폰 사용률 PRD 원안": "25~40%",
    "Sleeping Dog 가드레일(F16)": "8~15%",
    "Persuadable 목표(F16)": "11~21%",
    "Persuadable PRD 원안": "20~30%",
    "항등식 허용폭(F16)": "±0.5%",
    "항등식 판정": "P~D",
    "통과 띠": "통과띠",
}
INTERNAL_ONLY_ROWS = {"F12", "F14", "F15", "F16"}
_DASHES = re.compile("[-‐‑‒–—−~〜～]")


def _normalize(text: str) -> str:
    """표기 변형을 한 형태로 모은다: 굵게 · 공백 제거, 대시류 → `~`, `3.0` → `3`, `5%~20%` → `5~20%`,
    0~1 비율 범위 `0.15~0.25` → `15~25%`. 예: "ATE **3.0 – 6.0 %p**" → "ATE3~6%p"."""
    text = re.sub(r"[\s*]", "", text)
    text = _DASHES.sub("~", text)
    text = re.sub(r"(\d)\.0+(?!\d)", r"\1", text)
    text = re.sub(r"(\d)%p?~(?=\d)", r"\1~", text)

    def ratio_to_pct(m: re.Match) -> str:
        return f"{round(float(m.group(1)) * 100)}~{round(float(m.group(2)) * 100)}%"

    return re.sub(r"(?<![\d.])(0\.\d{1,2})~(0\.\d{1,2})(?![\d%])", ratio_to_pct, text)


def _needle_regex(needle: str) -> str:
    # 공백을 지운 뒤라 앞뒤에 글자가 붙는다. 숫자로 시작하면 앞 숫자만(`15~20%` 안의 `5~20%` 방지),
    # 영문이면 앞뒤 영문만 경계로 본다(`D8~15%` · `3~6%p` 는 걸려야 한다).
    head = r"(?<![\d.])" if needle[0].isdigit() else r"(?<![A-Za-z])" if needle[0].isascii() and needle[0].isalpha() else ""
    tail = r"(?![A-Za-z])" if needle[-1].isascii() and needle[-1].isalpha() else ""
    return head + re.escape(needle) + tail


def _private_hits(text: str) -> list[str]:
    """정규화한 본문에서 걸린 비공개 항목 이름."""
    norm = _normalize(text)
    return [name for name, needle in PRIVATE_NEEDLES.items() if re.search(_needle_regex(needle), norm)]

def _section(path: Path, start: str, end: str) -> str:
    return path.read_text(encoding="utf-8").split(start, 1)[1].split(end, 1)[0]


def _internal_7_4() -> str:
    return _section(REPO / "docs" / "simulator_generation.md", "\n### 7.4 ", "\n### ")


class TestInternalSection74HasBands(unittest.TestCase):
    """내부 문서 §7.4 표에 띠가 있다. 텍스트만 보므로 의존성 없는 환경에서도 §7.4 가 비면 깨진다."""

    def test_band_text_appears_in_internal_section_7_4(self):
        rows = {line.split("|")[1].strip(): line for line in _internal_7_4().splitlines() if line.startswith("| F")}
        for fid, needles in BAND_NEEDLES.items():
            self.assertIn(fid, rows, f"simulator_generation.md §7.4 표에 {fid} 행이 없다")
            for needle in needles:
                self.assertIn(needle, rows[fid], f"{fid}: simulator_generation.md §7.4 표에 {needle} 가 없다 — 띠가 바뀌었나")


@unittest.skipUnless(HAVE_DEPS, "BLOCKED: numpy/pandas 미설치")
class TestBandsMatchTheDocument(unittest.TestCase):
    """코드 사본 `BANDS` 가 내부 문서 결정과 같다. 결과를 본 뒤 한쪽만 고치면 깨진다."""

    def test_code_bands_match_internal_decisions(self):
        self.assertEqual(rc.BANDS["F15"], [5, 20])            # §7.3 사용자 결정 (a)
        self.assertEqual(rc.BANDS["F16"]["persuadable"], [11, 21])
        self.assertEqual(set(rc.SPECS), {f"F{i}" for i in range(1, 18)})
        self.assertEqual(set(rc.BANDS), set(rc.SPECS))

    def test_private_patterns_cover_code_guardrail_bands(self):
        # BANDS 의 가드레일 값이 바뀌면 공개 역검사 목록도 함께 고쳐야 한다.
        b = rc.BANDS
        texts = [f"{b['F12'][0]}~{b['F12'][1]}%", f"{b['F14'][0]}~{b['F14'][1]}%p", f"{b['F15'][0]}~{b['F15'][1]}%",
                 "{}~{}%".format(*b["F16"]["sleeping_dog"]), "{}~{}%".format(*b["F16"]["persuadable"]),
                 f"±{b['F16']['identity_abs_gap_pp'][1]}%p"]
        for text in texts:
            self.assertTrue(_private_hits(text), f"{text} 를 막는 값이 PRIVATE_NEEDLES 에 없다")


class TestPublicDocsHaveNoPrivateBands(unittest.TestCase):
    """공개 `data_grounding.md` 전체 · `README.md` · `sources.json` `used_for` · 공개판 자유 문구에 가드레일 · 처치 효과
    띠와 판정 문구가 다시 들어오지 않는다(#338). 텍스트만 보므로 의존성이 없다."""

    def test_checker_catches_notation_variants(self):
        must_hit = {
            "소수점 표기(data_spec 실제 표기)": "ATE 기준은 3.0~6.0%p",
            "양쪽 퍼센트": "쿠폰 사용률 기준은 5%~20%",
            "en dash": "생성 이탈률 기준은 15–25%",
            "비율 표기": "0.15~0.25, 0.11~0.21",
            "양쪽 %p · 공백 · 굵게": "ATE **3 %p – 6 %p**",
            "em dash · 전각 물결": "8—15% 또는 11～21%",
            "항등식": "P − D = ATE (±0.50%p)",
            "띄어 쓴 통과 띠": "통과  띠",
        }
        for name, text in must_hit.items():
            with self.subTest(name):
                self.assertTrue(_private_hits(text), f"{text!r} 를 놓쳤다")

    def test_checker_allows_public_bands_and_ordinary_numbers(self):
        allowed = {
            "관측 띠 F6(공개 유지)": "띠 **0.53~0.73** · **0.33~0.50**",
            "경계 규칙(공개 유지)": "경계(띠에서 ±20% 이내 이탈)",
            "관측 띠 F9(공개 유지)": "장바구니 이탈률 **50~75%**",
            "더 큰 수 안의 부분 문자열": "15~20% · 2015-25% · 18~150%",
            "날짜 · 외부 값": "2026-10-22 · Type A 16.6% · 0.6~1.5%",
        }
        for name, text in allowed.items():
            with self.subTest(name):
                self.assertEqual(_private_hits(text), [], f"{text!r} 를 잘못 잡았다")

    def test_needles_name_real_internal_text(self):
        # 값 오타로 아무것도 막지 못하는 일을 막는다 — 각 값은 정규화한 내부 문서 §7 에 실제로 있다.
        internal = (REPO / "docs" / "simulator_generation.md").read_text(encoding="utf-8").split("\n## 7.", 1)[1]
        self.assertEqual(set(_private_hits(internal)), set(PRIVATE_NEEDLES))

    def test_public_grounding_doc_and_readme_have_no_private_bands(self):
        for rel in ("data_grounding.md", "README.md"):
            doc = (REPO / "docs" / "research" / rel).read_text(encoding="utf-8")
            self.assertEqual(_private_hits(doc), [], f"공개 {rel} 에 비공개 띠가 있다 — 내부 문서 §7 에만 둔다")
        doc = (REPO / "docs" / "research" / "data_grounding.md").read_text(encoding="utf-8")
        rows = {line.split("|")[1].strip() for line in doc.splitlines() if line.startswith("| F")}
        self.assertFalse(rows & INTERNAL_ONLY_ROWS, "공개 data_grounding.md 표에 내부 전용 행이 있다")

    def test_public_sources_used_for_has_no_private_bands(self):
        sources = json.loads((REPO / "docs" / "research" / "sources.json").read_text(encoding="utf-8"))
        for source in sources:
            for text in source["used_for"]:
                self.assertEqual(_private_hits(text), [], f"sources.json {source['id']} used_for: {text}")

    def test_public_realism_file_free_text_has_no_private_bands(self):
        public = json.loads((REPO / "docs" / "research" / "realism_public.json").read_text(encoding="utf-8"))
        texts = [public["scope"], *public["rules"].values(), *(m.get("note", "") for m in public["metrics"])]
        for text in texts:
            self.assertEqual(_private_hits(text), [], f"realism_public.json: {text}")


@unittest.skipUnless(HAVE_DEPS, "BLOCKED: numpy/pandas 미설치")
class TestGapFacts(unittest.TestCase):
    def test_clock_like_buyer_has_zero_cv_and_exact_gaps(self):
        rows = [buy(c, d) for c in (1, 2) for d in range(0, 70, 7)]  # 주 1회 시계
        ctx = ctx_of(rows)
        r1 = rc.f1(ctx)
        self.assertEqual(r1.synthetic["median"], 7.0)
        self.assertEqual(r1.synthetic["mean"], 7.0)
        self.assertEqual(r1.parts["median"], "pass")
        self.assertEqual(r1.parts["mean"], "fail")          # 7 < 9×0.8
        r2 = rc.f2(ctx)
        self.assertEqual(r2.synthetic["median_cv"], 0.0)
        self.assertEqual(r2.verdict, "fail")                 # 시계는 불규칙성이 없다

    def test_gaps_are_capped_at_30_like_instacart(self):
        rows = [buy(1, d) for d in (0, 60, 70, 80)]
        r1 = rc.f1(ctx_of(rows))
        self.assertEqual(r1.synthetic["n_gaps"], 3)
        self.assertAlmostEqual(r1.synthetic["mean"], (30 + 10 + 10) / 3, places=2)
        self.assertAlmostEqual(r1.synthetic["uncapped"]["mean"], (60 + 10 + 10) / 3, places=2)

    def test_f3_needs_three_gaps_and_reports_ln_sd(self):
        rows = [buy(1, d) for d in (0, 10, 20, 30)] + [buy(2, d) for d in (0, 20, 40, 60)] + [buy(3, d) for d in (0, 5)]
        r = rc.f3(ctx_of(rows))
        self.assertEqual(r.synthetic["n_customers"], 2)    # 고객 3 은 간격 1개
        self.assertAlmostEqual(r.synthetic["ln_sd"], abs(__import__("math").log(20 / 10)) / 2, places=3)

    def test_no_purchases_is_no_data_not_zero(self):
        rows = [ev(1, 0, "session_start", session_id="S-C00000001-1", page_type="home")]
        ctx = ctx_of(rows)
        for fn in (rc.f1, rc.f2, rc.f3, rc.f4, rc.f6, rc.f7, rc.f8, rc.f11, rc.f12, rc.f13):
            self.assertEqual(fn(ctx).verdict, "no_data", fn.__name__)


@unittest.skipUnless(HAVE_DEPS, "BLOCKED: numpy/pandas 미설치")
class TestVolumeAndValue(unittest.TestCase):
    def test_f4_judges_active_span_and_drops_gap_after_churn(self):
        # 마지막 구매(45일) + 42일 = 87일에 활성 구간이 끝난다. 그 뒤 관측 끝(200일)까지의 공백은
        # 판정값에서 빠지고, 참고값(첫 이벤트~관측 끝)에만 들어간다.
        rows = [ev(1, 0, "session_start", session_id="S-C00000001-1", page_type="home")]
        rows += [buy(1, d, amount=40000) for d in (1, 15, 30, 45)]
        rows += [ev(1, 199.5, "session_start", session_id="S-C00000001-2", page_type="home")]  # 관측 200일
        r = rc.f4(ctx_of(rows))
        self.assertAlmostEqual(r.synthetic["orders_per_month"], round(4 * rc.MONTH_DAYS / (87 - 1), 2))
        self.assertAlmostEqual(r.synthetic["orders_per_month_exposure"], round(4 * rc.MONTH_DAYS / 200, 2))
        self.assertEqual(r.synthetic["aov_krw"], 40000)
        self.assertEqual(r.parts["aov_krw"], "pass")

    def test_f4_active_span_is_cut_at_observation_end(self):
        rows = [ev(1, 0, "session_start", session_id="S-C00000001-1", page_type="home")]
        rows += [buy(1, d, amount=40000) for d in (1, 15, 30, 45)]
        rows += [ev(1, 59.5, "session_start", session_id="S-C00000001-2", page_type="home")]  # 관측 60일
        r = rc.f4(ctx_of(rows))
        self.assertAlmostEqual(r.synthetic["orders_per_month"], round(4 * rc.MONTH_DAYS / (60 - 1), 2))
        self.assertAlmostEqual(r.synthetic["orders_per_month_exposure"], round(4 * rc.MONTH_DAYS / 60, 2))

    def test_f4_short_active_span_is_excluded_from_judgement_only(self):
        # 고객 2 는 관측 내내 노출(60일)됐지만 첫 구매가 59일이라 활성 구간이 1일뿐이다.
        rows = [ev(1, 0, "session_start", session_id="S-C00000001-1", page_type="home")]
        rows += [buy(1, d, amount=40000) for d in (1, 15, 30, 45)]
        rows += [ev(2, 0, "session_start", session_id="S-C00000002-1", page_type="home"), buy(2, 59, amount=40000)]
        rows += [ev(1, 59.5, "session_start", session_id="S-C00000001-2", page_type="home")]
        r = rc.f4(ctx_of(rows))
        self.assertEqual(r.synthetic["n_customers"], 1)
        self.assertEqual(r.synthetic["n_customers_exposure"], 2)
        self.assertAlmostEqual(r.synthetic["orders_per_month_exposure"],
                               round((4 + 1) * rc.MONTH_DAYS / 60 / 2, 2))

    def test_f4_28_day_threshold_is_inclusive_for_both_values(self):
        # 관측 60일. 고객 3 은 32일에 처음 나타나 구매(활성·노출 모두 정확히 28일 → 포함),
        # 고객 4 는 33일(둘 다 27일 → 제외). 첫 이벤트가 구매라 두 값의 경계가 같은 날에 걸린다.
        rows = [ev(1, 0, "session_start", session_id="S-C00000001-1", page_type="home")]
        rows += [buy(1, d, amount=40000) for d in (1, 15, 30, 45)]
        rows += [buy(3, 32, amount=40000), buy(4, 33, amount=40000)]
        rows += [ev(1, 59.5, "session_start", session_id="S-C00000001-2", page_type="home")]
        r = rc.f4(ctx_of(rows))
        self.assertEqual((r.synthetic["n_customers"], r.synthetic["n_customers_exposure"]), (2, 2))
        self.assertAlmostEqual(r.synthetic["orders_per_month"],
                               round((4 * rc.MONTH_DAYS / 59 + rc.MONTH_DAYS / 28) / 2, 2))
        self.assertAlmostEqual(r.synthetic["orders_per_month_exposure"],
                               round((4 * rc.MONTH_DAYS / 60 + rc.MONTH_DAYS / 28) / 2, 2))

    def test_f6_pareto_shares(self):
        rows = [buy(1, 0, amount=910_000)] + [buy(c, 0, amount=10_000) for c in range(2, 11)]
        r = rc.f6(ctx_of(rows))
        self.assertAlmostEqual(r.synthetic["top20"], (910_000 + 10_000) / 1_000_000, places=3)
        self.assertAlmostEqual(r.synthetic["top10"], 0.91, places=3)
        self.assertEqual(r.parts["top20"], "fail")

    def test_f7_and_f8(self):
        amounts = [36500, 41000, 42000, 43000, 30000, 60000]
        rows = [buy(c, c, amount=a) for c, a in enumerate(amounts, start=1)]
        ctx = ctx_of(rows)
        r8 = rc.f8(ctx)
        self.assertEqual((r8.synthetic["n_40000_44000"], r8.synthetic["n_36000_40000"]), (3, 1))
        self.assertEqual(r8.synthetic["ratio"], 3.0)
        self.assertEqual(r8.verdict, "pass")
        r7 = rc.f7(ctx)
        self.assertAlmostEqual(r7.synthetic["order_ln_sd"], round(float(pd.Series(amounts).map(__import__("math").log).std()), 3))

    def test_f8_without_comparison_bin_is_no_data(self):
        r = rc.f8(ctx_of([buy(1, 0, amount=41000)]))
        self.assertEqual(r.verdict, "no_data")

    def test_f5_overdispersion_gives_finite_shape(self):
        rows = [ev(c, 0, "session_start", session_id=f"S-C{c:08d}-1", page_type="home") for c in range(1, 41)]
        for c in range(1, 41):
            k = (c % 4) * 3                                  # 0·3·6·9 건 — 과대분산
            rows += [buy(c, 120 + i * 5) for i in range(k)]  # 창 [106, 190) 안
            rows.append(buy(c, 5))                            # 창 밖 구매 1건 (구매 고객)
        rows.append(ev(1, 189.5, "session_start", session_id="S-C00000001-9", page_type="home"))
        r = rc.f5(ctx_of(rows))
        self.assertNotEqual(r.verdict, "no_data")
        self.assertEqual(r.synthetic["n_customers"], 40)
        m, v = 4.5, float(pd.Series([(c % 4) * 3 for c in range(1, 41)]).var())
        self.assertAlmostEqual(r.synthetic["nbd_shape"], round(m * m / (v - m), 3))


@unittest.skipUnless(HAVE_DEPS, "BLOCKED: numpy/pandas 미설치")
class TestFunnelAndChurn(unittest.TestCase):
    def test_f9_cart_abandonment_by_session(self):
        rows = []
        for i in range(4):
            sid = f"S-C00000001-{i}"
            rows.append(ev(1, i, "add_to_cart", session_id=sid, page_type="detail", product_id="P0001",
                           category="dairy", quantity=1, unit_price=1000))
        rows.append(buy(1, 0.01, session="S-C00000001-0"))
        r = rc.f9(ctx_of(rows))
        self.assertEqual(r.synthetic["cart_abandonment_pct"], 75.0)
        self.assertEqual(r.verdict, "pass")

    def test_f9_without_any_purchase_is_no_data(self):
        rows = [ev(1, 0, "add_to_cart", session_id="S-C00000001-0", page_type="detail", product_id="P0001",
                   category="dairy", quantity=1, unit_price=1000)]
        self.assertEqual(rc.f9(ctx_of(rows)).verdict, "no_data")

    def _f12_rows(self):
        rows = [ev(1, 0, "session_start", session_id="S-C00000001-0", page_type="home")]   # 관측 시작 = 0일
        for c in range(1, 11):
            rows.append(buy(c, 10))
            if c <= 8:                                        # 8명은 T0 뒤에도 20일마다 산다
                rows += [buy(c, d) for d in range(60, 160, 20)]
        rows.append(ev(1, 159.5, "session_start", session_id="S-C00000001-9", page_type="home"))
        return rows

    def test_f12_uses_data_spec_41_eligible_and_forward_label(self):
        customers = pd.DataFrame([{"customer_id": f"C{c:08d}", "signup_date": "2024-01-01"} for c in range(1, 11)])
        r = rc.f12(ctx_of(self._f12_rows(), exchange={"customers": customers}))
        by = {row["T0"]: row for row in r.synthetic["by_T0"]}
        self.assertEqual(list(by), ["2025-02-26", "2025-03-28", "2025-04-27"])   # T0 = 56·86·116일
        self.assertEqual((by["2025-02-26"]["eligible_spec41"], by["2025-02-26"]["churn_spec41_pct"]), (10, 20.0))
        # 86일: 8명은 마지막 구매가 6일 전(80일) → §4.1 의 14일 조건으로 빠지고 이탈 2명만 남는다
        self.assertEqual((by["2025-03-28"]["eligible_spec41"], by["2025-03-28"]["churn_spec41_pct"]), (2, 100.0))
        self.assertEqual(by["2025-03-28"]["eligible_180d"], 10)                  # 참고 정의는 10명 그대로
        self.assertEqual(by["2025-03-28"]["churn_180d_pct"], 20.0)
        self.assertAlmostEqual(r.synthetic["churn_pct_mean"], round((20 + 100 + 20) / 3, 2))
        self.assertEqual(r.synthetic["population"], "data_spec §4.1 eligible")
        self.assertEqual(r.verdict, "fail")
        self.assertIn("15~25%", r.note)
        self.assertIn("28.6~31.8%", r.note)

    def test_f12_tenure_below_60_days_is_not_eligible(self):
        customers = pd.DataFrame([{"customer_id": f"C{c:08d}", "signup_date": "2025-01-05"} for c in range(1, 11)])
        r = rc.f12(ctx_of(self._f12_rows(), exchange={"customers": customers}))
        self.assertEqual(r.synthetic["by_T0"][0]["eligible_spec41"], 0)          # 56일 시점 가입 52일
        self.assertIsNone(r.synthetic["by_T0"][0]["churn_spec41_pct"])

    def test_f13_detects_return_after_long_gap(self):
        rows = [buy(1, d) for d in (0, 10, 70)] + [buy(2, d) for d in (0, 10, 20)]
        rows.append(ev(2, 120, "session_start", session_id="S-C00000002-9", page_type="home"))
        r = rc.f13(ctx_of(rows))
        self.assertEqual(r.synthetic["n_returned"], 1)
        self.assertEqual(r.synthetic["share_returned_after_42d_gap"], 0.5)
        self.assertEqual(r.synthetic["return_rate_among_lapsed"], 0.5)   # 고객 2 는 끝에서 100일 공백
        self.assertEqual(r.verdict, "pass")

    def test_f13_absorbing_churn_fails(self):
        rows = [buy(1, d) for d in (0, 10, 20)]
        rows.append(ev(1, 120, "session_start", session_id="S-C00000001-9", page_type="home"))
        self.assertEqual(rc.f13(ctx_of(rows)).verdict, "fail")


@unittest.skipUnless(HAVE_DEPS, "BLOCKED: numpy/pandas 미설치")
class TestExchangeFacts(unittest.TestCase):
    def test_f10_reorder_share_on_fourth_and_later_orders(self):
        orders = pd.DataFrame([
            {"order_id": f"O20250101-00000{i}", "customer_id": "C00000001",
             "ordered_at": f"2025-01-0{i + 1}T10:00:00.000+09:00"} for i in range(5)])
        lines = [("O20250101-000000", "P0001"), ("O20250101-000001", "P0002"), ("O20250101-000002", "P0003"),
                 ("O20250101-000003", "P0001"), ("O20250101-000003", "P0009"),
                 ("O20250101-000004", "P0002"), ("O20250101-000004", "P0009")]
        items = pd.DataFrame([{"order_id": o, "product_id": p} for o, p in lines])
        ctx = ctx_of([buy(1, 0)], exchange={"orders": orders, "order_items": items})
        r = rc.f10(ctx)
        self.assertEqual(r.synthetic["n_lines"], 4)
        self.assertEqual(r.synthetic["share"], 0.75)        # P0001 ✓ P0009 ✗ | P0002 ✓ P0009 ✓

    def test_f10_without_exchange_is_no_data(self):
        r = rc.f10(ctx_of([buy(1, 0)]))
        self.assertEqual(r.verdict, "no_data")
        self.assertIn("add_to_cart", r.note)

    def test_f11_new_customer_repurchase_from_signup(self):
        rows = [ev(1, 0, "session_start", session_id="S-C00000001-0", page_type="home")]
        rows += [buy(2, 40), buy(2, 50), buy(3, 40), buy(4, 30), buy(4, 31)]
        customers = pd.DataFrame([
            {"customer_id": "C00000001", "signup_date": "2024-06-01"},
            {"customer_id": "C00000002", "signup_date": "2025-02-01"},
            {"customer_id": "C00000003", "signup_date": "2025-02-01"},
            {"customer_id": "C00000004", "signup_date": "2025-01-20"},
        ])
        r = rc.f11(ctx_of(rows, exchange={"customers": customers}))
        self.assertEqual(r.synthetic["n_new_buyers"], 3)
        self.assertAlmostEqual(r.synthetic["rate"], round(2 / 3, 3))


@unittest.skipUnless(HAVE_DEPS, "BLOCKED: numpy/pandas 미설치")
class TestTreatmentFacts(unittest.TestCase):
    def setUp(self):
        self.at = pd.Timestamp(DAY0 + timedelta(days=10)).tz_convert("Asia/Seoul")
        rows, assign = [], []
        for c in range(1, 21):
            arm = "T3" if c <= 10 else "T0"
            assign.append({"customer_id": f"C{c:08d}", "treatment_id": arm, "assigned_at": self.at})
            rows.append(buy(c, 0, amount=50000))
            retained = (c <= 6) if arm == "T3" else (c <= 14)  # T3 6/10, T0 4/10
            if retained:
                if arm == "T3" and c <= 2:                      # 쿠폰 사용 2명
                    b = buy(c, 15, amount=60000, coupon_id="CPN-AAAAAA")
                    rows.append(b)
                    rows.append(ev(c, 15.001, "coupon_use", session_id=b["session_id"], order_id=b["order_id"],
                                   order_amount=60000, coupon_id="CPN-AAAAAA", campaign_id="CMP-20250111-001"))
                else:
                    rows.append(buy(c, 20, amount=50000))
        rows.append(ev(1, 59.5, "session_start", session_id="S-C00000001-9", page_type="home"))
        self.rows = rows
        self.assign = pd.DataFrame(assign)

    def test_f14_itt_from_assignment_file(self):
        r = rc.f14(ctx_of(self.rows, assignments=self.assign))
        self.assertEqual(r.synthetic["basis"], "log_itt")
        self.assertEqual(r.synthetic["retention_T3_pct"], 60.0)
        self.assertEqual(r.synthetic["retention_T0_pct"], 40.0)
        self.assertEqual(r.synthetic["ate_pp"], 20.0)
        self.assertEqual(r.verdict, "fail")

    def test_f14_falls_back_to_ground_truth_and_otherwise_no_data(self):
        r = rc.f14(ctx_of(self.rows, guardrail={"ate_bp": {"T3": 462}}))
        self.assertEqual(r.synthetic["basis"], "ground_truth")
        self.assertEqual(r.synthetic["ate_pp"], 4.62)
        self.assertEqual(r.verdict, "pass")
        self.assertEqual(rc.f14(ctx_of(self.rows)).verdict, "no_data")

    def test_f15_denominator_is_all_coupon_treated(self):
        r = rc.f15(ctx_of(self.rows, assignments=self.assign))
        self.assertEqual(r.synthetic["n_treated"], 10)
        self.assertEqual(r.synthetic["rate_pct"], 20.0)
        self.assertAlmostEqual(r.synthetic["rate_among_buyers_pct_ref"], round(100 * 2 / 6, 2))
        self.assertEqual(r.verdict, "pass")

    def test_f17_share_of_increment_outside_coupon_orders(self):
        r = rc.f17(ctx_of(self.rows, assignments=self.assign))
        # 1인당: 처치 (2×60000 + 4×50000)/10 = 32000, 미사용 20000, 통제 4×50000/10 = 20000
        self.assertEqual(r.synthetic["rev_treated_krw"], 32000)
        self.assertEqual(r.synthetic["rev_treated_non_coupon_krw"], 20000)
        self.assertEqual(r.synthetic["share_non_coupon"], 0.0)
        self.assertEqual(r.verdict, "fail")

    def test_label_window_beyond_observation_is_no_data(self):
        late = self.assign.assign(assigned_at=self.at + pd.Timedelta(days=30))
        self.assertEqual(rc.f14(ctx_of(self.rows, assignments=late)).verdict, "no_data")


@unittest.skipUnless(HAVE_DEPS, "BLOCKED: numpy/pandas 미설치")
class TestGuardrailFacts(unittest.TestCase):
    @staticmethod
    def quads(**t3):
        base = {"persuadable": 0.15, "sleeping_dog": 0.10, "sure_thing": 0.55, "lost_cause": 0.20,
                "ate": 0.05, "identity_gap_pp": 0.0}
        base.update(t3)
        return {"potential_outcome_quadrants": {"T3": base, "T2": dict(base)}}

    def test_identity_holds(self):
        r = rc.f16(ctx_of([buy(1, 0)], guardrail=self.quads()))
        self.assertEqual(r.synthetic["identity_gap_pp"], 0.0)
        self.assertEqual(r.synthetic["quadrant_sum"], 1.0)
        self.assertEqual(r.synthetic["other_arms"], ["T2"])
        self.assertEqual(r.verdict, "pass")

    def test_identity_broken_fails(self):
        r = rc.f16(ctx_of([buy(1, 0)], guardrail=self.quads(ate=0.03)))
        self.assertEqual(r.parts["identity"], "fail")
        self.assertEqual(r.synthetic["identity_gap_pp"], 2.0)
        self.assertIn("identity_gap_pp(0.0)", r.note)        # 리포트 값과 재계산 값이 다르면 적는다

    def test_bp_suffix_is_read_as_basis_points(self):
        q = {"persuadable_bp": 1500, "sleeping_dog_bp": 1000, "sure_thing_bp": 5500, "lost_cause_bp": 2000, "ate_bp": 500}
        r = rc.f16(ctx_of([buy(1, 0)], guardrail={"potential_outcome_quadrants": {"T3": q}}))
        self.assertEqual(r.synthetic["persuadable_pct"], 15.0)
        self.assertEqual(r.verdict, "pass")

    def test_response_mix_is_not_a_substitute(self):
        g = {"ate_bp": {"T3": 462}, "sleeping_dog_bp": 1100,
             "response_mix_bp": {"T3": {"positive": 1500, "neutral": 7462, "negative": 1038}}}
        r = rc.f16(ctx_of([buy(1, 0)], guardrail=g))
        self.assertEqual(r.verdict, "no_data")
        self.assertIn("잠재결과 4분면 미제공", r.note)
        self.assertEqual(rc.f16(ctx_of([buy(1, 0)])).verdict, "no_data")

    def test_quadrants_that_do_not_sum_to_one_are_no_data(self):
        r = rc.f16(ctx_of([buy(1, 0)], guardrail=self.quads(persuadable=15)))   # 퍼센트로 잘못 적음
        self.assertEqual(r.verdict, "no_data")
        self.assertIn("합이", r.note)

    def test_missing_quadrant_key_is_no_data(self):
        g = self.quads()
        del g["potential_outcome_quadrants"]["T3"]["lost_cause"]
        r = rc.f16(ctx_of([buy(1, 0)], guardrail=g))
        self.assertEqual(r.verdict, "no_data")
        self.assertIn("lost_cause", r.note)


@unittest.skipUnless(HAVE_DEPS, "BLOCKED: numpy/pandas 미설치")
class TestAssignmentsInput(unittest.TestCase):
    def test_file_or_directory_of_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "T0-20250630.json").write_text(json.dumps(
                {"assigned_at": "2025-06-30T09:00:00+09:00", "assignments": {"C00000001": "T3", "C00000002": "T0"}}))
            (d / "T0-20250730.json").write_text(json.dumps(
                [{"assigned_at": "2025-07-30T09:00:00+09:00", "assignments": {"C00000003": "T0"}}]))
            a = rc.load_assignments(d)
            one = rc.load_assignments(d / "T0-20250630.json")
        self.assertEqual(len(a), 3)
        self.assertEqual(sorted(a["treatment_id"]), ["T0", "T0", "T3"])
        self.assertEqual(str(a["assigned_at"].iloc[0].tz), "Asia/Seoul")
        self.assertEqual(len(one), 2)


@unittest.skipUnless(HAVE_DEPS, "BLOCKED: numpy/pandas 미설치")
class TestReportEndToEnd(unittest.TestCase):
    def test_cli_reads_sink_root_and_writes_dashboard_contract(self):
        rows = [buy(c, d, amount=30000 + 1000 * c) for c in range(1, 6) for d in range(0, 120, 9 + c)]
        with tempfile.TemporaryDirectory() as tmp:
            part = Path(tmp, "raw", "events", "date=2025-01-01")
            part.mkdir(parents=True)
            with gzip.open(part / "part-0000.jsonl.gz", "wt", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(row) + "\n")
            out_json, out_md = Path(tmp, "r.json"), Path(tmp, "r.md")
            code = rc.main(["--events", str(Path(tmp, "raw")), "--out-json", str(out_json), "--out-md", str(out_md)])
            self.assertEqual(code, 0)
            rep = json.loads(out_json.read_text(encoding="utf-8"))
            md = out_md.read_text(encoding="utf-8")
        self.assertEqual(set(rep), {"generated_at", "source", "rules", "metrics", "summary"})
        for key in ("events", "n_customers", "n_orders", "span_days", "simulator_version", "random_seed"):
            self.assertIn(key, rep["source"])
        self.assertEqual(rep["source"]["n_customers"], 5)
        self.assertEqual(rep["source"]["simulator_version"], "sim-test")
        self.assertEqual([m["id"] for m in rep["metrics"]], [f"F{i}" for i in range(1, 18)])
        self.assertEqual(sum(rep["summary"].values()), 17)
        for m in rep["metrics"]:
            self.assertIn(m["verdict"], rc.VERDICTS)
            self.assertEqual(m["dashboard_verdict"], rc.DASHBOARD_VERDICT[m["verdict"]])
            self.assertIn("band", m["reference"])
            self.assertTrue(m["reference"]["source_url"].startswith("http"), m["id"])
            if m["verdict"] == "no_data":
                self.assertTrue(m["note"], f"{m['id']}: no_data 는 사유가 있어야 한다")
        for fid in ("F10", "F14", "F15", "F16", "F17"):      # 교환·배정·가드레일 없음
            self.assertEqual(next(m for m in rep["metrics"] if m["id"] == fid)["verdict"], "no_data")
        self.assertIn("| F16 |", md)
        self.assertIn("\\|P − D − ATE\\|", md)                # 표 안의 | 는 이스케이프


if __name__ == "__main__":
    unittest.main()
