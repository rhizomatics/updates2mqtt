import datetime
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from re import Match
from urllib.parse import urlparse

import structlog

from updates2mqtt.helpers import ProcessResult, run_process

log = structlog.get_logger()

GIT_PULL_TIMEOUT = 300
GIT_LOCAL_TIMEOUT = 30
# Repo paths come from container settings, and the repo's own config is read by every git command,
# so switch off the config driven ways of running a program that these commands could reach.
# Command line config takes precedence over the repo's. Defence in depth, not a complete list.
GIT_HARDENING: tuple[str, ...] = (
    "protocol.ext.allow=never",
    "core.fsmonitor=false",
    "core.hooksPath=/dev/null",
)


GIT_ERRORS_HELP = "https://updates2mqtt.rhizomatics.org.uk/local_builds/#git-errors-in-the-log"
DUBIOUS_OWNERSHIP_RE = re.compile(r"detected dubious ownership in repository at '(?P<repo>.+)'")
# repo path and reason, for failures already warned of
reported_failures: set[tuple[Path, str]] = set()


def git_command(git_path: Path, repo_path: Path, *args: str) -> list[str]:
    """Argument list for a git command in a repo, never a shell string, as the path isn't trusted

    The repo is marked safe for this command only, rather than in the global git config, since it's
    usually owned by a different user to the one Updates2MQTT runs as
    """
    cmd: list[str] = [str(git_path), "-c", f"safe.directory={repo_path.resolve()}"]
    for setting in GIT_HARDENING:
        cmd.extend(("-c", setting))
    cmd.extend(args)
    return cmd


def git_failure(error: Exception) -> str:
    """Git's own explanation, e.g. `fatal: not a git repository`, which the exception's message leaves out"""
    if isinstance(error, subprocess.CalledProcessError):
        reason: str = (error.stderr or "").strip().partition("\n")[0]
        return f"{reason or 'no reason given'} (exit code {error.returncode})"
    return str(error)


def report_git_failure(repo_path: Path, error: Exception, action: str) -> None:
    """Warn that a repo can't be read, and what to do about it, once for each reason

    Several git commands are run in each repo at every scan, and usually all fail for the same reason
    """
    reason: str = git_failure(error)
    if (repo_path, reason) in reported_failures:
        log.debug("GIT still unable to read repo at %s: %s", repo_path, reason, action=action)
        return
    reported_failures.add((repo_path, reason))
    if m := DUBIOUS_OWNERSHIP_RE.search(reason):
        log.warning(
            "GIT %s is in the repo at %s, which belongs to another user, so git won't read it and updates can't be found. "
            "To allow it, set GIT_CONFIG_COUNT=1, GIT_CONFIG_KEY_0=safe.directory and GIT_CONFIG_VALUE_0=%s "
            "in the environment of Updates2MQTT, see %s",
            repo_path,
            m.group("repo"),
            m.group("repo"),
            GIT_ERRORS_HELP,
            action=action,
        )
    else:
        log.warning(
            "GIT Unable to read repo at %s, so updates can't be found: %s, see %s",
            repo_path,
            reason,
            GIT_ERRORS_HELP,
            action=action,
        )


def git_repo_allowed(repo_path: Path, roots: Sequence[str] | None) -> bool:
    """Whether a repo is inside one of the allowed root directories, any repo being allowed if none are set"""
    if not roots:
        return True
    try:
        resolved: Path = repo_path.resolve()
        return any(resolved.is_relative_to(Path(root).resolve()) for root in roots)
    except (OSError, ValueError) as e:
        log.warning("GIT Unable to check repo path %s: %s", repo_path, e, action="git_repo_allowed")
        return False


def git_iso_timestamp(repo_path: Path, git_path: Path) -> str | None:
    result = None
    try:
        # argument list from git_command, never a shell, with only the repo path coming from configuration
        result = subprocess.run(  # nosec B603
            git_command(git_path, repo_path, "log", "-1", "--format=%cI", "--no-show-signature"),
            cwd=repo_path,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            check=True,
            timeout=GIT_LOCAL_TIMEOUT,
        )
        # round-trip the iso format for pythony consistency
        return datetime.datetime.fromisoformat(result.stdout.strip()).isoformat()
    except subprocess.CalledProcessError as cpe:
        report_git_failure(repo_path, cpe, action="git_iso_timestamp")
    except Exception as e:
        log.error(
            "GIT Unable to parse timestamp at %s - %s: %s",
            repo_path,
            result.stdout if result else "<NO RESULT>",
            e,
            action="git_iso_timestamp",
        )
    return None


def git_local_digest(repo_path: Path, git_path: Path) -> str | None:
    result = None
    try:
        # argument list from git_command, never a shell, with only the repo path coming from configuration
        result = subprocess.run(  # nosec B603
            git_command(git_path, repo_path, "rev-parse", "HEAD"),
            cwd=repo_path,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            check=True,
            timeout=GIT_LOCAL_TIMEOUT,
        )
        if result.returncode == 0:
            log.debug("Local git rev-parse", action="git_local_digest", path=repo_path, version=result.stdout.strip())
            return result.stdout.strip()[:15]
    except subprocess.CalledProcessError as cpe:
        report_git_failure(repo_path, cpe, action="git_local_digest")
    except Exception as e:
        log.error(
            "GIT Unable to retrieve version at %s - %s: %s",
            repo_path,
            result.stdout if result else "<NO RESULT>",
            e,
            action="git_local_digest",
        )
    return None


def git_remote_url(repo_path: Path, git_path: Path) -> str | None:
    """URL of the repo's default remote, as configured, without contacting it

    May hold credentials, so pass it through `repo_url_key` before logging or comparing it
    """
    try:
        # argument list from git_command, never a shell, with only the repo path coming from configuration
        result = subprocess.run(  # nosec B603
            git_command(git_path, repo_path, "ls-remote", "--get-url"),
            cwd=repo_path,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            check=True,
            timeout=GIT_LOCAL_TIMEOUT,
        )
        return result.stdout.strip() or None
    except subprocess.CalledProcessError:
        # no remote configured, or not a git repo, both normal enough not to warn about
        log.debug("GIT No remote URL at %s", repo_path, action="git_remote_url")
    except Exception as e:
        log.warning("GIT Unable to retrieve remote URL at %s: %s", repo_path, e, action="git_remote_url")
    return None


# scp-like git remote syntax, e.g. git@github.com:owner/repo.git
SCP_REMOTE_RE = re.compile(r"^(?:[^@/]+@)?(?P<host>[^:/]+):(?P<path>(?!/).+)$")


def repo_url_key(url: str | None) -> str | None:
    """Comparable form of a repo URL, host and path, with scheme, user, credentials, port and `.git` removed

    So https, ssh and scp-like remotes for the same repo match, e.g. `github.com/rhizomatics/updates2mqtt`
    """
    if not url:
        return None
    url = url.strip()
    host: str | None
    path: str
    if "://" in url:
        parsed = urlparse(url)
        host, path = parsed.hostname, parsed.path
    elif m := SCP_REMOTE_RE.match(url):
        host, path = m.group("host"), m.group("path")
    else:
        return None
    path = path.split("#", 1)[0].strip("/").removesuffix(".git").strip("/")
    if not host or not path:
        return None
    return f"{host.lower()}/{path.lower()}"


def git_check_update_available(repo_path: Path, git_path: Path, timeout: int = 120) -> int:
    result = None
    try:
        # check if remote repo ahead, status is still worth having if the fetch fails, e.g. when offline
        fetched = subprocess.run(  # nosec B603
            git_command(git_path, repo_path, "fetch"),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            cwd=repo_path,
            timeout=timeout,
        )
        if fetched.returncode != 0:
            log.debug("GIT fetch failed", action="git_check", path=repo_path, returncode=fetched.returncode)
        # argument list from git_command, never a shell, with only the repo path coming from configuration
        result = subprocess.run(  # nosec B603
            git_command(git_path, repo_path, "status", "-uno"),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=True,
            cwd=repo_path,
            timeout=timeout,
        )
        if result.returncode == 0:
            count_match: Match[str] | None = re.search(
                r"Your branch is behind.*by (\d+) commit", result.stdout, flags=re.MULTILINE
            )
            if count_match and count_match.groups():
                log.debug(
                    "Local git repo update available: %s (%s)",
                    count_match.group(1),
                    result.stdout.strip(),
                    action="git_check",
                    path=repo_path,
                )
                return int(count_match.group(1))
            log.debug(
                "Local git repo no update available", action="git_check", path=repo_path, status=result.stdout.strip()
            )
            return 0

        log.debug(
            "No git update available",
            action="git_check",
            path=repo_path,
            returncode=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
        )
    except subprocess.CalledProcessError as cpe:
        report_git_failure(repo_path, cpe, action="git_check")
    except Exception as e:
        log.warning(
            "GIT Unable to check status at %s - %s: %s",
            repo_path,
            result.stdout if result else "<NO RESULT>",
            e,
            action="git_check",
        )
    return 0


async def git_pull(repo_path: Path, git_path: Path) -> bool:
    log.info("GIT Pulling git at %s", repo_path, action="git_pull")
    result: ProcessResult = await run_process(
        git_command(git_path, repo_path, "pull"), cwd=repo_path, timeout=GIT_PULL_TIMEOUT
    )
    if result.ok:
        log.info("GIT pull at %s successful", repo_path, action="git_pull")
        return True
    log.warning(
        "GIT pull at %s failed: %s",
        repo_path,
        result.returncode,
        action="git_pull",
        stdout=result.stdout,
        stderr=result.stderr,
    )
    return False
