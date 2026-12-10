"""고객 가치 분포 보고 명령(`src.decision.clv_distribution_report`) — SRS DB-006.

끝난 실행의 고객별 예측 파일을 읽어 분포 묶음을 만든다. 여기서 보는 것:
  - 값이 없는 고객을 0 으로 세지 않는다(분포 · 합계 · 평균에서 빼고 몇 명인지 적는다)
  - 상위 20% 는 실행이 적은 표시를 그대로 센다 — 다시 가르지 않는다
  - 실행 기록(행 수 · 값 없는 수 · 상위 수 · 판본)과 다른 파일로는 수치를 내지 않는다
  - 입력 파일이나 남의 파일을 덮어쓰지 않는다
  - 봉인된 경로(실행 루프 · 학습 · 전략)가 이 모듈을 부르지 않는다
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

REASON = "BLOCKED: pandas 미설치"
DEPS = all(find_spec(m) is not None for m in ('pandas',))

if DEPS:
    from src.decision import clv_distribution_report as report


RUN_ID = "SP-TEST-0001"
VERSION = "clv_12m-bgnbd_gamma_gamma-SP-TEST-0000"

#: (고객, 고객 가치 또는 None, 상위 표시) — 값 있는 고객 10명 · 값 없는 고객 2명 · 상위 2명(20%)
CUSTOMERS = [
    ("C01", 1_000_000.0, True), ("C02", 900_000.0, True), ("C03", 400_000.0, False), ("C04", 300_000.0, False),
    ("C05", 300_000.0, False), ("C06", 200_000.0, False), ("C07", 200_000.0, False), ("C08", 100_000.0, False),
    ("C09", 50_000.0, False), ("C10", 0.0, False), ("C11", None, None), ("C12", None, None),
]
SEGMENTS = {"C01": ("HV_LOYAL", "Sure Things", 0.10), "C02": ("HV_AT_RISK", "Persuadables", 0.80)}


def write_run(folder: Path, *, customers=CUSTOMERS, rows=None, blank=None, high=None, version=VERSION,
              clv_run_id=RUN_ID, segments_run_id=RUN_ID, segment_clv_shift=0.0, with_segments=True) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    lines = ["customer_id,clv_model_version,predicted_clv_12m,clv_percentile,high_value_flag"]
    valued = [c for c in customers if c[1] is not None]
    for cid, value, flag in customers:
        if value is None:
            lines.append(f"{cid},,,,")
        else:
            rank = sum(1 for other in valued if other[1] <= value) / len(valued)
            lines.append(f"{cid},{VERSION},{value!r},{rank!r},{flag}")
    (folder / "clv_predictions.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    header = {"sprint": "sprint-v0", "sealed": False, "generated_at": "2026-12-03T16:08:53.079+09:00"}
    (folder / "run_meta.json").write_text(json.dumps({**header, "run_id": RUN_ID}), encoding="utf-8")
    record = {"status": "ok", "file": "clv_predictions.csv",
              "rows": len(customers) if rows is None else rows,
              "rows_without_clv": sum(1 for c in customers if c[1] is None) if blank is None else blank,
              "high_value_rows": sum(1 for c in customers if c[2] is True) if high is None else high,
              "clv_model_version": version, "note": "구매 이력이 없는 고객은 값이 비어 있다 — 추정 불가"}
    (folder / "clv_eval.json").write_text(json.dumps({
        **header, "run_id": clv_run_id, "clv_predictions_file": record,
        "clv_12m": {"basis": "12개월 할인 매출 현재가치", "settings": {"horizon_months": 12, "annual_discount_rate": 0.12,
                                                             "high_value_share": 0.2}}}, ensure_ascii=False), encoding="utf-8")
    if not with_segments:
        return
    seg_lines = ["customer_id,segment,segment_prd_id,quadrant,churn_probability,uplift_score,predicted_clv_12m"]
    for cid, value, _ in customers:
        name, quadrant, churn = SEGMENTS.get(cid, ("LV_OTHER", "Lost Causes", 0.5))
        shown = "" if value is None else repr(value + segment_clv_shift)
        seg_lines.append(f"{cid},{name},S1,{quadrant},{churn!r},0.1,{shown}")
    (folder / "segments_6plus.csv").write_text("\n".join(seg_lines) + "\n", encoding="utf-8")
    (folder / "segments.json").write_text(json.dumps({
        **header, "run_id": segments_run_id,
        "segments_file": {"status": "ok", "file": "segments_6plus.csv", "rows": len(customers)}}), encoding="utf-8")


@unittest.skipUnless(DEPS, REASON)
class ReportCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.results = Path(self._tmp.name) / RUN_ID
        self.out = self.results / "clv_distribution.json"

    def run_report(self, out: Path | None = None) -> tuple[dict, int]:
        path, code = report.run(self.results, out or self.out)
        return json.loads(path.read_text(encoding="utf-8")), code


@unittest.skipUnless(DEPS, REASON)
class DistributionTest(ReportCase):
    def test_customers_without_a_value_are_counted_apart_and_never_as_zero(self) -> None:
        write_run(self.results)
        body, code = self.run_report()
        self.assertEqual((code, body["status"], body["status_reasons"]), (0, "ok", []))
        self.assertEqual(body["customers"], {"n": 12, "n_with_clv": 10, "n_without_clv": 2,
                                             "without_reason": "구매 이력이 없는 고객은 값이 비어 있다 — 추정 불가"})
        self.assertEqual(body["summary"]["n"], 10)
        self.assertAlmostEqual(body["summary"]["total_krw"], 3_450_000.0)
        self.assertAlmostEqual(body["summary"]["mean_krw"], 345_000.0)       # 12명으로 나누면 287,500 — 값 없는 고객을 0 으로 센 것
        self.assertAlmostEqual(body["summary"]["median_krw"], 250_000.0)
        self.assertEqual(body["summary"]["max_krw"], 1_000_000.0)
        hist = body["histogram"]
        self.assertEqual(sum(b["count"] for b in hist["bins"]), 10, "값 없는 고객이 구간에 들어갔다")
        self.assertEqual(hist["bins"][0]["count"], 2, "측정된 0원 고객(C10)은 첫 구간에 센다 — 값 없는 고객과 다르다")
        self.assertEqual((body["run_id"], body["report"], body["sealed"]), (RUN_ID, "clv_distribution", False))

    def test_bins_have_one_readable_width_and_an_open_last_bin(self) -> None:
        write_run(self.results)
        body, _ = self.run_report()
        hist = body["histogram"]
        self.assertEqual(len(hist["bins"]), report.N_BINS + 1)
        self.assertEqual(hist["step_krw"], 100_000.0)                        # 95% 지점 955,000 → 폭 95,500 이상의 읽기 쉬운 값
        for i, b in enumerate(hist["bins"][:-1]):
            self.assertEqual((b["lo_krw"], b["hi_krw"]), (i * 100_000.0, (i + 1) * 100_000.0))
        last = hist["bins"][-1]
        self.assertEqual((last["lo_krw"], last["hi_krw"], last["count"]), (1_000_000.0, None, 1))
        self.assertEqual([b["count"] for b in hist["bins"]], [2, 1, 2, 2, 1, 0, 0, 0, 0, 1, 1])
        self.assertAlmostEqual(sum(b["share"] for b in hist["bins"]), 1.0)
        for target, step in ((1.0, 1.0), (95_500.0, 100_000.0), (120_000.0, 200_000.0), (210_000.0, 250_000.0), (260_000.0, 500_000.0)):
            self.assertEqual(report.nice_step(target), step)

    def test_the_high_value_group_is_the_one_the_run_flagged(self) -> None:
        write_run(self.results)
        body, _ = self.run_report()
        high = body["high_value"]
        self.assertEqual((high["status"], high["n"], high["threshold_krw"], high["total_krw"]), ("ok", 2, 900_000.0, 1_900_000.0))
        self.assertAlmostEqual(high["share_of_valued_customers"], 0.2)
        self.assertAlmostEqual(high["share_of_total"], 1_900_000.0 / 3_450_000.0)
        self.assertAlmostEqual(high["rest"]["mean_krw"], 1_550_000.0 / 8)
        self.assertEqual(high["configured_share"], 0.2)
        self.assertEqual(high["by_segment"], [{"segment": "HV_AT_RISK", "n": 1, "share": 0.5}, {"segment": "HV_LOYAL", "n": 1, "share": 0.5}])
        # 표시가 상위 20% 가 아니어도(실행이 그렇게 적었으면) 다시 가르지 않는다
        flagged_low = [(c, v, (c == "C09") if v is not None else None) for c, v, _ in CUSTOMERS]
        write_run(self.results, customers=flagged_low)
        body, _ = self.run_report()
        self.assertEqual((body["high_value"]["n"], body["high_value"]["threshold_krw"]), (1, 50_000.0))

    def test_top_customers_are_ranked_by_value_then_id_and_carry_their_segment(self) -> None:
        write_run(self.results)
        body, _ = self.run_report()
        rows = body["top_customers"]["rows"]
        self.assertEqual([r["customer_id"] for r in rows], [f"C{i:02d}" for i in range(1, 11)], "값 없는 고객이 목록에 있거나 순서가 다르다")
        self.assertEqual([r["rank"] for r in rows], list(range(1, 11)))
        self.assertEqual((rows[0]["segment"], rows[0]["quadrant"], rows[0]["churn_probability"], rows[0]["high_value"]),
                         ("HV_LOYAL", "Sure Things", 0.10, True))
        self.assertEqual((rows[3]["customer_id"], rows[4]["customer_id"]), ("C04", "C05"), "같은 값은 고객 ID 순이다")
        many = [(f"C{i:03d}", float(i), False) for i in range(1, 41)]
        write_run(self.results, customers=many)
        body, _ = self.run_report()
        self.assertEqual(body["top_customers"]["n"], report.TOP_N)
        self.assertEqual(body["top_customers"]["rows"][0]["customer_id"], "C040")


@unittest.skipUnless(DEPS, REASON)
class TrustTest(ReportCase):
    def test_a_file_that_does_not_match_the_runs_record_gives_no_numbers(self) -> None:
        cases = {"rows": {"rows": 11}, "rows_without_clv": {"blank": 0}, "high_value_rows": {"high": 3},
                 "모형 판본": {"version": "clv_12m-other"}, "run_id": {"clv_run_id": "SP-OTHER"}}
        for name, patch in cases.items():
            with self.subTest(name):
                write_run(self.results, **patch)
                body, code = self.run_report()
                self.assertEqual((code, body["status"]), (report.EXIT_NOT_RUN, "not_run"))
                self.assertIn(name, body["status_reasons"][0])
                for key in ("summary", "histogram", "high_value", "top_customers"):
                    self.assertNotIn(key, body, "믿을 근거가 없는데 수치를 냈다")
                self.assertEqual(body["run_id"], RUN_ID)

    def test_bad_values_and_bad_file_names_are_refused(self) -> None:
        write_run(self.results)
        text = (self.results / "clv_predictions.csv").read_text(encoding="utf-8")
        for name, broken in {"음수": text.replace("50000.0", "-5.0"), "수가 아님": text.replace("50000.0", "많음"),
                             "겹친 고객": text.replace("C09,", "C08,")}.items():
            with self.subTest(name):
                (self.results / "clv_predictions.csv").write_text(broken, encoding="utf-8")
                body, code = self.run_report()
                self.assertEqual((code, body["status"]), (report.EXIT_NOT_RUN, "not_run"))
        write_run(self.results)
        clv_eval = json.loads((self.results / "clv_eval.json").read_text(encoding="utf-8"))
        for bad in ("../clv_predictions.csv", "/etc/passwd", "clv_predictions.json", ".hidden.csv", 3):
            with self.subTest(bad=bad):
                clv_eval["clv_predictions_file"]["file"] = bad
                (self.results / "clv_eval.json").write_text(json.dumps(clv_eval), encoding="utf-8")
                body, code = self.run_report()
                self.assertEqual((code, body["status"]), (report.EXIT_NOT_RUN, "not_run"))

    def test_segments_of_another_run_or_other_values_are_left_out_and_said_so(self) -> None:
        for name, patch in {"다른 실행": {"segments_run_id": "SP-OTHER"}, "다른 고객 가치": {"segment_clv_shift": 5.0},
                            "파일 없음": {"with_segments": False}}.items():
            with self.subTest(name):
                for old in ("segments.json", "segments_6plus.csv"):
                    (self.results / old).unlink(missing_ok=True)
                write_run(self.results, **patch)
                body, code = self.run_report()
                self.assertEqual((code, body["status"]), (0, "partial"))
                self.assertEqual(body["source"]["segments"]["status"], "not_run")
                self.assertIn("고객군", body["status_reasons"][0])
                self.assertNotIn("segment", body["top_customers"]["rows"][0])
                self.assertNotIn("by_segment", body["high_value"])
                self.assertEqual(body["summary"]["n"], 10, "고객군을 못 붙였다고 분포까지 버렸다")

    def test_inputs_and_foreign_files_are_never_overwritten(self) -> None:
        write_run(self.results)
        for name in ("run_meta.json", "clv_eval.json", "segments.json"):
            with self.assertRaises(SystemExit):
                report.run(self.results, self.results / name)
        with self.assertRaises(SystemExit):
            report.run(self.results, self.results / "clv_predictions.csv")
        foreign = self.results / "strategy_comparison.json"
        foreign.write_text(json.dumps({"run_id": RUN_ID}), encoding="utf-8")
        with self.assertRaises(SystemExit):
            report.run(self.results, foreign)
        self.assertEqual(json.loads(foreign.read_text(encoding="utf-8")), {"run_id": RUN_ID})
        before = {p.name: p.read_bytes() for p in self.results.iterdir()}
        self.run_report()
        body, code = self.run_report()                                       # 자기가 쓴 보고서는 다시 쓸 수 있다
        self.assertEqual((code, body["status"]), (0, "ok"))
        for name, data in before.items():
            self.assertEqual((self.results / name).read_bytes(), data, f"{name} 이 바뀌었다")
        self.assertEqual(sorted(p.name for p in self.results.iterdir()), sorted([*before, "clv_distribution.json"]), "임시 파일이 남았다")

    def test_cli_prints_the_status_and_returns_the_exit_code(self) -> None:
        write_run(self.results)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(report.main(["--results", str(self.results), "--out", str(self.out)]), 0)
        self.assertIn("status=ok", out.getvalue())
        write_run(self.results, rows=99)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(report.main(["--results", str(self.results), "--out", str(self.out)]), report.EXIT_NOT_RUN)


@unittest.skipUnless(DEPS, REASON)
class SealedPathIsolationTest(unittest.TestCase):
    """끝난 실행에 따로 돌리는 명령이다 — 실행 루프 · 학습 · 전략 · 다른 계산이 부르지 않는다."""

    def test_no_other_module_imports_the_report(self) -> None:
        root = Path(__file__).resolve().parents[1] / "src"
        users = []
        for path in root.rglob("*.py"):
            if path.name == "clv_distribution_report.py":
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names: list[str] = []
                if isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                if any(name.endswith("clv_distribution_report") for name in names):
                    users.append(str(path.relative_to(root)))
        self.assertEqual(users, [], "다른 모듈이 고객 가치 분포 보고 명령을 부른다")

    def test_the_report_loads_no_model_and_no_training_code(self) -> None:
        tree = ast.parse(Path(report.__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
            elif isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
        self.assertEqual({name for name in imported if name.startswith("src.")}, {"src.measurement.contracts"})


if __name__ == "__main__":
    unittest.main()
