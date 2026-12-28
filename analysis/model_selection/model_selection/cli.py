"""명령줄 진입점: 평가 표를 읽어 비교 결과를 출력하고, 원하면 파일로 저장한다."""

import argparse
import platform
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy
import sklearn

from model_selection.candidates import CANDIDATES
from model_selection.dataset import DatasetError, load_dataset
from model_selection.decision import decide
from model_selection.experiment import run_experiment
from model_selection.neural import NEURAL_CANDIDATES, describe_versions, missing_modules
from model_selection.protocol import BOOTSTRAP_SAMPLES, RANDOM_SEED
from model_selection.report import format_report

EXIT_OK = 0
EXIT_INPUT_ERROR = 2
EXIT_OUTPUT_ERROR = 3
EXIT_MISSING_PACKAGE = 4


def _git(*args: str) -> str | None:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=Path(__file__).parent,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return completed.stdout.strip()


def describe_environment() -> list[str]:
    """결과를 다시 만들 때 필요한 실행한 커밋·버전·시드."""
    commit = _git("rev-parse", "--short", "HEAD")
    commit_text = commit or "확인하지 못함"
    if commit and _git("status", "--porcelain"):
        commit_text += "(커밋하지 않은 변경 있음)"
    return [
        f"실행한 커밋: {commit_text}",
        f"Python {platform.python_version()}, scikit-learn {sklearn.__version__},"
        f" numpy {numpy.__version__}, 난수 시드 {RANDOM_SEED}",
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m model_selection", description="만차 예보 모델 비교"
    )
    parser.add_argument("--input", required=True, type=Path, metavar="CSV", help="평가 표")
    parser.add_argument("--output", type=Path, metavar="MD", help="결과를 저장할 마크다운 파일")
    parser.add_argument(
        "--neural",
        action="store_true",
        help="M5(신경망)·M6(TabPFN)도 비교한다. `uv run --group neural` 로 실행해야 한다",
    )
    parser.add_argument("--force", action="store_true", help="--output 파일이 있으면 덮어쓴다")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    out: Callable[[str], None] = print,
    bootstrap_samples: int = BOOTSTRAP_SAMPLES,
) -> int:
    # 윈도우 콘솔 기본 인코딩(cp949)이 쓰지 못하는 글자가 있어도 멈추지 않게 한다.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    if args.neural and (missing := missing_modules()):
        out(f"설치되지 않은 패키지: {', '.join(missing)}. `uv run --group neural` 로 실행한다")
        return EXIT_MISSING_PACKAGE
    if args.output is not None and args.output.resolve() == args.input.resolve():
        out("--output 이 --input 과 같다. 입력 표를 덮어쓰지 않게 다른 이름을 쓴다")
        return EXIT_INPUT_ERROR
    if args.output is not None and args.output.exists() and not args.force:
        out(f"결과 파일이 이미 있다: {args.output.name} (덮어쓰려면 --force)")
        return EXIT_INPUT_ERROR
    try:
        dataset = load_dataset(args.input)
    except DatasetError as exc:
        out(f"입력 오류: {exc}")
        return EXIT_INPUT_ERROR
    except (OSError, UnicodeDecodeError) as exc:
        out(f"입력 파일을 읽지 못했다: {args.input.name} ({type(exc).__name__})")
        return EXIT_INPUT_ERROR

    specs = CANDIDATES + NEURAL_CANDIDATES if args.neural else CANDIDATES
    environment = describe_environment()
    if args.neural:
        environment.append(describe_versions())
    result = run_experiment(dataset.rows, specs=specs, bootstrap_samples=bootstrap_samples)
    verdict = decide(result.candidates, result.period)
    report = format_report(dataset, result, verdict, environment, specs)
    out(report)
    if args.output is not None:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(report, encoding="utf-8")
        except OSError as exc:
            out(f"결과를 저장하지 못했다: {args.output.name} ({type(exc).__name__})")
            return EXIT_OUTPUT_ERROR
        out(f"저장: {args.output.name}")
    return EXIT_OK
