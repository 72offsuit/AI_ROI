"""Docker 빌드 컨텍스트에서 비밀값이 빠지는가 (#207 · PR #240 리뷰 R1).

`docker build .` 는 로컬 작업 폴더를 컨텍스트로 쓴다. `.gitignore` 는 커밋만 막으므로, 커밋하지
않는 비밀값(감사 로그 서명 키)은 `.dockerignore` 에도 같은 줄이 있어야 이미지에서 빠진다.

  checked   .gitignore 의 `.agent-team/_state/` 줄(키 · 락)이 .dockerignore 에 그대로 있다
  checked   .dockerignore 가 그 줄을 `!` 로 다시 넣지 않는다
  NOT       Docker 의 실제 매칭. 표준 라이브러리로는 Docker 패턴 규칙을 재현하지 않는다 —
            합성 컨텍스트 빌드로 1회 확인한 기록이 DR-207-python-runtime 의 조사한 것에 있다

`docker-compose.yml` (#231 · DR-231-compose-one-command) 도 여기서 본다 — 같은 패키징 소유다.

  checked   서비스가 pipeline · dashboard 둘이고, pipeline 은 main CLI `--mode full` 을 돈다
  checked   dashboard 는 pipeline 이 성공으로 끝난 뒤에 뜬다
  checked   호스트 경로를 붙이지 않는다(이름 있는 볼륨만) — Plan/ · data/hidden 이 컨테이너에 닿을 길이 없다
  checked   dashboard 에는 results 볼륨만, 읽기 전용으로 붙는다(DB-012 · DB-014)
  checked   볼륨이 붙는 자리를 Dockerfile 이 app 소유로 미리 만든다(새 볼륨이 그 소유를 물려받는다)
  checked   대시보드 포트는 3001(DB-002), 기본 규모는 설정 파일이 적은 스모크 규모와 같다
  checked   비밀값처럼 보이는 환경변수가 없다(SYS-001) · .env 가 커밋과 이미지에서 빠진다
  NOT       실제 `docker compose up`. CI 는 이미지를 빌드하지 않는다 — 실행 기록은 DR-231 의 조사한 것에 있다
            YAML 문법 전체. 표준 라이브러리만 쓰므로(의존성 없는 CI 잡) 이 파일이 쓰는 모양만 읽는다
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
STATE_PREFIX = ".agent-team/_state/"


def _patterns(path: Path) -> list[str]:
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


class TestStateSecretsLeaveTheImage(unittest.TestCase):
    def test_gitignored_state_files_are_dockerignored(self) -> None:
        secrets = [p for p in _patterns(REPO_ROOT / ".gitignore") if p.startswith(STATE_PREFIX)]
        # 빈 목록이면 아래 대조가 공허하게 통과한다 — 키 줄이 .gitignore 에서 사라진 것도 결함이다.
        self.assertIn(f"{STATE_PREFIX}*.audit-key", secrets)
        docker = _patterns(REPO_ROOT / ".dockerignore")
        missing = [p for p in secrets if p not in docker]
        self.assertEqual([], missing, ".gitignore 가 커밋에서 빼는 _state 파일이 이미지에는 들어간다")
        reincluded = [p for p in docker if p.startswith(f"!{STATE_PREFIX}") or p == "!.agent-team"]
        self.assertEqual([], reincluded)


COMPOSE = REPO_ROOT / "docker-compose.yml"
DOCKERFILE = REPO_ROOT / "Dockerfile"
EXPERIMENT_CONFIG = REPO_ROOT / "config" / "experiment_config.yaml"


def _compose_lines() -> list[str]:
    """주석 · 빈 줄을 뺀 줄. 값 안의 `#` 은 이 파일에 없다(있으면 아래 검사가 먼저 깨진다)."""
    lines = []
    for raw in COMPOSE.read_text(encoding="utf-8").splitlines():
        line = raw.split(" #", 1)[0].rstrip()
        if line.strip() and not line.lstrip().startswith("#"):
            lines.append(line)
    return lines


def _block(lines: list[str], key: str, indent: int) -> list[str]:
    """들여쓰기 `indent` 의 `key:` 아래에 속한 줄(더 깊은 들여쓰기)만 돌려준다."""
    head = " " * indent + key + ":"
    for i, line in enumerate(lines):
        if line == head:
            body = []
            for nxt in lines[i + 1:]:
                if len(nxt) - len(nxt.lstrip()) <= indent:
                    break
                body.append(nxt)
            return body
    return []


def _children(block: list[str], indent: int) -> list[str]:
    return [line.strip().rstrip(":") for line in block
            if len(line) - len(line.lstrip()) == indent and line.rstrip().endswith(":")]


def _items(block: list[str], key: str, indent: int) -> list[str]:
    """`key:` 아래의 `- 값` 목록(따옴표를 벗긴다)."""
    return [line.strip()[2:].strip().strip('"') for line in _block(block, key, indent)
            if line.strip().startswith("- ")]


class TestComposeFile(unittest.TestCase):
    """`docker compose up` 이 무엇을 붙이고 무엇을 안 붙이는가 — 파일만 읽어 확인한다."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.lines = _compose_lines()
        cls.services = _block(cls.lines, "services", 0)
        cls.pipeline = _block(cls.services, "pipeline", 2)
        cls.dashboard = _block(cls.services, "dashboard", 2)

    def test_services_are_pipeline_and_dashboard(self) -> None:
        self.assertEqual(["pipeline", "dashboard"], _children(self.services, 2))

    def test_only_keys_every_compose_version_reads(self) -> None:
        """최상위는 services · volumes 둘뿐이다 — `name:` 은 Compose v2 에서 생긴 키다(DR-231)."""
        top = [line.rstrip(":") for line in self.lines if not line.startswith(" ")]
        self.assertEqual(["services", "volumes"], top)

    def test_both_services_run_the_same_image(self) -> None:
        """이미지가 둘로 갈리면 화면이 읽는 코드와 결과를 쓴 코드가 달라질 수 있다."""
        for block in (self.pipeline, self.dashboard):
            self.assertIn("    image: airoi:local", block)
            self.assertEqual(["      context: ."], _block(block, "build", 4))

    def test_pipeline_runs_the_full_main_cli(self) -> None:
        command = _items(self.pipeline, "command", 4)
        self.assertEqual(["python", "src/main.py", "--mode", "full"], command[:4])
        self.assertIn("--customers", command)
        self.assertIn("--profile", command)

    def test_default_scale_is_the_documented_smoke_scale(self) -> None:
        command = _items(self.pipeline, "command", 4)
        customers = command[command.index("--customers") + 1]
        profile = command[command.index("--profile") + 1]
        got = (re.fullmatch(r"\$\{AIROI_CUSTOMERS:-(\d+)\}", customers),
               re.fullmatch(r"\$\{AIROI_PROFILE:-(\w+)\}", profile))
        self.assertTrue(all(got), f"규모는 환경변수 + 기본값 꼴이어야 한다: {customers} {profile}")
        smoke = f"--customers {got[0].group(1)} --profile {got[1].group(1)}"
        # 스모크 규모의 출처는 설정 파일의 안내 줄 하나다 — 거기서 바뀌면 여기도 따라 바꾼다.
        self.assertIn(smoke, EXPERIMENT_CONFIG.read_text(encoding="utf-8"),
                      "compose 기본 규모가 config/experiment_config.yaml 이 적은 스모크 규모와 다르다")

    def test_no_host_path_is_mounted(self) -> None:
        """호스트 폴더를 붙이면 Plan/ · data/hidden 이 컨테이너에 들어올 수 있다. 이름 있는 볼륨만 쓴다."""
        named = set(_children(_block(self.lines, "volumes", 0), 2))
        self.assertTrue(named)
        for service, block in (("pipeline", self.pipeline), ("dashboard", self.dashboard)):
            for mount in _items(block, "volumes", 4):
                source = mount.split(":", 1)[0]
                with self.subTest(service=service, mount=mount):
                    self.assertIn(source, named, "이름 있는 볼륨이 아니다(호스트 경로 · 익명 볼륨)")
        self.assertNotIn("Plan", " ".join(self.lines))
        self.assertEqual([], [line for line in self.lines if "bind" in line or "env_file" in line])

    def test_dashboard_only_reads_results(self) -> None:
        self.assertEqual(["results:/app/results:ro"], _items(self.dashboard, "volumes", 4))
        environment = _block(self.dashboard, "environment", 4)
        self.assertIn("      AIROI_RESULTS_DIR: /app/results", environment)

    def test_pipeline_writes_where_the_image_prepared_directories(self) -> None:
        """새 이름 있는 볼륨은 이미지의 그 자리 소유를 물려받는다 — Dockerfile 이 app 소유로 만들어 둔 자리여야 쓴다."""
        dockerfile = DOCKERFILE.read_text(encoding="utf-8")
        prepared = re.search(r"RUN mkdir -p ([^\\\n]+?)\s*\\\n\s*&& chown app:app ([^\n]+)", dockerfile)
        self.assertIsNotNone(prepared, "Dockerfile 의 디렉터리 준비 줄을 찾지 못했다")
        made, owned = set(prepared.group(1).split()), set(prepared.group(2).split())
        targets = [mount.split(":")[1] for mount in _items(self.pipeline, "volumes", 4)]
        self.assertEqual(["/app/results", "/app/data", "/app/models"], targets)
        for target in targets:
            name = target.removeprefix("/app/")
            with self.subTest(target=target):
                self.assertIn(name, made)
                self.assertIn(name, owned)
        self.assertRegex(dockerfile, r"(?m)^WORKDIR /app$")

    def test_dashboard_port_is_3001(self) -> None:
        self.assertEqual(["${AIROI_DASHBOARD_PORT:-3001}:3001"], _items(self.dashboard, "ports", 4))
        self.assertEqual([], _items(self.pipeline, "ports", 4), "pipeline 은 포트를 열지 않는다")

    def test_dashboard_starts_after_the_pipeline_succeeds(self) -> None:
        """화면이 뜰 때 결과가 있어야 한다 — pipeline 이 실패하면 화면도 뜨지 않는다(DR-231 안 A)."""
        depends = _block(self.dashboard, "depends_on", 4)
        self.assertEqual(["      pipeline:", "        condition: service_completed_successfully"], depends)

    def test_no_secret_looking_environment(self) -> None:
        suspicious = [line for line in self.lines
                      if re.search(r"(?i)(password|secret|token|api_?key|credential)", line)]
        self.assertEqual([], suspicious, "compose 에 비밀값처럼 보이는 줄이 있다(SYS-001)")

    def test_env_file_stays_out_of_git_and_the_image(self) -> None:
        """compose 는 루트의 .env 를 자동으로 읽는다 — 커밋도, 이미지에 굽는 것도 막는다."""
        for name in (".gitignore", ".dockerignore"):
            with self.subTest(file=name):
                patterns = _patterns(REPO_ROOT / name)
                self.assertIn(".env", patterns)
                self.assertIn(".env.*", patterns)
                self.assertNotIn("!.env", patterns)

    def test_reader_sees_a_violation(self) -> None:
        """음성 대조 — 호스트 경로를 붙인 합성 줄을 이 읽기 방식이 잡는가."""
        block = ["    volumes:", "      - ./Plan:/app/Plan", "      - results:/app/results:ro"]
        mounts = _items(block, "volumes", 4)
        self.assertEqual(["./Plan:/app/Plan", "results:/app/results:ro"], mounts)
        self.assertNotIn(mounts[0].split(":", 1)[0], {"results", "data", "models"})


if __name__ == "__main__":
    unittest.main()
