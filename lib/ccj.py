"""ccj - manage tmux sessions, with cc-jobs job details.

The executable entry point is ``bin/ccj``.  Keep this module free of third-party
imports so the command runs on a stock macOS or Linux Python 3.
"""

import argparse
import curses
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

VERSION = "1.0.0"
UNIT = "\x1f"
NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]{0,63}$")
TIMESTAMP_RE = re.compile(r"^\d{8}-\d{6}$")
SHELLS = {
    "bash", "zsh", "sh", "dash", "fish", "ksh", "tcsh", "csh", "nu",
    "-bash", "-zsh", "-sh",
}


# ---------------------------------------------------------------------------
# tmux helpers


def tmux_prefix() -> List[str]:
    command = ["tmux"]
    socket = os.environ.get("CCJ_TMUX_SOCKET")
    if socket:
        command.extend(["-L", socket])
    return command


def run_tmux(args: List[object], timeout: int = 10):
    try:
        return subprocess.run(
            tmux_prefix() + [str(arg) for arg in args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def tmux_error(process) -> str:
    if process is None:
        return "tmux is not available"
    return (process.stderr or "").strip() or "tmux command failed"


def parse_int(value: object) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def current_session_id() -> Optional[str]:
    """Return the session ID of the tmux client that runs this process."""
    value = os.environ.get("TMUX")
    if not value:
        return None
    socket_name = os.environ.get("CCJ_TMUX_SOCKET")
    if socket_name:
        path = value.split(",", 1)[0]
        if os.path.basename(path) != socket_name:
            return None
    last = value.rsplit(",", 1)[-1]
    if last.isdigit():
        return "$" + last
    return None


# ---------------------------------------------------------------------------
# data model


@dataclass
class Pane:
    session_id: str
    window_index: int
    pane_index: int
    window_active: bool
    pane_active: bool
    command: str
    path: str
    start_path: str


@dataclass
class Job:
    base: str
    dir: Path
    worktree: Optional[Path]
    status: str
    manager: str
    brief: str
    summary: Optional[Path]


@dataclass
class Session:
    id: str
    name: str
    attached: int
    windows: int
    created: int
    activity: int
    command: str
    path: str
    start_path: str
    panes: List[Pane] = field(default_factory=list)
    job: Optional[Job] = None
    current: bool = False


# ---------------------------------------------------------------------------
# paths and job lookup


def ccjob_home() -> Path:
    value = os.environ.get("CCJOB_HOME")
    if value:
        return Path(value).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def is_shell(command: str) -> bool:
    return os.path.basename(command or "") in SHELLS


def worktree_base(path: str) -> Optional[str]:
    if not path:
        return None
    try:
        parts = Path(path).parts
    except (OSError, ValueError):
        return None
    for part in reversed(parts):
        if part.startswith("ccjob-") and len(part) > 6:
            return part[6:]
    return None


def worktree_root(session: Session, base: str) -> Optional[Path]:
    wanted = "ccjob-" + base
    for raw in (session.start_path, session.path):
        if not raw:
            continue
        try:
            current = Path(raw)
        except (OSError, ValueError):
            continue
        if not current.is_absolute():
            continue
        while True:
            if current.name == wanted:
                return current
            if current.parent == current:
                break
            current = current.parent
    return None


def newest_run(base: str) -> Optional[Path]:
    runs = ccjob_home() / "runs"
    if not runs.is_dir():
        return None
    prefix = base + "-"
    candidates: List[Path] = []
    try:
        entries = list(runs.iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.is_dir() or not entry.name.startswith(prefix):
            continue
        suffix = entry.name[len(prefix):]
        if TIMESTAMP_RE.match(suffix):
            candidates.append(entry)
    if not candidates:
        return None
    return max(candidates, key=lambda item: item.name)


def find_summary(session: Session, base: str) -> Optional[Path]:
    root = worktree_root(session, base)
    if root:
        path = root / "SUMMARY.md"
        if path.is_file():
            return path
    for raw in (session.start_path, session.path):
        if not raw:
            continue
        path = Path(raw) / "SUMMARY.md"
        if path.is_file():
            return path
    return None


def job_from_dir(base: str, job_dir: Path, session: Session) -> Job:
    status = read_text(job_dir / "status.txt")
    if not status:
        commands = [pane.command for pane in session.panes] or [session.command]
        status = "running" if any(not is_shell(cmd) for cmd in commands) else "finished"
    return Job(
        base=base,
        dir=job_dir,
        worktree=worktree_root(session, base),
        status=status,
        manager=read_text(job_dir / "manager.txt") or "-",
        brief=read_text(job_dir / "brief.txt"),
        summary=find_summary(session, base),
    )


def find_job(session: Session) -> Optional[Job]:
    bases: List[str] = []
    for raw in (session.path, session.start_path):
        base = worktree_base(raw)
        if base:
            bases.append(base)
            break
    if session.name.startswith("job-"):
        bases.append(session.name[4:])
    seen = set()
    for base in bases:
        if not base or base in seen:
            continue
        seen.add(base)
        job_dir = newest_run(base)
        if job_dir:
            return job_from_dir(base, job_dir, session)
    return None


def is_job_session(session: Session) -> bool:
    return session.job is not None or session.name.startswith("job-")


def session_state(session: Session) -> str:
    if session.job:
        state = session.job.status.strip().lower()
        if state.startswith("failed"):
            return "failed"
        if state in ("finished", "report sent", "report queued"):
            return "finished"
        if state:
            return state
    commands = [pane.command for pane in session.panes] or [session.command]
    if commands and all(is_shell(cmd) for cmd in commands):
        return "finished" if is_job_session(session) else "shell"
    return "running"


def age_text(created: int) -> str:
    if not created:
        return "-"
    seconds = max(0, int(time.time()) - created)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


# ---------------------------------------------------------------------------
# session listing


def list_panes() -> Dict[str, List[Pane]]:
    base_fields = [
        "#{session_id}",
        "#{window_index}",
        "#{pane_index}",
        "#{window_active}",
        "#{pane_active}",
        "#{pane_current_command}",
        "#{pane_current_path}",
    ]
    fields = base_fields + ["#{pane_start_path}"]
    process = run_tmux(["list-panes", "-a", "-F", UNIT.join(fields)])
    if not process or process.returncode != 0:
        fields = base_fields
        process = run_tmux(["list-panes", "-a", "-F", UNIT.join(fields)])
    if not process or process.returncode != 0:
        return {}
    panes: Dict[str, List[Pane]] = {}
    for line in process.stdout.splitlines():
        parts = line.split(UNIT)
        if len(parts) < 7:
            continue
        path = parts[6]
        start_path = parts[7] if len(parts) > 7 and parts[7] else path
        pane = Pane(
            session_id=parts[0],
            window_index=parse_int(parts[1]),
            pane_index=parse_int(parts[2]),
            window_active=parts[3] == "1",
            pane_active=parts[4] == "1",
            command=parts[5],
            path=path,
            start_path=start_path,
        )
        panes.setdefault(pane.session_id, []).append(pane)
    return panes


def best_pane(panes: List[Pane]) -> Optional[Pane]:
    if not panes:
        return None
    return max(panes, key=lambda pane: (pane.window_active, pane.pane_active))


def list_sessions() -> List[Session]:
    fields = [
        "#{session_id}",
        "#{session_name}",
        "#{session_attached}",
        "#{session_windows}",
        "#{session_created}",
        "#{session_activity}",
    ]
    process = run_tmux(["list-sessions", "-F", UNIT.join(fields)])
    if not process or process.returncode != 0:
        return []
    panes_by_session = list_panes()
    current = current_session_id()
    sessions: List[Session] = []
    for line in process.stdout.splitlines():
        parts = line.split(UNIT)
        if len(parts) < 5:
            continue
        session_id = parts[0]
        panes = panes_by_session.get(session_id, [])
        pane = best_pane(panes)
        session = Session(
            id=session_id,
            name=parts[1],
            attached=parse_int(parts[2]),
            windows=parse_int(parts[3]),
            created=parse_int(parts[4]),
            activity=parse_int(parts[5]) if len(parts) > 5 else 0,
            command=pane.command if pane else "",
            path=pane.path if pane else "",
            start_path=pane.start_path if pane else "",
            panes=panes,
            current=session_id == current,
        )
        session.job = find_job(session)
        sessions.append(session)
    return sessions


# ---------------------------------------------------------------------------
# actions


def validate_name(name: str) -> Tuple[bool, str]:
    if not name:
        return False, "The name is empty."
    if len(name) > 64:
        return False, "The name is longer than 64 characters."
    if not NAME_RE.match(name):
        return False, "Use letters, digits, underscore, and hyphen. Start with a letter, digit, or underscore."
    return True, ""


def rename_session(session_id: str, new_name: str) -> Tuple[bool, str]:
    process = run_tmux(["rename-session", "-t", session_id, new_name])
    if process and process.returncode == 0:
        return True, ""
    return False, tmux_error(process)


def kill_session(session_id: str) -> Tuple[bool, str]:
    process = run_tmux(["kill-session", "-t", session_id])
    if process and process.returncode == 0:
        return True, ""
    error = tmux_error(process)
    if "can't find session" in error.lower() or "no such session" in error.lower():
        return True, ""
    return False, error


def resolve_exact(name: str) -> List[Session]:
    return [session for session in list_sessions() if session.name == name]


def clean_sessions(dry_run: bool = False) -> int:
    sessions = list_sessions()
    targets = [
        session
        for session in sessions
        if is_job_session(session) and session_state(session) == "finished"
    ]
    if not targets:
        print("Nothing to close - no finished job sessions.")
        return 0
    for session in sorted(targets, key=lambda item: item.name.lower()):
        if dry_run:
            print(f"would close {session.name}")
            continue
        ok, error = kill_session(session.id)
        if ok:
            print(f"closed {session.name}")
        else:
            print(f"failed {session.name}: {error}", file=sys.stderr)
    return 0


# ---------------------------------------------------------------------------
# text and JSON output


def session_json(session: Session) -> dict:
    job = None
    if session.job:
        job = {
            "base": session.job.base,
            "dir": str(session.job.dir),
            "worktree": str(session.job.worktree) if session.job.worktree else None,
            "status": session.job.status,
            "manager": session.job.manager,
            "brief": session.job.brief,
            "summary": str(session.job.summary) if session.job.summary else None,
        }
    return {
        "id": session.id,
        "name": session.name,
        "attached": bool(session.attached),
        "attached_count": session.attached,
        "windows": session.windows,
        "created": session.created,
        "activity": session.activity,
        "age": age_text(session.created),
        "path": session.path,
        "start_path": session.start_path,
        "command": session.command,
        "state": session_state(session),
        "current": bool(session.current),
        "job": job,
    }


def format_table(sessions: List[Session], jobs_only: bool = False) -> str:
    rows = [
        session
        for session in sessions
        if not jobs_only or is_job_session(session)
    ]
    if not rows:
        return "No job sessions." if jobs_only else "No tmux sessions."
    rows.sort(key=lambda session: session.name.lower())
    headers = ("NAME", "KIND", "STATE", "ATT", "WIN", "AGE", "JOB", "MANAGER", "PATH")
    data: List[Tuple[str, ...]] = []
    for session in rows:
        path = session.path or "-"
        if len(path) > 50:
            path = "..." + path[-47:]
        data.append(
            (
                session.name,
                "job" if is_job_session(session) else "tmux",
                session_state(session),
                "cur" if session.current else ("yes" if session.attached else "-"),
                str(session.windows),
                age_text(session.created),
                session.job.base if session.job else "-",
                session.job.manager if session.job else "-",
                path,
            )
        )
    widths = [len(header) for header in headers]
    for row in data:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    lines = ["  ".join(header.ljust(widths[index]) for index, header in enumerate(headers))]
    for row in data:
        lines.append("  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row)))
    return "\n".join(lines)


def print_json(sessions: List[Session]) -> None:
    print(json.dumps([session_json(session) for session in sessions], indent=2))


# ---------------------------------------------------------------------------
# editor and pager


def editor_command() -> List[str]:
    for name in ("VISUAL", "EDITOR"):
        value = os.environ.get(name)
        if not value:
            continue
        parts = shlex.split(value)
        if parts and shutil.which(parts[0]):
            return parts
    for candidate in ("vi", "nano"):
        if shutil.which(candidate):
            return [candidate]
    return ["vi"]


def pager_command() -> List[str]:
    value = os.environ.get("PAGER")
    if value:
        parts = shlex.split(value)
        if parts and shutil.which(parts[0]):
            return parts
    if shutil.which("less"):
        return ["less", "-R", "+G"]
    if shutil.which("more"):
        return ["more"]
    return ["cat"]


def append_path(argv: List[str], path: Path) -> List[str]:
    if any("%s" in part for part in argv):
        return [part.replace("%s", str(path)) for part in argv]
    return argv + [str(path)]


# ---------------------------------------------------------------------------
# terminal UI


class TuiApp:
    def __init__(self, stdscr):
        self.stdscr = stdscr
        self.sessions: List[Session] = []
        self.cursor = 0
        self.offset = 0
        self.filter_text = ""
        self.message = ""
        self.auto = True
        self.selected_id: Optional[str] = None
        self.colors: Dict[str, int] = {}
        try:
            curses.set_escdelay(25)
        except (AttributeError, curses.error):
            pass
        self.setup_colors()
        self.reload()

    # -- setup -------------------------------------------------------------

    def setup_colors(self) -> None:
        if os.environ.get("NO_COLOR"):
            return
        try:
            if not curses.has_colors():
                return
            curses.start_color()
            try:
                curses.use_default_colors()
                background = -1
            except curses.error:
                background = curses.COLOR_BLACK
            curses.init_pair(1, curses.COLOR_CYAN, background)
            curses.init_pair(2, curses.COLOR_GREEN, background)
            curses.init_pair(3, curses.COLOR_RED, background)
            curses.init_pair(4, curses.COLOR_YELLOW, background)
            curses.init_pair(5, curses.COLOR_MAGENTA, background)
            self.colors = {
                "job": curses.color_pair(1),
                "ok": curses.color_pair(2),
                "bad": curses.color_pair(3),
                "warn": curses.color_pair(4),
                "current": curses.color_pair(5),
            }
        except curses.error:
            self.colors = {}

    def reload(self) -> None:
        old_id = self.selected_id
        self.sessions = list_sessions()
        self.sessions.sort(key=lambda session: (0 if session.job else 1, session.name.lower()))
        visible = self.visible()
        if old_id:
            for index, session in enumerate(visible):
                if session.id == old_id:
                    self.cursor = index
                    self.selected_id = old_id
                    return
        if visible:
            self.cursor = max(0, min(self.cursor, len(visible) - 1))
            self.selected_id = visible[self.cursor].id
        else:
            self.cursor = 0
            self.selected_id = None

    # -- selection ---------------------------------------------------------

    def visible(self) -> List[Session]:
        if not self.filter_text:
            return self.sessions
        needle = self.filter_text.lower()
        result = []
        for session in self.sessions:
            haystack = " ".join(
                [
                    session.name,
                    session.path or "",
                    session.command or "",
                    session.job.base if session.job else "",
                    session.job.manager if session.job else "",
                ]
            )
            if needle in haystack.lower():
                result.append(session)
        return result

    def selected(self) -> Optional[Session]:
        visible = self.visible()
        if not visible:
            return None
        self.cursor = max(0, min(self.cursor, len(visible) - 1))
        self.selected_id = visible[self.cursor].id
        return visible[self.cursor]

    def move(self, delta: int) -> None:
        visible = self.visible()
        if not visible:
            return
        self.cursor = max(0, min(len(visible) - 1, self.cursor + delta))
        self.selected_id = visible[self.cursor].id

    # -- drawing -----------------------------------------------------------

    def put(self, y: int, x: int, text: object, attr: int = 0) -> None:
        height, width = self.stdscr.getmaxyx()
        if y < 0 or y >= height or x < 0 or x >= width:
            return
        value = str(text).replace("\t", " ")
        if not value:
            return
        try:
            self.stdscr.addnstr(y, x, value, max(0, width - x - 1), attr)
        except curses.error:
            pass

    def draw(self) -> None:
        height, width = self.stdscr.getmaxyx()
        self.stdscr.erase()
        if height < 10 or width < 50:
            self.put(0, 0, "Terminal too small. Press q to quit.", curses.A_BOLD)
            self.stdscr.noutrefresh()
            curses.doupdate()
            return

        job_count = sum(1 for session in self.sessions if session.job)
        header = (
            f"ccj  tmux sessions  |  {len(self.sessions)} "
            f"{'session' if len(self.sessions) == 1 else 'sessions'}  "
            f"{job_count} {'job' if job_count == 1 else 'jobs'}"
            f"  |  auto {'on' if self.auto else 'off'}"
        )
        if self.filter_text:
            header += f"  |  filter: {self.filter_text}"
        self.put(0, 0, header, curses.A_BOLD | self.colors.get("job", 0))

        detail_height = 4 if height >= 22 else (2 if height >= 15 else 0)
        detail_top = height - 2 - detail_height
        table_top = 2
        table_height = max(0, detail_top - table_top)
        visible = self.visible()

        name_width = max(10, min(28, width // 4))
        job_width = max(8, min(20, width // 5))
        manager_width = 7 if width >= 90 else 0
        state_width = 9
        windows_width = 3 if width >= 70 else 0
        age_width = 4
        used = 2 + name_width + job_width + state_width + 3 + age_width + 6
        if manager_width:
            used += manager_width + 1
        if windows_width:
            used += windows_width + 1
        path_width = max(0, width - used - 1)

        header_parts = ["NAME".ljust(name_width), "JOB".ljust(job_width)]
        if manager_width:
            header_parts.append("MGR".ljust(manager_width))
        header_parts.append("STATE".ljust(state_width))
        header_parts.append("ATT".rjust(3))
        if windows_width:
            header_parts.append("WIN".rjust(3))
        header_parts.append("AGE".rjust(age_width))
        if path_width:
            header_parts.append("PATH")
        self.put(1, 0, "   " + " ".join(header_parts), curses.A_DIM)

        if not visible:
            self.put(table_top, 0, "No tmux sessions." if not self.filter_text else "No sessions match the filter.")
        if self.cursor < self.offset:
            self.offset = self.cursor
        if self.cursor >= self.offset + table_height:
            self.offset = max(0, self.cursor - table_height + 1)

        for index in range(self.offset, min(len(visible), self.offset + table_height)):
            session = visible[index]
            state = session_state(session)
            attached = "cur" if session.current else ("yes" if session.attached else "-")
            parts = [
                session.name[:name_width].ljust(name_width),
                (session.job.base if session.job else "-")[:job_width].ljust(job_width),
            ]
            if manager_width:
                parts.append((session.job.manager if session.job else "-")[:manager_width].ljust(manager_width))
            parts.append(state[:state_width].ljust(state_width))
            parts.append(attached.rjust(3))
            if windows_width:
                parts.append(str(session.windows).rjust(3))
            parts.append(age_text(session.created).rjust(age_width))
            if path_width:
                parts.append((session.path or "-")[:path_width])
            text = "  " + " ".join(parts)
            attributes = 0
            if session.current:
                attributes |= self.colors.get("current", curses.A_BOLD)
            if session.job:
                attributes |= self.colors.get("job", 0)
            if state == "failed":
                attributes |= self.colors.get("bad", 0)
            elif state in ("finished", "shell"):
                attributes |= curses.A_DIM
            if index == self.cursor:
                attributes |= curses.A_REVERSE
            y = table_top + (index - self.offset)
            self.put(y, 0, ">" if index == self.cursor else " ", attributes)
            self.put(y, 1, text, attributes)

        session = self.selected()
        if session and detail_height:
            y = detail_top
            if session.job:
                brief = session.job.brief.splitlines()[0] if session.job.brief else "-"
                lines = [
                    f"job: {session.job.dir}",
                    f"brief: {brief}",
                    f"status: {session.job.status}  manager: {session.job.manager}  worktree: {session.job.worktree or '-'}",
                    f"summary: {session.job.summary or '-'}",
                ]
            else:
                lines = [
                    "No cc-jobs job folder for this session.",
                    f"path: {session.path or '-'}  command: {session.command or '-'}",
                    "This session runs ccj." if session.current else "",
                    "",
                ]
            for offset, line in enumerate(lines[:detail_height]):
                self.put(y + offset, 0, line, curses.A_DIM)

        if self.message:
            self.put(height - 2, 0, self.message, self.colors.get("warn", 0))
        footer = "Enter attach  e edit  r rename  x close  X close menu  / filter  ? help  q quit"
        if width < 100:
            footer = "Enter attach  e edit  r rename  x/X close  / filter  ? help  q quit"
        self.put(height - 1, 0, footer, curses.A_DIM)
        self.stdscr.noutrefresh()
        curses.doupdate()

    # -- prompts -----------------------------------------------------------

    def prompt(self, label: str) -> str:
        height, width = self.stdscr.getmaxyx()
        if height < 4 or width < 10:
            return ""
        self.stdscr.timeout(-1)
        try:
            curses.curs_set(1)
        except curses.error:
            pass
        curses.echo()
        try:
            y = height - 2
            self.stdscr.move(y, 0)
            self.stdscr.clrtoeol()
            self.put(y, 0, label[: max(0, width - 2)])
            x = min(len(label), max(0, width - 2))
            self.stdscr.move(y, x)
            raw = self.stdscr.getstr(y, x, max(1, width - x - 1))
            return raw.decode("utf-8", "replace").strip()
        except curses.error:
            return ""
        finally:
            curses.noecho()
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            self.stdscr.timeout(2000 if self.auto else -1)

    def confirm(self, label: str) -> bool:
        return self.prompt(label + " [y/N] ").lower() in ("y", "yes")

    # -- external commands -------------------------------------------------

    def run_external(self, argv: List[str]) -> int:
        self.stdscr.timeout(-1)
        try:
            curses.def_prog_mode()
        except curses.error:
            pass
        curses.endwin()
        try:
            return subprocess.call(argv)
        except OSError as error:
            print(f"ccj: {error}", file=sys.stderr)
            return 127
        finally:
            try:
                curses.reset_prog_mode()
            except curses.error:
                pass
            self.stdscr.clear()
            self.stdscr.refresh()
            self.stdscr.timeout(2000 if self.auto else -1)

    # -- actions -----------------------------------------------------------

    def attach(self) -> None:
        session = self.selected()
        if not session:
            self.message = "No session is selected."
            return
        if session.id == current_session_id():
            self.message = "This is the current session."
            return
        if os.environ.get("TMUX"):
            process = run_tmux(["switch-client", "-t", session.id])
            if process and process.returncode == 0:
                self.message = f"Switched to {session.name}."
            else:
                self.message = f"Switch failed: {tmux_error(process)}"
            return
        code = self.run_external(tmux_prefix() + ["attach-session", "-t", session.id])
        if code == 0:
            self.message = f"Returned from {session.name}."
        else:
            self.message = f"Attach failed (exit {code})."
        self.reload()

    def edit(self) -> None:
        session = self.selected()
        if not session:
            self.message = "No session is selected."
            return
        if not session.job:
            self.message = "No cc-jobs job folder for this session."
            return
        job = session.job
        candidates = [
            ("brief.txt", job.dir / "brief.txt", False),
            ("prompt.txt", job.dir / "prompt.txt", False),
            ("SUMMARY.md", job.summary if job.summary else None, False),
            ("manager.txt", job.dir / "manager.txt", True),
            ("status.txt", job.dir / "status.txt", True),
            ("live.log", job.dir / "live.log", True),
            ("error.log", job.dir / "error.log", True),
            ("result.json", job.dir / "result.json", True),
            ("payload.json", job.dir / "payload.json", True),
        ]
        items = [
            (label, path, view)
            for label, path, view in candidates
            if path is not None and Path(path).is_file()
        ]
        if not items:
            self.message = "No job files found."
            return
        index = self.choose("Edit job file", [item[0] for item in items])
        if index is None:
            return
        label, path, view = items[index]
        command = pager_command() if view else editor_command()
        code = self.run_external(append_path(command, Path(path)))
        if code == 0:
            self.message = f"Closed {label}."
        else:
            self.message = f"The editor or pager exited with status {code}."
        self.reload()

    def choose(self, title: str, labels: List[str]) -> Optional[int]:
        if not labels:
            return None
        cursor = 0
        while True:
            height, width = self.stdscr.getmaxyx()
            self.stdscr.erase()
            self.put(0, 0, title, curses.A_BOLD | self.colors.get("job", 0))
            self.put(1, 0, "Up/Down move. Enter opens. Esc cancels.", curses.A_DIM)
            top = 3
            max_rows = max(1, height - top - 1)
            cursor = max(0, min(cursor, len(labels) - 1))
            offset = max(0, cursor - max_rows + 1)
            for index in range(offset, min(len(labels), offset + max_rows)):
                y = top + (index - offset)
                attributes = curses.A_REVERSE if index == cursor else 0
                self.put(y, 0, ("> " if index == cursor else "  ") + labels[index], attributes)
            self.put(height - 1, 0, "Enter open  Esc cancel", curses.A_DIM)
            self.stdscr.noutrefresh()
            curses.doupdate()
            self.stdscr.timeout(-1)
            key = self.stdscr.getch()
            if key in (curses.KEY_UP, ord("k")):
                cursor -= 1
            elif key in (curses.KEY_DOWN, ord("j")):
                cursor += 1
            elif key in (10, 13, curses.KEY_ENTER):
                self.stdscr.timeout(2000 if self.auto else -1)
                return cursor
            elif key in (27, ord("q")):
                self.stdscr.timeout(2000 if self.auto else -1)
                return None

    def rename(self) -> None:
        session = self.selected()
        if not session:
            self.message = "No session is selected."
            return
        new_name = self.prompt(f"New name for {session.name}: ")
        if not new_name:
            return
        ok, error = validate_name(new_name)
        if not ok:
            self.message = error
            return
        if new_name == session.name:
            self.message = "The name is unchanged."
            return
        if any(other.id != session.id and other.name == new_name for other in self.sessions):
            self.message = f"The name is already used: {new_name}"
            return
        if is_job_session(session):
            if not self.confirm("This is a cc-jobs job. Rename it anyway?"):
                self.message = "Rename cancelled."
                return
        ok, error = rename_session(session.id, new_name)
        if ok:
            self.message = f"Renamed {session.name} to {new_name}."
            self.selected_id = session.id
            self.reload()
        else:
            self.message = f"Rename failed: {error}"

    def close_one(self) -> None:
        session = self.selected()
        if not session:
            self.message = "No session is selected."
            return
        if not self.confirm(f"Close {session.name}?"):
            self.message = "Close cancelled."
            return
        self.kill_sessions([session])

    def kill_sessions(self, sessions: List[Session], current_confirmed: bool = False) -> None:
        if not sessions:
            self.message = "No sessions are ticked."
            return
        current = current_session_id()
        ordered = sorted(sessions, key=lambda session: (session.id == current, session.name.lower()))
        current_hit = any(session.id == current for session in ordered)
        if current_hit and not current_confirmed:
            answer = self.prompt("This closes the session that runs ccj. Type yes to continue: ")
            if answer.lower() != "yes":
                self.message = "Close cancelled."
                return
        killed = 0
        failed = 0
        for session in ordered:
            if session.id == current:
                curses.endwin()
                ok, error = kill_session(session.id)
                if ok:
                    print(f"Closed {session.name}. ccj exits now.")
                    sys.exit(0)
                print(f"Could not close {session.name}: {error}", file=sys.stderr)
                sys.exit(1)
            ok, error = kill_session(session.id)
            if ok:
                killed += 1
            else:
                failed += 1
        self.message = f"Closed {killed} {'session' if killed == 1 else 'sessions'}."
        if failed:
            self.message += f" {failed} failed."
        self.reload()

    def close_menu(self) -> None:
        sessions = list_sessions()
        if not sessions:
            self.message = "No tmux sessions."
            return
        sessions.sort(key=lambda session: (0 if session.job else 1, session.name.lower()))
        marked = set()
        cursor = 0
        while True:
            height, width = self.stdscr.getmaxyx()
            self.stdscr.erase()
            self.put(0, 0, "Close sessions - tick the sessions to close", curses.A_BOLD | self.colors.get("warn", 0))
            self.put(1, 0, "Space tick  a all  n none  Enter close  R refresh  Esc cancel", curses.A_DIM)
            top = 3
            max_rows = max(1, height - top - 3)
            cursor = max(0, min(cursor, len(sessions) - 1))
            offset = max(0, cursor - max_rows + 1)
            for index in range(offset, min(len(sessions), offset + max_rows)):
                session = sessions[index]
                mark = "[x]" if session.id in marked else "[ ]"
                tags = []
                if session.current:
                    tags.append("current")
                if session.attached:
                    tags.append("attached")
                if session.job:
                    tags.append("job")
                suffix = " (" + ", ".join(tags) + ")" if tags else ""
                text = f"{mark} {session.name}{suffix}  {session_state(session)}  {session.path or '-'}"
                attributes = curses.A_REVERSE if index == cursor else 0
                if session.current:
                    attributes |= self.colors.get("current", curses.A_BOLD)
                self.put(top + (index - offset), 0, text, attributes)
            self.put(height - 2, 0, f"{len(marked)} ticked. Enter closes the ticked sessions.", curses.A_DIM)
            self.stdscr.noutrefresh()
            curses.doupdate()
            self.stdscr.timeout(-1)
            key = self.stdscr.getch()
            if key in (curses.KEY_UP, ord("k")):
                cursor -= 1
            elif key in (curses.KEY_DOWN, ord("j")):
                cursor += 1
            elif key == ord(" "):
                session_id = sessions[cursor].id
                if session_id in marked:
                    marked.remove(session_id)
                else:
                    marked.add(session_id)
            elif key == ord("a"):
                marked = {session.id for session in sessions}
            elif key == ord("n"):
                marked.clear()
            elif key == ord("R"):
                sessions = list_sessions()
                sessions.sort(key=lambda session: (0 if session.job else 1, session.name.lower()))
                marked = {session_id for session_id in marked if any(s.id == session_id for s in sessions)}
                cursor = max(0, min(cursor, len(sessions) - 1))
            elif key in (10, 13, curses.KEY_ENTER):
                selected = [session for session in sessions if session.id in marked]
                if not selected:
                    self.message = "No sessions are ticked."
                    continue
                if not self.close_confirm(selected):
                    continue
                self.kill_sessions(
                    selected,
                    current_confirmed=any(session.id == current_session_id() for session in selected),
                )
                return
            elif key in (27, ord("q")):
                return

    def close_confirm(self, sessions: List[Session]) -> bool:
        height, width = self.stdscr.getmaxyx()
        self.stdscr.erase()
        current_hit = any(session.id == current_session_id() for session in sessions)
        attached = sum(1 for session in sessions if session.attached)
        count = len(sessions)
        self.put(
            0,
            0,
            f"Close {count} {'session' if count == 1 else 'sessions'}?",
            curses.A_BOLD | self.colors.get("bad", 0),
        )
        y = 2
        shown = 0
        for session in sessions:
            if y >= height - 4:
                break
            tags = []
            if session.current:
                tags.append("current")
            if session.attached:
                tags.append("attached")
            suffix = " (" + ", ".join(tags) + ")" if tags else ""
            self.put(y, 0, f"- {session.name}{suffix}")
            y += 1
            shown += 1
        if len(sessions) > shown:
            self.put(y, 0, f"- and {len(sessions) - shown} more")
            y += 1
        if attached:
            self.put(y, 0, "Closing an attached session detaches its clients.", self.colors.get("warn", 0))
            y += 1
        if current_hit:
            self.put(y, 0, "This includes the session that runs ccj. ccj will stop.", self.colors.get("bad", 0))
            y += 1
        prompt = (
            "Type yes and press Enter to close: "
            if current_hit
            else "Close these sessions? [y/N] "
        )
        self.stdscr.noutrefresh()
        curses.doupdate()
        answer = self.prompt(prompt)
        if current_hit:
            return answer.lower() == "yes"
        return answer.lower() in ("y", "yes")

    def help(self) -> None:
        height, width = self.stdscr.getmaxyx()
        lines = [
            "ccj - tmux session manager",
            "",
            "Up/Down, j/k   move",
            "Enter          attach or switch to the session",
            "e              edit the job files",
            "r              rename the session",
            "x              close the selected session",
            "X              close menu: tick sessions to close",
            "/              filter the list",
            "R              refresh now",
            "A              toggle auto refresh",
            "?              this help",
            "q              quit",
            "",
            "The list shows every tmux session on this server.",
            "Press any key to return.",
        ]
        self.stdscr.erase()
        for index, line in enumerate(lines):
            if index >= height - 1:
                break
            self.put(index, 0, line, curses.A_BOLD if index == 0 else 0)
        self.stdscr.noutrefresh()
        curses.doupdate()
        self.stdscr.timeout(-1)
        self.stdscr.getch()
        self.stdscr.timeout(2000 if self.auto else -1)

    def filter_prompt(self) -> None:
        self.filter_text = self.prompt("Filter (Enter clears): ")
        self.cursor = 0
        self.selected_id = None
        self.reload()

    # -- main loop ---------------------------------------------------------

    def run(self) -> None:
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        self.stdscr.timeout(2000 if self.auto else -1)
        while True:
            self.draw()
            try:
                key = self.stdscr.getch()
            except curses.error:
                continue
            if key == -1:
                if self.auto:
                    self.reload()
                continue
            if key in (curses.KEY_UP, ord("k")):
                self.move(-1)
            elif key in (curses.KEY_DOWN, ord("j")):
                self.move(1)
            elif key == curses.KEY_PPAGE:
                self.move(-10)
            elif key == curses.KEY_NPAGE:
                self.move(10)
            elif key == curses.KEY_HOME:
                self.cursor = 0
                self.move(0)
            elif key == curses.KEY_END:
                self.cursor = len(self.visible()) - 1
                self.move(0)
            elif key == ord("g"):
                self.cursor = 0
                self.move(0)
            elif key == ord("G"):
                self.cursor = len(self.visible()) - 1
                self.move(0)
            elif key in (10, 13, curses.KEY_ENTER):
                self.attach()
            elif key == ord("e"):
                self.edit()
            elif key == ord("r"):
                self.rename()
            elif key == ord("x"):
                self.close_one()
            elif key == ord("X"):
                self.close_menu()
            elif key == ord("/"):
                self.filter_prompt()
            elif key == ord("R"):
                self.reload()
                self.message = "Refreshed."
            elif key == ord("A"):
                self.auto = not self.auto
                self.message = f"Auto refresh {'on' if self.auto else 'off'}."
                self.stdscr.timeout(2000 if self.auto else -1)
            elif key == ord("?"):
                self.help()
            elif key == ord("q"):
                return
            elif key == 27:
                if self.filter_text:
                    self.filter_text = ""
                    self.cursor = 0
                    self.selected_id = None
                    self.reload()
                    self.message = "Filter cleared."
            elif key == curses.KEY_RESIZE:
                try:
                    curses.update_lines_cols()
                except curses.error:
                    pass
                self.stdscr.clear()


# ---------------------------------------------------------------------------
# command line


def run_tui() -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(format_table(list_sessions()))
        return 0
    if os.environ.get("TERM", "") in ("", "dumb"):
        print("ccj: the terminal type is not supported. Run ccj list.", file=sys.stderr)
        return 2
    try:
        curses.wrapper(lambda stdscr: TuiApp(stdscr).run())
    except KeyboardInterrupt:
        return 130
    except curses.error as error:
        print(f"ccj: the terminal UI failed: {error}", file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ccj",
        description="Manage tmux sessions. The UI lists every session, not only cc-jobs jobs.",
    )
    parser.add_argument("--socket", metavar="NAME", help="Use this tmux socket (-L NAME).")
    parser.add_argument("--json", action="store_true", help="Print JSON. Same as 'ccj list --json'.")
    parser.add_argument("--version", action="version", version=f"ccj {VERSION}")
    subparsers = parser.add_subparsers(dest="cmd")
    subparsers.add_parser("ui", help="Open the interactive session manager.")
    subparsers.add_parser("tui", help="Open the interactive session manager.")
    list_parser = subparsers.add_parser("list", help="List tmux sessions.")
    list_parser.add_argument("--json", action="store_true", help="Print JSON.")
    list_parser.add_argument("--jobs", action="store_true", help="List job sessions only.")
    jobs_parser = subparsers.add_parser("jobs", help="List job sessions only.")
    jobs_parser.add_argument("--json", action="store_true", help="Print JSON.")
    rename_parser = subparsers.add_parser("rename", help="Rename a session.")
    rename_parser.add_argument("old")
    rename_parser.add_argument("new")
    rename_parser.add_argument("--yes", action="store_true", help="Rename a job session without a warning.")
    close_parser = subparsers.add_parser("close", help="Close a session.")
    close_parser.add_argument("name")
    clean_parser = subparsers.add_parser("clean", help="Close finished job sessions.")
    clean_parser.add_argument("--dry-run", action="store_true", help="Show what would close.")
    return parser


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    if argv and argv[0] == "--list":
        argv[0] = "list"
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.socket:
        os.environ["CCJ_TMUX_SOCKET"] = args.socket
    command = args.cmd

    if command is None:
        if args.json:
            print_json(list_sessions())
            return 0
        return run_tui()

    if command in ("ui", "tui"):
        return run_tui()

    if command == "list":
        sessions = list_sessions()
        if args.jobs:
            sessions = [session for session in sessions if is_job_session(session)]
        if args.json:
            print_json(sessions)
        else:
            print(format_table(sessions))
        return 0

    if command == "jobs":
        sessions = [session for session in list_sessions() if is_job_session(session)]
        if args.json:
            print_json(sessions)
        else:
            print(format_table(sessions, jobs_only=True))
        return 0

    if command == "rename":
        sessions = list_sessions()
        matches = [session for session in sessions if session.name == args.old]
        if not matches:
            print(f"ccj: no session named {args.old}", file=sys.stderr)
            return 1
        if len(matches) > 1:
            print(f"ccj: more than one session is named {args.old}", file=sys.stderr)
            return 2
        session = matches[0]
        ok, error = validate_name(args.new)
        if not ok:
            print(f"ccj: {error}", file=sys.stderr)
            return 2
        if any(other.id != session.id and other.name == args.new for other in sessions):
            print(f"ccj: a session is already named {args.new}", file=sys.stderr)
            return 2
        if is_job_session(session) and not args.yes:
            print("ccj: this is a cc-jobs job. Use --yes to rename it.", file=sys.stderr)
            return 2
        ok, error = rename_session(session.id, args.new)
        if not ok:
            print(f"ccj: {error}", file=sys.stderr)
            return 1
        print(f"renamed {session.name} to {args.new}")
        return 0

    if command == "close":
        matches = resolve_exact(args.name)
        if not matches:
            print(f"ccj: no session named {args.name}", file=sys.stderr)
            return 1
        if len(matches) > 1:
            print(f"ccj: more than one session is named {args.name}", file=sys.stderr)
            return 2
        ok, error = kill_session(matches[0].id)
        if not ok:
            print(f"ccj: {error}", file=sys.stderr)
            return 1
        print(f"closed {args.name}")
        return 0

    if command == "clean":
        return clean_sessions(args.dry_run)

    parser.print_help()
    return 2
