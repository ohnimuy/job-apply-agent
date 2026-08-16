"""구직 지원 자동화 에이전트 CLI.

전형적인 하루 사용 흐름:

    python cli.py setup-profile          # 최초 1회 (또는 프로필 업데이트하고 싶을 때)
    python cli.py login wanted           # 최초 1회 (또는 세션 만료됐을 때)

    python cli.py add-jd --url "https://www.wanted.co.kr/wd/12345"
    python cli.py add-jd --text "여기에 JD 텍스트 붙여넣기"
    python cli.py add-jd --image ./screenshot.png

    python cli.py list                   # 오늘 쌓인 초안들 확인
    python cli.py approve-batch          # drafted 전부를 approved로 (배치 승인)
    python cli.py run-executor           # 기본은 dry-run (제출 버튼은 안 누름)
    python cli.py run-executor --live    # 실제로 제출까지 진행

run-executor는 승인된 항목이 있는 플랫폼마다 별도 에이전트(PlatformAgent)를
병렬로 띄웁니다. 예를 들어 원티드와 사람인에 각각 승인된 건이 있으면 두
플랫폼이 동시에 처리됩니다 (순차로 하나씩 도는 게 아님). --platform으로
특정 플랫폼만 골라서 돌릴 수도 있습니다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

load_dotenv()

app = typer.Typer(add_completion=False, help=__doc__)
console = Console()


@app.command("setup-profile")
def setup_profile_cmd():
    """마스터 프로필을 대화형으로 만들거나 갱신합니다."""
    from src.setup_profile import run_interview

    run_interview()


@app.command("login")
def login_cmd(platform: str = typer.Argument(..., help="예: wanted")):
    """플랫폼에 수동으로 로그인하고 세션을 저장합니다 (비밀번호는 저장 안 함)."""
    from src.agents.executor import login

    login(platform)


@app.command("add-jd")
def add_jd_cmd(
    url: Optional[str] = typer.Option(None, help="JD 페이지 URL"),
    text: Optional[str] = typer.Option(None, help="JD 본문을 직접 붙여넣기"),
    image: Optional[str] = typer.Option(None, help="JD 캡처 이미지 파일 경로"),
    platform: Optional[str] = typer.Option(None, help="플랫폼 힌트 (예: wanted). 안 주면 자동 추정"),
):
    """JD 하나를 분석해서 초안을 만들고 대기열에 넣습니다 (아직 지원은 안 나감)."""
    if not any([url, text, image]):
        console.print("[red]--url, --text, --image 중 하나는 줘야 합니다.[/red]")
        raise typer.Exit(1)

    from src.graph import run_ingest

    jd_input = {"url": url, "raw_text": text, "image_path": image, "platform_hint": platform}
    jd_input = {k: v for k, v in jd_input.items() if v is not None}

    result_state = run_ingest(jd_input)
    fit = result_state["fit_analysis"]
    console.print(
        f"\n[bold]{result_state.get('queue_item_id')}[/bold] 큐에 추가됨 "
        f"(fit_score={fit['fit_score']})"
    )
    console.print(f"이유: {fit['reasoning']}")
    if fit["gaps"]:
        console.print(f"[yellow]부족한 부분: {fit['gaps']}[/yellow]")


@app.command("list")
def list_cmd(
    status: Optional[str] = typer.Option(None, help="drafted/approved/submitted/failed/skipped"),
    platform: Optional[str] = typer.Option(None, help="특정 플랫폼만 보기 (예: wanted)"),
):
    """대기열 상태를 표로 봅니다."""
    from src import queue_store

    items = queue_store.list_items(status=status, platform=platform)
    if not items:
        console.print("항목이 없습니다.")
        return

    table = Table(show_lines=False)
    for col in ["id", "status", "platform", "company", "job_title", "fit_score", "created_at"]:
        table.add_column(col)
    for item in items:
        table.add_row(
            item["id"],
            item["status"],
            item["platform"],
            item["company"],
            item["job_title"],
            str(item["fit_score"]),
            item["created_at"][:19],
        )
    console.print(table)


@app.command("approve-batch")
def approve_batch_cmd(
    ids: Optional[list[str]] = typer.Option(None, "--id", help="특정 id만 승인 (안 주면 drafted 전부)")
):
    """drafted 상태 항목들을 approved로 바꿉니다. 이게 배치 승인 게이트입니다."""
    from src import queue_store

    approved = queue_store.approve_batch(ids)
    console.print(f"승인됨: {approved} ({len(approved)}건)")


@app.command("skip")
def skip_cmd(ids: list[str] = typer.Argument(..., help="지원 안 할 항목 id들")):
    """이 건들은 지원하지 않고 skipped로 표시합니다."""
    from src import queue_store

    queue_store.skip_items(ids)
    console.print(f"건너뜀: {ids}")


@app.command("run-executor")
def run_executor_cmd(
    live: bool = typer.Option(False, "--live", help="실제로 제출 버튼까지 누름 (기본은 dry-run)"),
    headed: bool = typer.Option(False, "--headed", help="브라우저 창을 보면서 진행"),
    resume_file: Optional[str] = typer.Option(None, help="첨부할 이력서 파일 경로 (PDF 등)"),
    platform: Optional[list[str]] = typer.Option(
        None, "--platform", help="특정 플랫폼만 처리 (안 주면 승인된 항목이 있는 플랫폼 전부, 병렬로)"
    ),
):
    """approved 상태 항목들을 플랫폼별 병렬 에이전트로 지원합니다."""
    from src.graph import run_executor

    if live:
        console.print(
            "[bold red]--live 모드입니다. 실제로 지원이 제출됩니다.[/bold red] "
            "먼저 dry-run 결과 스크린샷(./data/screenshots)을 확인했나요?"
        )
        confirm = typer.confirm("계속 진행할까요?")
        if not confirm:
            raise typer.Exit(0)

    cycle_results = run_executor(
        platforms=platform, resume_file_path=resume_file, dry_run=not live, headless=not headed
    )

    if not cycle_results:
        console.print("승인된(approved) 항목이 있는 플랫폼이 없습니다. 먼저 `approve-batch`를 실행하세요.")
        return

    table = Table(title="플랫폼별 실행 결과 (병렬 처리됨)")
    for col in ["platform", "processed", "succeeded", "failed"]:
        table.add_column(col)
    total_ok, total_all = 0, 0
    for cr in cycle_results:
        table.add_row(cr["platform"], str(cr["processed"]), str(cr["succeeded"]), str(cr["failed"]))
        total_ok += cr["succeeded"]
        total_all += cr["processed"]
    console.print(table)
    console.print(f"\n전체: {total_ok}/{total_all} 성공 ({len(cycle_results)}개 플랫폼 병렬 처리)")


if __name__ == "__main__":
    app()
