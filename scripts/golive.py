#!/usr/bin/env python3
"""Take The Bazaar from a fresh clone to a live shop on this PC.

This follows the setup guide (Tailscale Funnel on your own PC) one step at a
time and does every part a script can do: checking and installing the tools,
filling in .env, writing compose.override.yml, building and starting the
stack, opening it to the internet, making you the admin, setting the phone
app's GitHub variables, building the APK and setting up backups.

Some things only you can do, like creating the Supabase project, clicking the
link in the sign-up email or setting prices in the admin console. For those
the script tells you exactly what to do and waits, or with --yes it moves on
and lists them at the end.

Every step checks first whether it's already done, so running it again is
safe and only picks up what's left.

    python scripts/golive.py               run everything that isn't done yet
    python scripts/golive.py --dry-run     show what it would do, change nothing
    python scripts/golive.py --list        list the steps
    python scripts/golive.py --only start,funnel
    python scripts/golive.py --from admin
    python scripts/golive.py backup        one database backup (used by the weekly task)
    python scripts/golive.py role you@example.com seller
                                           give an account a role: customer, seller or admin

Only the Python standard library is used. Python 3.9 or newer.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"
OVERRIDE_FILE = ROOT / "compose.override.yml"
STATE_FILE = ROOT / ".golive.json"
APP_JSON = ROOT / "mobile" / "app.json"

IS_WINDOWS = os.name == "nt"
IS_MAC = sys.platform == "darwin"

SERVICES = ["api", "worker", "search", "web", "portal", "hub", "redis", "caddy"]
APP_VARIABLES = ["EXPO_PUBLIC_API_URL", "EXPO_PUBLIC_SUPABASE_URL", "EXPO_PUBLIC_SUPABASE_ANON_KEY"]
SIGNING_SECRETS = [
    "ANDROID_KEYSTORE_BASE64",
    "ANDROID_KEYSTORE_PASSWORD",
    "ANDROID_KEY_ALIAS",
    "ANDROID_KEY_PASSWORD",
]
BACKUP_TASK = "Bazaar weekly backup"
NAIROBI = "-1.2864,36.8172"

# Values from .env.example that mean "not filled in yet".
PLACEHOLDERS = ("example.com", "xxxxxxxx", "YOUR-DB-PASSWORD", "[YOUR-PASSWORD]")


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

if IS_WINDOWS:
    os.system("")  # turns on colour codes in the Windows console

_COLOUR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _paint(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOUR else text


def say(text: str = "") -> None:
    print(f"    {text}" if text else "")


def ok(text: str) -> None:
    print(f"    {_paint('32', 'ok')}    {text}")


def did(text: str) -> None:
    print(f"    {_paint('32', 'done')}  {text}")


def warn(text: str) -> None:
    print(f"    {_paint('33', 'note')}  {text}")


def bad(text: str) -> None:
    print(f"    {_paint('31', 'fail')}  {text}")


def would(text: str) -> None:
    print(f"    {_paint('36', 'would')} {text}")


def you(text: str) -> None:
    print(f"    {_paint('35', 'you')}   {text}")


def heading(n: int, total: int, step: "Step") -> None:
    print()
    print(_paint("1", f"[{n}/{total}] {step.name}: {step.title}"))


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------


class Result:
    DONE = "done"            # did it now
    ALREADY = "already done"
    YOURS = "needs you"      # waiting on something only you can do; the run carries on
    STOP = "stopped"         # later steps can't work until this is sorted
    SKIPPED = "skipped"      # you chose not to

    def __init__(self, status: str, note: str = "", todo: list[str] | None = None):
        self.status = status
        self.note = note
        self.todo = todo or []


def done(note: str = "") -> Result:
    return Result(Result.DONE, note)


def already(note: str = "") -> Result:
    return Result(Result.ALREADY, note)


def yours(note: str, todo: list[str]) -> Result:
    return Result(Result.YOURS, note, todo)


def stop(note: str, todo: list[str] | None = None) -> Result:
    return Result(Result.STOP, note, todo or [])


def skipped(note: str = "") -> Result:
    return Result(Result.SKIPPED, note)


# --------------------------------------------------------------------------
# Context: options, saved state, helpers for commands and questions
# --------------------------------------------------------------------------


class Ctx:
    def __init__(self, args: argparse.Namespace):
        self.dry = args.dry_run
        self.yes = args.yes or not sys.stdin.isatty()
        self.port = args.port
        self.rebuild = args.rebuild
        self.args = args
        self.state = self._load_state()
        self.repo = args.repo or self._guess_repo()

    # -- saved answers (nothing secret goes in here) --

    def _load_state(self) -> dict:
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def remember(self, key: str, value) -> None:
        self.state[key] = value
        if not self.dry:
            STATE_FILE.write_text(json.dumps(self.state, indent=2) + "\n", encoding="utf-8")

    # -- commands --

    def run(self, cmd: list[str], *, check: bool = True, quiet: bool = False,
            capture: bool = False, input_text: str | None = None,
            env: dict | None = None, changes: bool = True,
            timeout: float | None = None) -> subprocess.CompletedProcess:
        """Run a command from the repo folder.

        changes=False marks a read-only check, which still runs in a dry run.
        Anything else is only printed in a dry run.
        """
        shown = " ".join(_quote(c) for c in cmd)
        if self.dry and changes:
            would(f"run: {shown}")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if not quiet:
            say(f"$ {shown}")
        full_env = None
        if env:
            full_env = dict(os.environ)
            full_env.update(env)
        try:
            proc = subprocess.run(
                cmd, cwd=ROOT, env=full_env, text=True,
                input=input_text,
                stdout=subprocess.PIPE if capture else None,
                stderr=subprocess.PIPE if capture else None,
                encoding="utf-8" if capture or input_text is not None else None,
                errors="replace" if capture or input_text is not None else None,
                timeout=timeout,
            )
        except FileNotFoundError:
            proc = subprocess.CompletedProcess(cmd, 127, "", f"{cmd[0]} not found")
        except subprocess.TimeoutExpired:
            proc = subprocess.CompletedProcess(cmd, 124, "", "timed out")
        if check and proc.returncode != 0:
            raise CommandFailed(shown, proc)
        return proc

    def output(self, cmd: list[str], timeout: float = 60) -> tuple[int, str]:
        """Run a read-only command and return its exit code and output."""
        p = self.run(cmd, check=False, quiet=True, capture=True, changes=False, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    # -- questions --

    def ask(self, question: str, default: str = "") -> str:
        if self.yes or self.dry:
            return default
        hint = f" [{default}]" if default else ""
        try:
            answer = input(f"    ? {question}{hint}: ").strip()
        except EOFError:
            return default
        return answer or default

    def confirm(self, question: str, default: bool = False) -> bool:
        if self.yes or self.dry:
            return default
        hint = "Y/n" if default else "y/N"
        try:
            answer = input(f"    ? {question} [{hint}]: ").strip().lower()
        except EOFError:
            return default
        if not answer:
            return default
        return answer.startswith("y")

    def wait_for_you(self, what: str) -> bool:
        """Pause while you do something by hand. False if you'd rather skip."""
        if self.yes or self.dry:
            return False
        try:
            answer = input(f"    ? {what} Press Enter when it's done, or type s to skip for now: ")
        except EOFError:
            return False
        return answer.strip().lower() not in ("s", "skip")

    # -- GitHub --

    def _guess_repo(self) -> str:
        try:
            url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT,
                                 capture_output=True, text=True).stdout.strip()
        except OSError:
            url = ""
        m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url)
        return m.group(1) if m else "s-rakim/Art1"


class CommandFailed(Exception):
    def __init__(self, shown: str, proc: subprocess.CompletedProcess):
        super().__init__(f"{shown} exited with {proc.returncode}")
        self.proc = proc


def _quote(arg: str) -> str:
    """Only for showing a command. The command itself is passed as a list."""
    if IS_WINDOWS:
        return subprocess.list2cmdline([arg])
    import shlex
    return shlex.quote(arg)


def which(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    extra = {
        "tailscale": [
            r"C:\Program Files\Tailscale\tailscale.exe",
            "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
        ],
        "gh": [r"C:\Program Files\GitHub CLI\gh.exe"],
        "git": [r"C:\Program Files\Git\cmd\git.exe"],
        "docker": [r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"],
    }.get(name, [])
    if name == "keytool":
        java_home = os.environ.get("JAVA_HOME")
        if java_home:
            extra.append(str(Path(java_home) / "bin" / ("keytool.exe" if IS_WINDOWS else "keytool")))
        if IS_WINDOWS:
            for base in (r"C:\Program Files\Eclipse Adoptium", r"C:\Program Files\Java"):
                extra.extend(str(p) for p in sorted(Path(base).glob("*/bin/keytool.exe"), reverse=True)
                             if Path(base).is_dir())
    for path in extra:
        if Path(path).is_file():
            return path
    return None


def http_get(url: str, *, headers: dict | None = None, timeout: float = 10) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "bazaar-golive", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as e:
        return 0, str(getattr(e, "reason", e))


def http_send(method: str, url: str, body: dict, headers: dict) -> tuple[int, str]:
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={
        "User-Agent": "bazaar-golive", "Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as e:
        return 0, str(getattr(e, "reason", e))


# --------------------------------------------------------------------------
# .env reading and writing. Edits lines in place so comments and order stay.
# --------------------------------------------------------------------------


def read_env(path: Path = ENV_FILE) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*([A-Z0-9_]+)=(.*)$", line)
        if m:
            values[m.group(1)] = m.group(2).strip()
    return values


def write_env(updates: dict[str, str], path: Path = ENV_FILE) -> None:
    text = path.read_text(encoding="utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    left = dict(updates)
    for i, line in enumerate(lines):
        m = re.match(r"\s*([A-Z0-9_]+)=", line)
        if m and m.group(1) in left:
            lines[i] = f"{m.group(1)}={left.pop(m.group(1))}"
    for key, value in left.items():
        lines.append(f"{key}={value}")
    path.write_text(newline.join(lines) + newline, encoding="utf-8", newline="")


def is_unset(value: str | None) -> bool:
    return not value or any(p in value for p in PLACEHOLDERS)


def supabase_ref(url: str) -> str:
    m = re.match(r"https://([a-z0-9]+)\.supabase\.co/?$", url or "")
    return m.group(1) if m else ""


def check_database_url(url: str) -> tuple[str, list[str]]:
    """Tidy the session pooler line and say what's wrong with it, if anything."""
    problems = []
    url = url.strip().strip('"').strip("'")
    # A password with @ : / ? # % or spaces breaks the line unless it's
    # percent-encoded. Do that here so nobody has to reset their password.
    m = re.match(r"(postgres(?:ql)?://)([^:/@]+):(.*)@([^@\s]+:\d+/.*)$", url)
    if m and (m.group(3) != urllib.parse.quote(urllib.parse.unquote(m.group(3)), safe="")):
        password = urllib.parse.quote(urllib.parse.unquote(m.group(3)), safe="")
        url = f"{m.group(1)}{m.group(2)}:{password}@{m.group(4)}"
    if url and "sslmode=" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    if re.search(r"\s", url):
        problems.append("there's a space in it. The whole line has to be one piece, with no spaces")
    if not re.match(r"postgres(ql)?://", url):
        problems.append("it should start with postgresql://")
    if "YOUR-" in url.upper() and "PASSWORD" in url.upper():
        problems.append("it still says YOUR-PASSWORD. Put your real database password there, with no brackets")
    elif "[" in url or "]" in url:
        problems.append("the square brackets around the password need to go")
    if ":6543/" in url:
        problems.append("that's the transaction pooler (6543). Copy the Session pooler line, port 5432")
    elif ":5432/" not in url:
        problems.append("it should use port 5432 (the Session pooler)")
    try:
        parts = urllib.parse.urlsplit(url)
        user = parts.username or ""
        if parts.hostname and parts.hostname.startswith("db.") and "pooler" not in parts.hostname:
            problems.append("that's the direct connection, which needs IPv6. Copy the Session pooler line")
        elif user and not user.startswith("postgres."):
            problems.append("the user should look like postgres.<project code>")
        if url.count("@") > 1:
            problems.append("the password has an @ in it, which breaks the line. "
                            "Reset it to letters and numbers in Supabase")
    except ValueError:
        problems.append("the line doesn't read as a database address. "
                        "If the password has symbols like @ # / ? % or :, reset it to letters and numbers")
    return url, problems


# --------------------------------------------------------------------------
# The steps, in the order of the setup guide
# --------------------------------------------------------------------------


class Step:
    def __init__(self, name: str, title: str, fn):
        self.name, self.title, self.fn = name, title, fn


def compose_version_ok(text: str) -> tuple[bool, str]:
    m = re.search(r"v?(\d+)\.(\d+)(?:\.(\d+))?", text)
    if not m:
        return False, "unknown"
    major, minor = int(m.group(1)), int(m.group(2))
    version = m.group(0).lstrip("v")
    return (major, minor) >= (2, 24), version


INSTALLERS = {
    # tool: (winget id, brew command, where to get it by hand)
    "git": ("Git.Git", ["brew", "install", "git"], "https://git-scm.com/downloads"),
    "docker": ("Docker.DockerDesktop", ["brew", "install", "--cask", "docker"],
               "https://www.docker.com/products/docker-desktop"),
    "tailscale": ("Tailscale.Tailscale", ["brew", "install", "--cask", "tailscale"],
                  "https://tailscale.com/download"),
    "gh": ("GitHub.cli", ["brew", "install", "gh"], "https://cli.github.com"),
    "keytool": ("EclipseAdoptium.Temurin.17.JDK", ["brew", "install", "--cask", "temurin@17"],
                "https://adoptium.net (Temurin 17)"),
}


def install(ctx: Ctx, tool: str) -> bool:
    """Install a tool with winget (Windows) or Homebrew (Mac). True if it ran."""
    winget_id, brew, manual = INSTALLERS[tool]
    if IS_WINDOWS and which("winget"):
        cmd = ["winget", "install", "--id", winget_id, "-e",
               "--accept-source-agreements", "--accept-package-agreements"]
    elif IS_MAC and which("brew"):
        cmd = brew
    else:
        you(f"Install {tool} from {manual}, then run this script again.")
        return False
    if ctx.yes and not ctx.dry:
        you(f"{tool} isn't installed. Run this without --yes to install it, or get it from {manual}")
        return False
    if not ctx.dry and not ctx.confirm(f"{tool} isn't installed. Install it now with {cmd[0]}?", True):
        return False
    proc = ctx.run(cmd, check=False)
    return proc.returncode == 0


def step_tools(ctx: Ctx) -> Result:
    """Git, Docker with Compose 2.24 or newer, and Tailscale. The GitHub CLI is optional."""
    missing, restart_needed = [], False
    for tool, label in (("git", "Git"), ("docker", "Docker"), ("tailscale", "Tailscale")):
        if which(tool):
            ok(f"{label} is installed")
            continue
        if install(ctx, tool) and not ctx.dry:
            if which(tool):
                did(f"installed {label}")
                if tool == "docker":
                    restart_needed = True
                continue
            # Windows only puts new programs on the PATH for new terminals.
            did(f"installed {label}. Open a new terminal so it can be found")
            restart_needed = True
            continue
        missing.append(label)

    docker = which("docker")
    if docker:
        code, out = ctx.output([docker, "compose", "version", "--short"])
        if code == 0:
            good, version = compose_version_ok(out)
            if good:
                ok(f"Docker Compose {version}")
            else:
                bad(f"Docker Compose {version} is too old. compose.override.yml needs 2.24 or newer")
                missing.append("a newer Docker Desktop")
        else:
            warn("couldn't read the Docker Compose version (is Docker Desktop running?)")

    if which("gh"):
        ok("GitHub CLI is installed (used for the phone app steps)")
    else:
        warn("GitHub CLI isn't installed. Without it the phone app steps are done by hand on github.com")
        if not ctx.yes and not ctx.dry and ctx.confirm("Install the GitHub CLI so the script can do them?", True):
            if install(ctx, "gh"):
                did("installed the GitHub CLI. Open a new terminal before running this script again")

    if missing:
        return stop("missing: " + ", ".join(missing),
                    [f"Install {m} (see section 3 of the setup guide), then run this again" for m in missing])
    if restart_needed:
        return stop("new programs were installed",
                    ["Restart the PC (Docker Desktop asks for it), open Docker Desktop once and accept its terms, "
                     "then open a new terminal and run this script again"])
    return already()


def docker_cmd() -> list[str]:
    return [which("docker") or "docker"]


def compose() -> list[str]:
    return docker_cmd() + ["compose"]


def step_docker(ctx: Ctx) -> Result:
    """Docker Desktop has to be running before anything can be built."""
    code, _ = ctx.output(docker_cmd() + ["info"], timeout=30)
    if code == 0:
        return already("Docker engine is running")
    if ctx.dry:
        would("start Docker Desktop and wait for the engine")
        return done()
    started = False
    if IS_WINDOWS:
        exe = Path(r"C:\Program Files\Docker\Docker\Docker Desktop.exe")
        if exe.exists():
            say("starting Docker Desktop")
            subprocess.Popen([str(exe)], cwd=str(exe.parent))
            started = True
    elif IS_MAC:
        say("starting Docker Desktop")
        started = subprocess.run(["open", "-a", "Docker"]).returncode == 0
    if started:
        for _ in range(60):
            time.sleep(3)
            if ctx.output(docker_cmd() + ["info"], timeout=30)[0] == 0:
                return done("Docker engine is running")
    return stop("Docker engine isn't running",
                ["Open Docker Desktop and wait until it says Engine running. If it complains about WSL, "
                 "run `wsl --update` in an administrator PowerShell and restart"])


def tailscale_status(ctx: Ctx) -> dict:
    ts = which("tailscale")
    if not ts:
        return {}
    code, out = ctx.output([ts, "status", "--json"])
    try:
        return json.loads(out[out.index("{"):]) if "{" in out else {}
    except ValueError:
        return {}


def step_tailscale(ctx: Ctx) -> Result:
    """Signed in, MagicDNS and HTTPS certificates on, and the PC's .ts.net address."""
    ts = which("tailscale")
    if not ts:
        return stop("Tailscale isn't installed", ["Install Tailscale (step tools)"])
    status = tailscale_status(ctx)
    if status.get("BackendState") != "Running":
        if ctx.dry:
            would(f"run: {ts} up   (signs this PC in to Tailscale)")
            return done()
        if ctx.yes:
            return stop("Tailscale isn't signed in",
                        ["Open Tailscale from the Start menu (or menu bar) and sign in, then run this again"])
        say("Tailscale isn't signed in yet. A sign-in page opens in your browser.")
        ctx.run([ts, "up"], check=False)
        status = tailscale_status(ctx)
        if status.get("BackendState") != "Running":
            return stop("Tailscale isn't signed in",
                        ["Open Tailscale from the Start menu (or menu bar) and sign in, then run this again"])
        did("signed in to Tailscale")

    address = (status.get("Self", {}).get("DNSName") or "").rstrip(".").lower()
    magic = status.get("CurrentTailnet", {}).get("MagicDNSEnabled", bool(status.get("MagicDNSSuffix")))
    certs = status.get("CertDomains") or []
    todo = []
    if not magic:
        todo.append("In login.tailscale.com/admin > DNS, turn on MagicDNS")
    if not certs:
        todo.append("In login.tailscale.com/admin > DNS, under HTTPS Certificates, click Enable HTTPS")
    if todo:
        for t in todo:
            you(t)
        if ctx.wait_for_you("Do that in the Tailscale admin page."):
            status = tailscale_status(ctx)
            address = (status.get("Self", {}).get("DNSName") or "").rstrip(".").lower()
            certs = status.get("CertDomains") or []
        if not certs:
            return stop("Tailscale HTTPS certificates aren't on yet", todo)

    if not address.endswith(".ts.net"):
        return stop("couldn't read this PC's Tailscale address",
                    ["Check the Machines page at login.tailscale.com/admin for a name ending in .ts.net"])
    old = ctx.state.get("address")
    ctx.remember("address", address)
    ok(f"your address is {address}")
    if old and old != address:
        warn(f"it was {old} last time. The .env, Supabase and phone app steps will be redone for the new one")
    return already() if old == address else done()


def site_address(ctx: Ctx) -> str:
    return ctx.state.get("address") or read_env().get("SITE_DOMAIN", "")


def step_env(ctx: Ctx) -> Result:
    """Make .env from .env.example, generate the two keys and fill in every line the guide lists."""
    if not ENV_FILE.exists():
        stray = ROOT / ".env.txt"
        if stray.exists():
            if ctx.dry:
                would("rename .env.txt to .env (Notepad added .txt)")
            else:
                stray.rename(ENV_FILE)
                did("renamed .env.txt to .env (Notepad added .txt)")
        elif ctx.dry:
            would("copy .env.example to .env")
        else:
            shutil.copyfile(ENV_EXAMPLE, ENV_FILE)
            did("copied .env.example to .env")
    env = read_env() if ENV_FILE.exists() else read_env(ENV_EXAMPLE)
    updates: dict[str, str] = {}

    # The site itself.
    address = ctx.state.get("address", "")
    if address and env.get("SITE_DOMAIN") != address:
        updates["SITE_DOMAIN"] = address
    elif is_unset(env.get("SITE_DOMAIN")):
        return stop("don't know this PC's address yet", ["Run the tailscale step first"])

    if is_unset(env.get("ACME_EMAIL")):
        email = ctx.args.admin_email or ctx.state.get("admin_email") or ctx.ask("Your email address")
        if email:
            updates["ACME_EMAIL"] = email
            ctx.remember("admin_email", email)
    currency = env.get("CURRENCY", "")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        updates["CURRENCY"] = currency.upper() if re.fullmatch(r"[A-Za-z]{3}", currency) else "KES"
    if env.get("TIME_ZONE", "UTC") == "UTC":
        updates["TIME_ZONE"] = ctx.ask("Time zone for dates in the portal", "Africa/Nairobi")
    if env.get("MAP_CENTER") in (None, "", "5.6037,-0.1870"):
        updates["MAP_CENTER"] = ctx.ask("Where maps open, as latitude,longitude", NAIROBI)

    # The two random keys from section 7. Python makes them, no openssl needed.
    if not env.get("PORTAL_SECRET_KEY"):
        updates["PORTAL_SECRET_KEY"] = secrets.token_hex(32)
    if not env.get("PAYMENT_WEBHOOK_TOKEN"):
        updates["PAYMENT_WEBHOOK_TOKEN"] = secrets.token_hex(24)

    # The five Supabase values from section 6.
    supa_needed = (is_unset(env.get("SUPABASE_URL")) or not env.get("SUPABASE_ANON_KEY")
                   or not env.get("SUPABASE_SERVICE_ROLE_KEY") or is_unset(env.get("DATABASE_URL")))
    if supa_needed:
        say("")
        you("This part needs your Supabase project (section 6 of the setup guide). If you haven't made one:")
        say("  supabase.com > New project, name it bazaar, generate a password with only letters and numbers,")
        say("  and copy the password somewhere safe. Then paste the values below as you find them.")
        say("")
    if is_unset(env.get("SUPABASE_URL")):
        url = ctx.ask("Project URL (Project Settings > Data API), like https://abcd.supabase.co").rstrip("/")
        if url:
            updates["SUPABASE_URL"] = url
    if not env.get("SUPABASE_ANON_KEY"):
        key = ctx.ask("anon public key (API Keys > Legacy tab, starts eyJ) or publishable key (sb_publishable_)")
        if key:
            updates["SUPABASE_ANON_KEY"] = key
    if not env.get("SUPABASE_SERVICE_ROLE_KEY"):
        key = ctx.ask("service_role key (same tab, click Reveal) or secret key (sb_secret_)")
        if key:
            updates["SUPABASE_SERVICE_ROLE_KEY"] = key
    if supa_needed and not env.get("SUPABASE_JWT_SECRET"):
        key = ctx.ask("Legacy JWT secret (Project Settings > JWT Keys). Press Enter if the project uses the new signing keys")
        if key:
            updates["SUPABASE_JWT_SECRET"] = key
    db_now = env.get("DATABASE_URL", "")
    if is_unset(db_now) or check_database_url(db_now)[1]:
        if not is_unset(db_now):
            for p in check_database_url(db_now)[1]:
                bad(f"DATABASE_URL in .env: {p}")
            say("Paste the line again, fixed. Your password goes where [YOUR-PASSWORD] was, with no brackets.")
        url = ctx.ask("Session pooler line (Connect > Session pooler), with your password in place of [YOUR-PASSWORD]")
        if url and not re.match(r"postgres(ql)?://", url):
            # Only the password was pasted. Put it into the line we already have.
            m = re.match(r"(postgres(?:ql)?://[^:/@]+:).*@([^@\s]+:\d+/.*)$", db_now or "")
            if m:
                url = m.group(1) + urllib.parse.quote(url, safe="") + "@" + m.group(2)
        if url:
            updates["DATABASE_URL"] = url

    # Check the result before writing anything.
    merged = {**env, **updates}
    problems = []
    if merged.get("DATABASE_URL") and not is_unset(merged["DATABASE_URL"]):
        fixed, db_problems = check_database_url(merged["DATABASE_URL"])
        if fixed != merged["DATABASE_URL"]:
            updates["DATABASE_URL"] = merged["DATABASE_URL"] = fixed
        problems += [f"DATABASE_URL: {p}" for p in db_problems]
        user = urllib.parse.urlsplit(fixed).username or "" if not db_problems else ""
        ref = supabase_ref(merged.get("SUPABASE_URL", ""))
        if ref and user.startswith("postgres.") and user.split(".", 1)[1] != ref:
            problems.append("DATABASE_URL is for a different project than SUPABASE_URL")
    if merged.get("SUPABASE_URL") and not is_unset(merged["SUPABASE_URL"]) and not supabase_ref(merged["SUPABASE_URL"]):
        problems.append("SUPABASE_URL should look like https://abcdefghijkl.supabase.co")
    anon, service = merged.get("SUPABASE_ANON_KEY", ""), merged.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if anon and not (anon.startswith("eyJ") or anon.startswith("sb_publishable_")):
        problems.append("SUPABASE_ANON_KEY should start with eyJ or sb_publishable_")
    if service and not (service.startswith("eyJ") or service.startswith("sb_secret_")):
        problems.append("SUPABASE_SERVICE_ROLE_KEY should start with eyJ or sb_secret_")
    if anon and anon == service:
        problems.append("the anon key and the service role key are the same. Copy the service_role one again")

    if ctx.yes and not ctx.dry:
        for key, label in (("TIME_ZONE", "time zone"), ("MAP_CENTER", "map centre")):
            if key in updates:
                warn(f"used the default {label}, {updates[key]}. Change {key} in .env if the shop isn't there")
    if updates:
        names = ", ".join(updates)
        if ctx.dry:
            would(f"write to .env: {names}")
        else:
            write_env(updates)
            did(f"wrote to .env: {names}")
    if not ctx.dry and not IS_WINDOWS and ENV_FILE.exists():
        ENV_FILE.chmod(0o600)

    still_empty = [k for k in ("SITE_DOMAIN", "ACME_EMAIL", "DATABASE_URL", "SUPABASE_URL",
                               "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY")
                   if is_unset(merged.get(k))]
    if still_empty or problems:
        for p in problems:
            bad(p)
        todo = [f"Fill in {k} in .env (or run this again to be asked)" for k in still_empty] + problems
        return stop("the .env file isn't finished", todo)
    for p in ("Keep a copy of .env somewhere private, off the PC (a USB stick is fine). It holds your passwords.",):
        warn(p)
    return done() if updates else already(".env is filled in")


def step_supabase_auth(ctx: Ctx) -> Result:
    """Tell Supabase the shop's address so sign-up emails link back to it."""
    address = site_address(ctx)
    env = read_env()
    ref = supabase_ref(env.get("SUPABASE_URL", ""))
    site_url, redirect = f"https://{address}", f"https://{address}/**"
    if ctx.state.get("supabase_auth_for") == address:
        return already(f"Site URL and redirect are set for {address}")

    token = os.environ.get("SUPABASE_ACCESS_TOKEN", "")
    if not token and not ctx.yes and not ctx.dry and ref:
        say("The script can set this for you with a Supabase access token. Make one at")
        say("supabase.com/dashboard/account/tokens. It's only used now and isn't saved anywhere.")
        token = ctx.ask("Access token (press Enter to do it by hand instead)")

    if token and ref:
        api = f"https://api.supabase.com/v1/projects/{ref}/config/auth"
        auth = {"Authorization": f"Bearer {token}"}
        code, body = http_get(api, headers=auth)
        if code == 200:
            current = json.loads(body)
            allowed = [u for u in (current.get("uri_allow_list") or "").split(",") if u]
            if current.get("site_url") == site_url and redirect in allowed:
                ctx.remember("supabase_auth_for", address)
                return already("Supabase already has the right Site URL and redirect")
            if redirect not in allowed:
                allowed.append(redirect)
            if ctx.dry:
                would(f"set Supabase Site URL to {site_url} and add {redirect} to the redirect URLs")
                return done()
            code, body = http_send("PATCH", api, {"site_url": site_url, "uri_allow_list": ",".join(allowed)}, auth)
            if code in (200, 201):
                ctx.remember("supabase_auth_for", address)
                if current.get("external_email_enabled") is False:
                    warn("email sign-in is off in Supabase. Turn it on under Authentication > Sign In / Providers > Email")
                did(f"Site URL is {site_url}, and {redirect} is a redirect URL")
                return done()
        bad(f"Supabase answered {code}: {body[:200]}")
        say("Doing it by hand instead:")

    todo = [
        f"Supabase > Authentication > URL Configuration: set Site URL to {site_url} and save",
        f"Under Redirect URLs, Add URL: {redirect} (the two stars matter) and save",
        "Authentication > Sign In / Providers > Email: leave email sign-in and Confirm email on",
    ]
    for t in todo:
        you(t)
    if ctx.wait_for_you("Do that in the Supabase dashboard."):
        ctx.remember("supabase_auth_for", address)
        return done()
    return yours("Supabase doesn't know the shop's address yet", todo)



GMAIL_TODO = [
    "Turn on 2-Step Verification for the Gmail account at myaccount.google.com/security",
    "Make an app password at myaccount.google.com/apppasswords (name it Bazaar). Copy the 16 letters",
    "Supabase > Authentication > Emails > SMTP Settings: switch on Enable custom SMTP",
    "Sender email and Username: the Gmail address. Sender name: the shop's name",
    "Host: smtp.gmail.com  Port: 587  Password: the app password (not your normal Gmail password). Save",
    "Authentication > Rate Limits: raise 'emails sent per hour' to 100 and save",
]


def step_smtp(ctx: Ctx) -> Result:
    """Send sign-up and sign-in emails through Gmail instead of Supabase's rate-limited mailer."""
    env = read_env()
    ref = supabase_ref(env.get("SUPABASE_URL", ""))
    if ctx.state.get("smtp_for") and ctx.state.get("smtp_for") == ref:
        return already(f"emails go out through {ctx.state.get('smtp_user', 'your SMTP account')}")

    token = os.environ.get("SUPABASE_ACCESS_TOKEN", "")
    api = f"https://api.supabase.com/v1/projects/{ref}/config/auth"
    if token and ref:
        code, body = http_get(api, headers={"Authorization": f"Bearer {token}"})
        if code == 200 and json.loads(body).get("smtp_host"):
            current = json.loads(body)
            ctx.remember("smtp_for", ref)
            ctx.remember("smtp_user", current.get("smtp_user") or current.get("smtp_admin_email") or "")
            return already(f"Supabase already sends through {current['smtp_host']}")

    say("Supabase's own mailer sends about two emails an hour, so confirmation links stop arriving")
    say("after the first couple of sign-ups. Gmail with an app password lifts that to ~500 a day.")
    say("Make the app password first: turn on 2-Step Verification, then visit")
    say("myaccount.google.com/apppasswords. It's typed here hidden, sent to Supabase once, and not saved.")
    if ctx.dry:
        would("set Supabase's SMTP to smtp.gmail.com:587 and raise the email rate limit to 100 an hour")
        return done()

    if not token and not ctx.yes and ref:
        token = ctx.ask("Supabase access token from supabase.com/dashboard/account/tokens "
                        "(press Enter to do it by hand instead)")
    gmail = ""
    if token and ref and not ctx.yes:
        gmail = ctx.ask("Gmail address to send from", ctx.state.get("smtp_user") or env.get("ACME_EMAIL", ""))
    app_password = ""
    if gmail:
        try:
            app_password = getpass.getpass("    ? Gmail app password (16 letters, hidden): ").replace(" ", "")
        except (EOFError, KeyboardInterrupt):
            app_password = ""

    if token and ref and gmail and app_password:
        name = env.get("STORE_NAME") or env.get("NEXT_PUBLIC_STORE_NAME") or "The Bazaar"
        settings = {
            "smtp_admin_email": gmail,
            "smtp_user": gmail,
            "smtp_pass": app_password,
            "smtp_host": "smtp.gmail.com",
            "smtp_port": "587",
            "smtp_sender_name": name,
            "smtp_max_frequency": 30,
            "rate_limit_email_sent": 100,
        }
        code, body = http_send("PATCH", api, settings, {"Authorization": f"Bearer {token}"})
        app_password = ""
        settings.pop("smtp_pass")
        if code in (200, 201):
            ctx.remember("smtp_for", ref)
            ctx.remember("smtp_user", gmail)
            did(f"Supabase now sends from {gmail} through Gmail, up to 100 emails an hour")
            say("Try it: sign up on the shop with a new email address and the link should arrive in a minute.")
            return done()
        bad(f"Supabase answered {code}: {body[:200]}")
        say("Doing it by hand instead:")

    for t in GMAIL_TODO:
        you(t)
    if ctx.wait_for_you("Do that in Google and the Supabase dashboard."):
        ctx.remember("smtp_for", ref)
        return done()
    return yours("confirmation emails still go through Supabase's rate-limited mailer", GMAIL_TODO)

OVERRIDE_TEMPLATE = """\
# Tailscale Funnel handles https, so Caddy serves plain http on port {port}.
# Written by scripts/golive.py. Delete it when you move off Tailscale.
services:
  caddy:
    environment:
      SITE_DOMAIN: ":80"
    ports: !override ["{port}:80"]
"""


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def step_override(ctx: Ctx) -> Result:
    """compose.override.yml, so Tailscale does https and Caddy listens on one local port."""
    wanted = OVERRIDE_TEMPLATE.format(port=ctx.port)
    if OVERRIDE_FILE.exists():
        current = OVERRIDE_FILE.read_text(encoding="utf-8")
        if f'!override ["{ctx.port}:80"]' in current and '":80"' in current:
            return already(f"compose.override.yml is there (port {ctx.port})")
        if "golive.py" not in current:
            warn("compose.override.yml was written by hand. Replacing it with the script's version")
    elif port_in_use(ctx.port):
        return stop(f"something else is already using port {ctx.port}",
                    [f"Run again with a free port, e.g. --port {ctx.port + 1}"])
    if ctx.dry:
        would(f"write compose.override.yml (Caddy on port {ctx.port})")
        return done()
    OVERRIDE_FILE.write_text(wanted, encoding="utf-8")
    did(f"wrote compose.override.yml (Caddy on port {ctx.port})")
    return done()


def step_config(ctx: Ctx) -> Result:
    """Ask Docker to read .env and both compose files. It says nothing when all is well."""
    if ctx.dry and not ENV_FILE.exists():
        would("check the settings with docker compose config -q once .env exists")
        return done()
    code, out = ctx.output(compose() + ["config", "-q"])
    if code == 0:
        return already("Docker can read every setting")
    for line in out.strip().splitlines()[-5:]:
        bad(line)
    empty = []
    for name in re.findall(r"required variable (\w+)|\b(\w+)\b variable is not set|set (\w+) in \.env", out):
        name = next(n for n in name if n)
        if name not in empty:
            empty.append(name)
    if empty:
        hints = [f"{name} in .env is empty. Fill it in, or run this again to be asked" for name in empty]
    elif "yaml" in out or "reset" in out:
        hints = ["Check the spacing in compose.override.yml, or update Docker Desktop (it needs Compose 2.24+)"]
    else:
        hints = ["See the message above"]
    return stop("Docker can't read the settings", hints)


def running_services(ctx: Ctx) -> dict[str, str]:
    code, out = ctx.output(compose() + ["ps", "--all", "--format", "json"])
    if code != 0:
        return {}
    rows = []
    out = out.strip()
    if out.startswith("["):
        try:
            rows = json.loads(out)
        except ValueError:
            rows = []
    else:
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    return {r.get("Service", ""): (r.get("State") or "").lower() for r in rows}


def step_start(ctx: Ctx) -> Result:
    """docker compose up -d --build, then check every part came up."""
    states = running_services(ctx)
    address = site_address(ctx)
    # The address is baked into the web app, portal and hub when they're built, so a new one
    # means building again even if everything is up.
    built_for = ctx.state.get("built_for")
    moved = bool(built_for) and built_for != address
    if not ctx.rebuild and not moved and all(states.get(s) == "running" for s in SERVICES):
        if not built_for:
            ctx.remember("built_for", address)
        return already("all of " + ", ".join(SERVICES) + " are up (use --rebuild to build again)")
    if moved:
        say(f"The shop was built for {built_for}. Building it again for {address}.")
    say("The first build takes 10 to 30 minutes. Lots of text scrolling past is normal.")
    proc = ctx.run(compose() + ["up", "-d", "--build"], check=False)
    if ctx.dry:
        return done()
    if proc.returncode != 0:
        tail = ctx.output(compose() + ["logs", "migrate", "--tail", "30"])[1]
        say(tail)
        if "database not reachable" in tail:
            tail += db_error(ctx)
        return stop("docker compose up failed", _start_hints(tail))
    for _ in range(40):
        states = running_services(ctx)
        if all(states.get(s) == "running" for s in SERVICES):
            ctx.remember("built_for", address)
            did("all of " + ", ".join(SERVICES) + " are up")
            return done()
        if states.get("migrate") == "exited" and not states.get("api"):
            break
        time.sleep(5)
    down = [s for s in SERVICES if states.get(s) != "running"]
    bad("not running: " + ", ".join(down))
    tail = ctx.output(compose() + ["logs", "migrate", "--tail", "30"])[1]
    say(tail)
    return stop("some parts didn't start", _start_hints(tail))


def db_error(ctx: Ctx) -> str:
    """migrate.sh hides why it can't connect, so ask psql once and show its answer."""
    say("Asking the database directly why it won't connect:")
    code, out = ctx.output(compose() + ["run", "--rm", "--no-deps", "--entrypoint", "sh", "migrate", "-c",
                                        'psql "$DATABASE_URL" -X -c "select 1"'], timeout=120)
    for line in out.strip().splitlines()[-6:]:
        bad(line)
    return "\n" + out


def _start_hints(log: str) -> list[str]:
    if "\\r" in log or "bash\r" in log:
        return ["Git checked the files out with Windows line endings. In the bazaar folder run "
                "`git rm -r --cached -q .` then `git reset --hard`, and run this again"]
    if "password authentication failed" in log:
        return ["DATABASE_URL has the wrong password or user. Fix it in .env and run this again"]
    if "Tenant or user not found" in log:
        return ["The user in DATABASE_URL is wrong. It must be postgres.<project code>, copied from the Session pooler line"]
    if "could not translate host name" in log or "Name or service not known" in log:
        return ["The host in DATABASE_URL is wrong. Copy the Session pooler line again from Supabase > Connect"]
    if "timeout" in log.lower() or "connection refused" in log or "unreachable" in log:
        return ["DATABASE_URL is the direct connection or the transaction pooler. Use the Session pooler (5432)"]
    if "CURRENCY" in log:
        return ["Set CURRENCY=KES in .env"]
    if "killed" in log.lower() or "out of memory" in log.lower():
        return ["The build ran out of memory. Close other programs or give Docker more memory, then run again"]
    return ["Look at the messages above, or run `docker compose logs api --tail 50`"]


def live_address(ctx: Ctx) -> str:
    """The name Tailscale gives this PC right now. A rename in the admin page changes it."""
    status = tailscale_status(ctx) if which("tailscale") else {}
    name = (status.get("Self", {}).get("DNSName") or "").rstrip(".").lower()
    return name or site_address(ctx)


def funnel_hosts(ctx: Ctx) -> dict:
    """Which names Funnel serves, and whether each one is passed to our port.

    Tailscale keeps the serve config under the name the PC had when Funnel was
    switched on. After a rename it still says "on", but for the old name only.
    """
    ts = which("tailscale")
    if not ts:
        return {}
    code, out = ctx.output([ts, "funnel", "status", "--json"])
    if code != 0 or "{" not in out:
        return {}
    try:
        data = json.loads(out[out.index("{"):])
    except ValueError:
        return {}
    hosts = {}
    for hostport, allowed in (data.get("AllowFunnel") or {}).items():
        if not allowed:
            continue
        host = hostport.rsplit(":", 1)[0].rstrip(".").lower()
        web = json.dumps((data.get("Web") or {}).get(hostport, {}))
        hosts[host] = f":{ctx.port}" in web
    return hosts


def funnel_on(ctx: Ctx) -> bool:
    hosts = funnel_hosts(ctx)
    if hosts:
        return bool(hosts.get(live_address(ctx)))
    ts = which("tailscale")
    if not ts:
        return False
    # Older Tailscale without --json: only the plain text to go on.
    code, out = ctx.output([ts, "funnel", "status"])
    address = live_address(ctx)
    return "Funnel on" in out and f":{ctx.port}" in out and (not address or address in out)


def step_funnel(ctx: Ctx) -> Result:
    """tailscale funnel --bg PORT, so phones on mobile data can reach the shop."""
    if funnel_on(ctx):
        return already(f"Funnel is passing https://{live_address(ctx)} to port {ctx.port}")
    ts = which("tailscale") or "tailscale"
    address = live_address(ctx)
    stale = [h for h in funnel_hosts(ctx) if h != address]
    if stale:
        warn(f"Funnel is still set up for {', '.join(stale)}, not {address}. Clearing that first")
        ctx.run([ts, "funnel", "reset"], check=False)
    say("The first time, Tailscale prints a link to switch Funnel on for your account. Open it, then come back.")
    # The first time, tailscale waits until Funnel is enabled in the browser,
    # so don't let it hang forever.
    proc = ctx.run([ts, "funnel", "--bg", str(ctx.port)], check=False, timeout=180)
    if ctx.dry:
        return done()
    if proc.returncode == 0 and funnel_on(ctx):
        did(f"Funnel is on for https://{address}. It stays on after a restart")
        return done()
    if ctx.wait_for_you("If it gave you a link, open it and enable Funnel."):
        proc = ctx.run([ts, "funnel", "--bg", str(ctx.port)], check=False)
        if proc.returncode == 0 and funnel_on(ctx):
            did(f"Funnel is on for https://{address}")
            return done()
    return stop("Funnel isn't on", [f"Run `tailscale funnel reset`, then `tailscale funnel --bg {ctx.port}` and follow the link it prints"])


def step_check(ctx: Ctx) -> Result:
    """Open /api/v1/status through Caddy, then through Tailscale."""
    address = site_address(ctx)
    if ctx.dry:
        would(f"open http://127.0.0.1:{ctx.port}/api/v1/status and https://{address}/api/v1/status")
        return done()
    local = f"http://127.0.0.1:{ctx.port}/api/v1/status"
    for attempt in range(12):
        code, body = http_get(local, headers={"Host": address})
        if code == 200 and body.lstrip().startswith("{"):
            ok("the shop answers on this PC")
            break
        time.sleep(5)
    else:
        return stop(f"the shop doesn't answer on port {ctx.port} (got {code or body})",
                    ["Run `docker compose ps` and `docker compose logs api --tail 50`"])
    public = f"https://{address}/api/v1/status"
    for attempt in range(6):
        code, body = http_get(public, timeout=15)
        if code == 200 and body.lstrip().startswith("{"):
            ok(f"{public} works")
            break
        time.sleep(10)
    else:
        warn(f"{public} didn't answer from this PC yet ({code or body}). A new Funnel address can take a few minutes")
    todo = [f"On your phone with Wi-Fi off, open {public}, then https://{address}. "
            "You should see text in curly brackets, then the shop"]
    if ctx.state.get("phone_checked") == address:
        return done()
    you(todo[0])
    if ctx.wait_for_you("Try it on your phone."):
        ctx.remember("phone_checked", address)
        return done()
    return yours("not tried from a phone yet", todo)


ACCOUNT_QUERY = r"""
import asyncio, sys, asyncpg
from app.config import get_settings
async def main(email):
    c = await asyncpg.connect(get_settings().database_url, statement_cache_size=0)
    try:
        role = await c.fetchval("select role::text from profiles where lower(email) = lower($1)", email)
        if role:
            return role
        if await c.fetchval("select to_regclass('auth.users') is not null"):
            u = await c.fetchrow("select email_confirmed_at from auth.users "
                                 "where lower(email) = lower($1) and deleted_at is null", email)
            if u is not None:
                return "signed-up" if u["email_confirmed_at"] else "unconfirmed"
        return "none"
    finally:
        await c.close()
print("ACCOUNT=" + asyncio.run(main(sys.argv[1])))
"""


def account_state(ctx: Ctx, email: str) -> str:
    code, out = ctx.output(compose() + ["exec", "-T", "api", "python", "-c", ACCOUNT_QUERY, email])
    m = re.search(r"ACCOUNT=(\S+)", out)
    if not m:
        for line in out.strip().splitlines()[-3:]:
            bad(line)
    return m.group(1) if m else "unknown"


def step_admin(ctx: Ctx) -> Result:
    """Sign up as a shopper, confirm the email, then make-admin promotes you."""
    address = site_address(ctx)
    email = ctx.args.admin_email or ctx.state.get("admin_email") or read_env().get("ACME_EMAIL", "")
    if not ctx.yes and not ctx.dry:
        email = ctx.ask("Email you'll sign in to the shop with", email)
    if not email:
        return yours("no admin email given", ["Run again with --admin-email you@example.com"])
    ctx.remember("admin_email", email)

    state = account_state(ctx, email)
    if state == "admin":
        return already(f"{email} is an admin")
    if ctx.dry:
        would(f"check {email} has signed up, then run make-admin {email}")
        return done()
    for _ in range(3):
        if state not in ("none", "unconfirmed", "unknown"):
            break  # any role (customer, vendor, rider...) or signed up without a profile yet
        if state == "unknown":
            return stop("couldn't ask the API about accounts", ["Check `docker compose ps` shows api as Up"])
        if state == "unconfirmed":
            you(f"Open the email from Supabase sent to {email} and click the confirm link (check spam)")
        else:
            you(f"Open https://{address}, click Sign up, and use {email} with a strong password")
            you("Then click the confirm link in the email Supabase sends")
        if not ctx.wait_for_you("Do that now."):
            return yours("you haven't signed up on the shop yet",
                         [f"Sign up at https://{address} with {email}, confirm the email, then run "
                          "`python scripts/golive.py --from admin`"])
        state = account_state(ctx, email)
    else:
        return yours(f"{email} hasn't signed up yet", [f"Sign up at https://{address} with {email}"])

    proc = ctx.run(compose() + ["exec", "-T", "api", "python", "-m", "app.cli", "make-admin", email], check=False)
    if proc.returncode != 0:
        return stop("make-admin failed", ["Read the message above"])
    you("On the website, sign out and sign in again. You land on the admin console")
    return done(f"{email} is an admin")


CONSOLE_TODO = [
    "Where buyers pay: the M-Pesa till or paybill, or bank name, account name and number, plus a line of instructions",
    "Delivery and tax: the shipping charge and tax",
    "Riders: flat fee per delivery, rider commission, how far riders are looked for, how many jobs one rider carries",
    "Stalls: monthly rent, default commission, and placement prices",
    "Payouts: how many days takings are held before a store is paid (7 by default)",
    "Contact details would-be vendors see instead of a rent figure",
    "Check Admin > Pricing: a rider's pay comes out of the stall's share, so a cheap item with high "
    "commission leaves the stall very little",
]


def step_console(ctx: Ctx) -> Result:
    """Prices and the till live in the database, so they're set by you in the admin console."""
    if ctx.state.get("console_done"):
        return already("you've set up the admin console")
    you(f"Sign in at https://{site_address(ctx)} as the admin and set:")
    for t in CONSOLE_TODO:
        say(f"  - {t}")
    if ctx.wait_for_you("Set these in the admin console."):
        ctx.remember("console_done", True)
        return done()
    return yours("prices and the till aren't set yet", ["Admin console: " + t for t in CONSOLE_TODO])


def gh_ready(ctx: Ctx) -> str | None:
    gh = which("gh")
    if not gh:
        return None
    code, _ = ctx.output([gh, "auth", "status"])
    if code != 0:
        if ctx.dry or ctx.yes:
            return None
        say("The GitHub CLI isn't signed in. Signing in now (pick GitHub.com and the browser).")
        if ctx.run([gh, "auth", "login", "--web", "--git-protocol", "https"], check=False).returncode != 0:
            return None
    return gh


def step_app_settings(ctx: Ctx) -> Result:
    """The three Actions variables that get built into the phone app."""
    env = read_env()
    wanted = {
        "EXPO_PUBLIC_API_URL": f"https://{site_address(ctx)}",
        "EXPO_PUBLIC_SUPABASE_URL": env.get("SUPABASE_URL", "").rstrip("/"),
        "EXPO_PUBLIC_SUPABASE_ANON_KEY": env.get("SUPABASE_ANON_KEY", ""),
    }
    source = {"EXPO_PUBLIC_API_URL": "SITE_DOMAIN", "EXPO_PUBLIC_SUPABASE_URL": "SUPABASE_URL",
              "EXPO_PUBLIC_SUPABASE_ANON_KEY": "SUPABASE_ANON_KEY"}
    missing = [source[k] for k, v in wanted.items()
               if not v or is_unset(v) or v == "https://"]
    if missing:
        return stop("the app settings would be empty",
                    ["Fill in " + ", ".join(missing) + " in .env first (the env step)"])
    gh = gh_ready(ctx)
    if not gh:
        todo = [f"github.com/{ctx.repo} > Settings > Secrets and variables > Actions > Variables > "
                f"New repository variable: {k} = {v}" for k, v in wanted.items()]
        if ctx.state.get("app_settings_for") == wanted["EXPO_PUBLIC_API_URL"]:
            return already("you set the app variables on GitHub")
        for t in todo:
            you(t)
        warn("Only these three go on GitHub. Never the service role key, JWT secret or database line")
        if ctx.wait_for_you("Add them on GitHub."):
            ctx.remember("app_settings_for", wanted["EXPO_PUBLIC_API_URL"])
            return done()
        return yours("the phone app doesn't know the shop's address yet", todo)

    code, out = ctx.output([gh, "variable", "list", "-R", ctx.repo, "--json", "name,value"])
    current = {}
    if code == 0:
        try:
            current = {v["name"]: v["value"] for v in json.loads(out)}
        except (ValueError, KeyError, TypeError):
            current = {}
    changed = []
    for name, value in wanted.items():
        if current.get(name) == value:
            ok(f"{name} is set")
            continue
        ctx.run([gh, "variable", "set", name, "-R", ctx.repo, "--body", value], quiet=True)
        if not ctx.dry:
            did(f"{name} = {value if name != 'EXPO_PUBLIC_SUPABASE_ANON_KEY' else value[:12] + '...'}")
        changed.append(name)
    ctx.remember("app_settings_for", wanted["EXPO_PUBLIC_API_URL"])
    if changed and ctx.state.get("released_for") and ctx.state.get("released_for") != wanted["EXPO_PUBLIC_API_URL"]:
        warn("These changed since the last app build. Bump the version in mobile/app.json and build again")
    return done() if changed else already()


def keystore_path() -> Path:
    docs = Path.home() / "Documents"
    return (docs if docs.is_dir() else Path.home()) / "bazaar-release.jks"


def step_signing_key(ctx: Ctx) -> Result:
    """Your own app signing key, so every later APK installs over the last one."""
    gh = gh_ready(ctx)
    if gh:
        code, out = ctx.output([gh, "secret", "list", "-R", ctx.repo, "--json", "name"])
        try:
            have = {s["name"] for s in json.loads(out)} if code == 0 else set()
        except (ValueError, KeyError, TypeError):
            have = set()
        if all(s in have for s in SIGNING_SECRETS):
            return already("the four signing secrets are on GitHub")
    elif ctx.state.get("signing_key_done"):
        return already("you added the signing secrets on GitHub")
    if ctx.state.get("signing_key_skipped") and not ctx.args.signing_key:
        return skipped("you chose the test key. Run with --signing-key to make your own")

    say("Without your own key the app is signed with Android's test key. That installs fine, but switching")
    say("keys later means everyone has to uninstall and reinstall. Best to make one before riders install it.")
    if not ctx.dry and not ctx.args.signing_key and not ctx.confirm("Make a signing key now?", True):
        ctx.remember("signing_key_skipped", True)
        return skipped("using the test key for now")
    if ctx.yes and not ctx.dry and not os.environ.get("BAZAAR_KEY_PASSWORD"):
        return yours("a signing key needs a password from you",
                     ["Run `python scripts/golive.py --only signing-key` and choose a password "
                      "(or set BAZAAR_KEY_PASSWORD)"])

    keytool = which("keytool")
    if not keytool:
        if install(ctx, "keytool") and not ctx.dry:
            keytool = which("keytool")
        if not keytool and not ctx.dry:
            return yours("Java isn't installed, so there's no keytool",
                         ["Install Temurin 17 from adoptium.net, open a new terminal, then run "
                          "`python scripts/golive.py --only signing-key`"])

    store = keystore_path()
    if ctx.dry:
        if not store.exists():
            would(f"make {store} with keytool (alias bazaar)")
        would("put ANDROID_KEYSTORE_BASE64, ANDROID_KEYSTORE_PASSWORD, ANDROID_KEY_ALIAS, "
              "ANDROID_KEY_PASSWORD on GitHub" if gh else "show you the four secrets to add on GitHub")
        return done()

    password = os.environ.get("BAZAAR_KEY_PASSWORD", "")
    while not password:
        if store.exists():
            password = getpass.getpass(f"    ? Password for the existing {store.name}: ")
            break
        first = getpass.getpass("    ? Pick a key password (at least 6 characters, write it down): ")
        if len(first) < 6:
            bad("at least 6 characters")
            continue
        if getpass.getpass("    ? Same password again: ") != first:
            bad("they didn't match")
            continue
        password = first

    if not store.exists():
        proc = ctx.run([keytool, "-genkeypair", "-keystore", str(store), "-alias", "bazaar",
                        "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
                        "-storepass:env", "BAZAAR_KS_PASS", "-keypass:env", "BAZAAR_KS_PASS",
                        "-dname", "CN=The Bazaar"],
                       check=False, env={"BAZAAR_KS_PASS": password})
        if proc.returncode != 0 or not store.exists():
            return stop("keytool couldn't make the key", ["Read the message above"])
        did(f"made {store}")
    else:
        code = ctx.run([keytool, "-list", "-keystore", str(store), "-alias", "bazaar",
                        "-storepass:env", "BAZAAR_KS_PASS"], check=False, quiet=True, capture=True,
                       changes=False, env={"BAZAAR_KS_PASS": password}).returncode
        if code != 0:
            return stop(f"that password doesn't open {store.name}, or it has no 'bazaar' key", [])

    encoded = base64.b64encode(store.read_bytes()).decode()
    values = {
        "ANDROID_KEYSTORE_BASE64": encoded,
        "ANDROID_KEYSTORE_PASSWORD": password,
        "ANDROID_KEY_ALIAS": "bazaar",
        "ANDROID_KEY_PASSWORD": password,
    }
    if gh:
        for name, value in values.items():
            # Through stdin, so the values never show up in a process list.
            ctx.run([gh, "secret", "set", name, "-R", ctx.repo], input_text=value, quiet=True)
            did(f"secret {name} is on GitHub")
    else:
        b64_file = store.with_suffix(".base64.txt")
        b64_file.write_text(encoded, encoding="utf-8")
        todo = [f"github.com/{ctx.repo} > Settings > Secrets and variables > Actions > Secrets > New repository secret:",
                f"  ANDROID_KEYSTORE_BASE64 = everything in {b64_file}",
                "  ANDROID_KEYSTORE_PASSWORD = your key password",
                "  ANDROID_KEY_ALIAS = bazaar",
                "  ANDROID_KEY_PASSWORD = your key password",
                f"Then delete {b64_file}"]
        for t in todo:
            you(t)
        if not ctx.wait_for_you("Add the four secrets on GitHub."):
            return yours("the signing secrets aren't on GitHub yet", todo)
        b64_file.unlink(missing_ok=True)
        ctx.remember("signing_key_done", True)
    warn(f"Keep {store} and its password safe, with a copy off this PC. Losing them means nobody can update the app")
    return done()


def app_version() -> str:
    try:
        return json.loads(APP_JSON.read_text(encoding="utf-8"))["expo"]["version"]
    except (OSError, ValueError, KeyError):
        return "1.0.0"


def downloads_dir() -> Path:
    d = Path.home() / "Downloads"
    return d if d.is_dir() else ROOT


def release_info(ctx: Ctx, gh: str, tag: str) -> dict | None:
    """The release for this tag, or None if there isn't one."""
    code, out = ctx.output([gh, "release", "view", tag, "-R", ctx.repo,
                            "--json", "tagName,body,isPrerelease,url,assets"])
    if code != 0:
        return None
    try:
        return json.loads(out[out.index("{"):])
    except ValueError:
        return {}


def release_is_good(info: dict, api_url: str) -> bool:
    apk = any(a.get("name", "").endswith(".apk") for a in info.get("assets") or [])
    return apk and not info.get("isPrerelease") and api_url in (info.get("body") or "")


def pick_release_tag(ctx: Ctx, gh: str, api_url: str) -> tuple[str, bool]:
    """(tag, already_built). Reuses a release built for this address; otherwise
    the first free tag: mobile-v1.0.0, then mobile-v1.0.0-2, -3 and so on. Every
    build gets a higher versionCode, so the new APK installs over the old one
    without bumping the version in app.json."""
    base = f"mobile-v{app_version()}"
    n = 1
    while True:
        tag = base if n == 1 else f"{base}-{n}"
        info = release_info(ctx, gh, tag)
        if info is None:
            return tag, False
        if release_is_good(info, api_url):
            return tag, True
        why = ("a pre-release, built without a server address" if info.get("isPrerelease")
               else "built for a different address" if api_url not in (info.get("body") or "")
               else "missing its APK")
        warn(f"{tag} is {why}, so this build gets a new tag")
        n += 1


def newest_release_for(ctx: Ctx, gh: str, api_url: str) -> str | None:
    code, out = ctx.output([gh, "release", "list", "-R", ctx.repo, "--limit", "20", "--json", "tagName,createdAt"])
    if code != 0:
        return None
    try:
        rels = json.loads(out[out.index("["):])
    except ValueError:
        return None
    for r in sorted(rels, key=lambda r: r.get("createdAt", ""), reverse=True):
        tag = r.get("tagName", "")
        if tag.startswith("mobile-v"):
            info = release_info(ctx, gh, tag)
            if info and release_is_good(info, api_url):
                return tag
    return None


def find_dispatched_run(ctx: Ctx, gh: str, since: float) -> str | None:
    """The run that `gh workflow run` just started. GitHub takes a few seconds to list it."""
    for _ in range(12):
        code, out = ctx.output([gh, "run", "list", "-R", ctx.repo, "--workflow", "mobile-release.yml",
                                "--event", "workflow_dispatch", "--limit", "5",
                                "--json", "databaseId,createdAt,status"])
        if code == 0:
            try:
                runs = json.loads(out[out.index("["):])
            except ValueError:
                runs = []
            for r in runs:
                created = r.get("createdAt", "")
                try:
                    t = datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
                except ValueError:
                    continue
                if t >= since - 60:
                    return str(r["databaseId"])
        time.sleep(5)
    return None


def running_release_build(ctx: Ctx, gh: str) -> str | None:
    code, out = ctx.output([gh, "run", "list", "-R", ctx.repo, "--workflow", "mobile-release.yml",
                            "--limit", "5", "--json", "databaseId,status"])
    if code != 0:
        return None
    try:
        runs = json.loads(out[out.index("["):])
    except ValueError:
        return None
    for r in runs:
        if r.get("status") in ("queued", "in_progress", "waiting", "pending", "requested"):
            return str(r["databaseId"])
    return None


def step_release(ctx: Ctx) -> Result:
    """Build the APK on GitHub, wait for it, and download it to this PC."""
    api_url = f"https://{site_address(ctx)}"
    gh = gh_ready(ctx)
    if not gh:
        tag = f"mobile-v{app_version()}"
        if ctx.state.get("released_for") == api_url:
            return already(f"you started the {tag} build")
        todo = [f"github.com/{ctx.repo} > Actions > mobile release > Run workflow, branch main, tag {tag}",
                "Wait 20 to 40 minutes for the green tick, then the APK is on the Releases page"]
        for t in todo:
            you(t)
        if ctx.wait_for_you("Start the build on GitHub."):
            ctx.remember("released_for", api_url)
            return done()
        return yours("the phone app hasn't been built yet", todo)

    code, out = ctx.output([gh, "variable", "list", "-R", ctx.repo, "--json", "name,value"])
    if code == 0 and api_url not in out and not ctx.dry:
        return stop("the app variables on GitHub don't point at this shop yet", ["Run the app-settings step first"])

    run_id = running_release_build(ctx, gh)
    tag = ctx.state.get("release_tag", "")
    if run_id:
        say("A mobile release build is already running, so this waits for that one")
    else:
        tag, built = pick_release_tag(ctx, gh, api_url)
        if built:
            ctx.remember("released_for", api_url)
            ctx.remember("release_tag", tag)
            apk = fetch_apk(ctx, gh, tag)
            return already(f"{tag} is built for {api_url}" + (f", APK at {apk}" if apk else ""))
        started = time.time()
        ctx.run([gh, "workflow", "run", "mobile-release.yml", "-R", ctx.repo, "--ref", "main", "-f", f"tag={tag}"])
        if ctx.dry:
            would(f"wait for the build, then download the APK to {downloads_dir()}")
            return done()
        did(f"started the {tag} build")
        ctx.remember("release_tag", tag)
        run_id = find_dispatched_run(ctx, gh, started)

    page = f"https://github.com/{ctx.repo}/actions/workflows/mobile-release.yml"
    if not run_id:
        return yours("the build started but GitHub hasn't listed it yet",
                     [f"Watch it at {page}, then run `python scripts/golive.py --only release` to download the APK"])
    if ctx.args.no_wait:
        return yours("the APK is building",
                     [f"Watch it at {page}, then run `python scripts/golive.py --only release` to download the APK"])

    say("Building the APK on GitHub. It takes 20 to 40 minutes; leave this window open")
    say("(or press Ctrl+C and run `python scripts/golive.py --only release` later to pick it up)")
    watch = ctx.run([gh, "run", "watch", run_id, "-R", ctx.repo, "--exit-status", "--interval", "30"],
                    check=False, changes=False, timeout=90 * 60)
    if watch.returncode != 0:
        code, log = ctx.output([gh, "run", "view", run_id, "-R", ctx.repo, "--log-failed"], timeout=120)
        tail = "\n".join(log.strip().splitlines()[-40:])
        if tail:
            say(tail)
        return stop("the APK build failed",
                    [f"The log is at https://github.com/{ctx.repo}/actions/runs/{run_id}. "
                     "Send the lines above, fix, and run `python scripts/golive.py --only release` again"])

    # The run doesn't name its tag, so take the newest release built for this address.
    tag = newest_release_for(ctx, gh, api_url) or tag
    if not tag:
        return yours("the APK is built but its release wasn't found",
                     [f"Get it from https://github.com/{ctx.repo}/releases"])
    ctx.remember("released_for", api_url)
    ctx.remember("release_tag", tag)
    apk = fetch_apk(ctx, gh, tag)
    if not apk:
        return yours("the APK is built but didn't download",
                     [f"Get it from https://github.com/{ctx.repo}/releases/tag/{tag}"])
    did(f"the APK is on https://github.com/{ctx.repo}/releases/tag/{tag}")
    you(f"On each phone, open github.com/{ctx.repo}/releases/tag/{tag} and install the .apk "
        "(or send them the copy in your Downloads folder). Allow installs from this source when Android asks")
    you("Riders: allow location all the time, and set battery to Unrestricted for the app")
    return done(f"APK downloaded to {apk}")


def fetch_apk(ctx: Ctx, gh: str, tag: str) -> Path | None:
    """Download the release's APK and check it against its .sha256 file."""
    dest = downloads_dir()
    proc = ctx.run([gh, "release", "download", tag, "-R", ctx.repo, "-D", str(dest),
                    "-p", "*.apk", "-p", "*.apk.sha256", "--clobber"], check=False, quiet=True, capture=True)
    if ctx.dry:
        return dest / f"the-bazaar-{app_version()}.apk"
    if proc.returncode != 0:
        warn(((proc.stderr or proc.stdout or "").strip() or "gh release download failed")[-300:])
        return None
    info = release_info(ctx, gh, tag) or {}
    names = [a.get("name", "") for a in info.get("assets") or []]
    apk_name = next((n for n in names if n.endswith(".apk")), "")
    apk = dest / apk_name
    if not apk_name or not apk.exists():
        return None
    sums = dest / f"{apk_name}.sha256"
    if sums.exists():
        expected = sums.read_text(encoding="utf-8").split()[0].lower()
        actual = hashlib.sha256(apk.read_bytes()).hexdigest()
        sums.unlink(missing_ok=True)
        if expected != actual:
            apk.unlink(missing_ok=True)
            warn("the downloaded APK didn't match its checksum, so it was deleted")
            return None
        ok("checksum matches")
    return apk


def step_keep_awake(ctx: Ctx) -> Result:
    """The shop is only up while the PC is awake, so stop it sleeping when plugged in."""
    if IS_WINDOWS:
        code, out = ctx.output(["powercfg", "/query", "SCHEME_CURRENT", "SUB_SLEEP", "STANDBYIDLE"])
        m = re.search(r"AC Power Setting Index:\s*0x([0-9a-fA-F]+)", out)
        if m and int(m.group(1), 16) == 0:
            result = already("the PC never sleeps when plugged in")
        else:
            proc = ctx.run(["powercfg", "/change", "standby-timeout-ac", "0"], check=False)
            if proc.returncode == 0:
                if not ctx.dry:
                    did("the PC won't sleep when plugged in (the screen can still turn off)")
                result = done()
            else:
                result = yours("couldn't change the sleep setting",
                               ["Settings > System > Power > Screen and sleep: when plugged in, sleep after Never"])
        settings = Path(os.environ.get("APPDATA", "")) / "Docker" / "settings-store.json"
        if settings.exists():
            try:
                if json.loads(settings.read_text(encoding="utf-8")).get("AutoStart") is False:
                    you("Docker Desktop > Settings > General: tick Start Docker Desktop when you sign in")
                    result.todo.append("Docker Desktop: tick Start Docker Desktop when you sign in")
                    if result.status != Result.STOP:
                        result.status = Result.YOURS
                else:
                    ok("Docker Desktop starts when you sign in")
            except (OSError, ValueError):
                pass
        return result
    if IS_MAC:
        code, out = ctx.output(["pmset", "-g", "custom"])
        if re.search(r"AC Power:(?:.|\n)*?\n\s*sleep\s+0\b", out):
            return already("the Mac never sleeps on power")
        proc = ctx.run(["sudo", "pmset", "-c", "sleep", "0"], check=False)
        if proc.returncode == 0:
            return done("the Mac won't sleep on power")
        return yours("couldn't change the sleep setting",
                     ["System Settings > Displays > Advanced: Prevent automatic sleeping when the display is off"])
    return yours("keep this machine awake", ["Turn off automatic suspend while it's plugged in"])


def backup_dir() -> Path:
    return Path.home() / "bazaar-backups"


def step_backup(ctx: Ctx) -> Result:
    """One database backup now, into the bazaar-backups folder in your home folder."""
    target = backup_dir() / f"bazaar-{date.today().isoformat()}.sql.gz"
    if target.exists() and target.stat().st_size > 0:
        return already(f"today's backup is there: {target}")
    if not ctx.dry:
        backup_dir().mkdir(exist_ok=True)
    proc = ctx.run(docker_cmd() + [
        "run", "--rm", "--env-file", str(ENV_FILE), "-v", f"{backup_dir()}:/backups", "postgres:17-alpine",
        "sh", "-c", 'pg_dump "$DATABASE_URL" --no-owner --schema=public | gzip > /backups/bazaar-$(date +%F).sql.gz',
    ], check=False)
    if ctx.dry:
        return done()
    # The container names the file by its own clock, which is UTC.
    newest = max(backup_dir().glob("bazaar-*.sql.gz"), key=lambda p: p.stat().st_mtime, default=None)
    if proc.returncode != 0 or not newest or newest.stat().st_size < 100:
        return stop("the backup didn't work", [
            "If it says 'max clients reached', the shop is using every connection Supabase's session pooler "
            "allows. Lower DB_POOL_MAX in .env, run `docker compose up -d`, and try again",
            "Otherwise read the message above. DATABASE_URL in .env is the usual cause"])
    did(f"backed up to {newest}")
    say("Copy that folder somewhere off the PC now and then. Product photos live in Supabase, not in this file.")
    return done()


def step_schedule_backup(ctx: Ctx) -> Result:
    """A weekly backup that runs by itself."""
    py = sys.executable
    script = str(Path(__file__).resolve())
    if IS_WINDOWS:
        code, _ = ctx.output(["schtasks", "/Query", "/TN", BACKUP_TASK])
        if code == 0:
            return already(f"the '{BACKUP_TASK}' task is set up")
        proc = ctx.run(["schtasks", "/Create", "/F", "/SC", "WEEKLY", "/D", "SUN", "/ST", "03:00",
                        "/TN", BACKUP_TASK, "/TR", f'"{py}" "{script}" backup'], check=False)
        if proc.returncode == 0:
            if not ctx.dry:
                did("a backup runs every Sunday at 3 AM while you're signed in")
            return done()
        return yours("couldn't add the weekly backup task",
                     ["Run `python scripts/golive.py backup` once a week"])
    line = f'0 3 * * 0 "{py}" "{script}" backup >> "{backup_dir()}/backup.log" 2>&1'
    code, out = ctx.output(["crontab", "-l"])
    if script in out:
        return already("the weekly backup is in your crontab")
    if ctx.dry:
        would(f"add to crontab: {line}")
        return done()
    current = out if code == 0 else ""
    proc = ctx.run(["crontab", "-"], check=False, input_text=current.rstrip("\n") + "\n" + line + "\n", quiet=True)
    if proc.returncode == 0:
        return done("a backup runs every Sunday at 3 AM")
    return yours("couldn't add the weekly backup", [f"Add this with `crontab -e`: {line}"])


STEPS = [
    Step("tools", "Git, Docker and Tailscale", step_tools),
    Step("docker", "Docker engine running", step_docker),
    Step("tailscale", "Tailscale address and HTTPS", step_tailscale),
    Step("env", "Settings file (.env)", step_env),
    Step("supabase-auth", "Supabase knows the shop's address", step_supabase_auth),
    Step("smtp", "Emails go out through Gmail", step_smtp),
    Step("override", "Tailscale compose file", step_override),
    Step("config", "Docker reads the settings", step_config),
    Step("start", "Build and start the shop", step_start),
    Step("funnel", "Put it on the internet", step_funnel),
    Step("check", "Check it from outside", step_check),
    Step("admin", "Make yourself the admin", step_admin),
    Step("console", "Prices and the till in the admin console", step_console),
    Step("app-settings", "Phone app settings on GitHub", step_app_settings),
    Step("signing-key", "App signing key", step_signing_key),
    Step("release", "Build the Android app and download it", step_release),
    Step("keep-awake", "Keep the PC awake", step_keep_awake),
    Step("backup", "Back up the database", step_backup),
    Step("schedule-backup", "Weekly backup", step_schedule_backup),
]

# Steps that need the shop running.
NEEDS_STACK = {"check", "admin", "console", "backup"}


def set_role(role_args: list[str]) -> int:
    """python scripts/golive.py role EMAIL ROLE, run through the API container."""
    roles = ("customer", "seller", "admin")
    if len(role_args) != 2 or role_args[1].lower() not in roles + ("rider",):
        print("Usage: python scripts/golive.py role EMAIL ROLE")
        print("ROLE is customer, seller or admin. Riders are hired from Admin > Riders in the console.")
        return 2
    email, role = role_args[0], role_args[1].lower()
    cmd = compose() + ["exec", "-T", "api", "python", "-m", "app.cli", "set-role", email, role]
    proc = subprocess.run(cmd, cwd=ROOT)
    if proc.returncode != 0 and role != "rider":
        print("If that says the service isn't running, start the shop first: docker compose up -d")
    return proc.returncode


def pick_steps(args: argparse.Namespace) -> list[Step]:
    names = [s.name for s in STEPS]
    if args.command == "backup":
        return [s for s in STEPS if s.name == "backup"]
    chosen = STEPS
    if args.from_step:
        if args.from_step not in names:
            sys.exit(f"No step called {args.from_step}. Steps: {', '.join(names)}")
        chosen = STEPS[names.index(args.from_step):]
    if args.only:
        wanted = [n.strip() for n in args.only.split(",") if n.strip()]
        unknown = [n for n in wanted if n not in names]
        if unknown:
            sys.exit(f"No step called {', '.join(unknown)}. Steps: {', '.join(names)}")
        chosen = [s for s in chosen if s.name in wanted]
    if args.skip:
        skip = {n.strip() for n in args.skip.split(",")}
        chosen = [s for s in chosen if s.name not in skip]
    return chosen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Take The Bazaar live on this PC, following the setup guide.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Steps, in order:\n" + "\n".join(f"  {s.name:<16} {s.title}" for s in STEPS),
    )
    parser.add_argument("command", nargs="?", choices=["backup", "role"],
                        help="backup: one database backup. role EMAIL ROLE: set an account's role")
    parser.add_argument("role_args", nargs="*", metavar="EMAIL ROLE", help=argparse.SUPPRESS)
    parser.add_argument("--dry-run", action="store_true", help="show what would happen, change nothing")
    parser.add_argument("--list", action="store_true", help="list the steps and stop")
    parser.add_argument("--only", help="run just these steps, e.g. --only start,funnel")
    parser.add_argument("--from", dest="from_step", help="start at this step")
    parser.add_argument("--skip", help="leave these steps out, e.g. --skip signing-key")
    parser.add_argument("--yes", action="store_true",
                        help="don't stop to ask; things that need you are listed at the end")
    parser.add_argument("--port", type=int, default=8080, help="local port Caddy listens on (default 8080)")
    parser.add_argument("--rebuild", action="store_true", help="rebuild and restart even if everything is up")
    parser.add_argument("--admin-email", help="the email you sign in to the shop with")
    parser.add_argument("--signing-key", action="store_true", help="make the app signing key without asking")
    parser.add_argument("--repo", help="GitHub repo, owner/name (read from git by default)")
    parser.add_argument("--no-wait", action="store_true",
                        help="start the APK build without waiting for it (run --only release later to download it)")
    args = parser.parse_args(argv)
    if args.command == "backup":
        args.yes = True
    if args.command == "role":
        return set_role(args.role_args)

    if args.list:
        for i, s in enumerate(STEPS, 1):
            print(f"{i:>2}. {s.name:<16} {s.title}")
            print(f"    {' ' * 16} {(s.fn.__doc__ or '').strip().splitlines()[0]}")
        return 0

    if sys.version_info < (3, 9):
        sys.exit("This needs Python 3.9 or newer.")
    if not (ROOT / "compose.yml").exists():
        sys.exit(f"Can't find compose.yml in {ROOT}. Run this from the bazaar folder.")

    ctx = Ctx(args)
    steps = pick_steps(args)
    print(_paint("1", "The Bazaar: going live on this PC") + ("  (dry run, nothing will change)" if ctx.dry else ""))
    print(f"Folder: {ROOT}")
    if ctx.yes and not ctx.dry and args.command != "backup":
        print("Not stopping to ask. Anything that needs you is listed at the end.")

    results: list[tuple[Step, Result]] = []
    stopped_at = None
    for n, step in enumerate(steps, 1):
        heading(n, len(steps), step)
        try:
            result = step.fn(ctx)
        except CommandFailed as e:
            out = ((e.proc.stdout or "") + (e.proc.stderr or "")).strip()
            if out:
                say(out[-800:])
            result = stop(str(e), ["Read the message above, fix it, and run this again"])
        except KeyboardInterrupt:
            print()
            result = stop("you stopped it", [])
            results.append((step, result))
            stopped_at = step
            break
        if result.note:
            mark = {Result.ALREADY: ok, Result.DONE: did, Result.SKIPPED: warn,
                    Result.YOURS: warn, Result.STOP: bad}[result.status]
            if result.status in (Result.ALREADY, Result.SKIPPED, Result.YOURS, Result.STOP) or not ctx.dry:
                mark(result.note)
        results.append((step, result))
        if result.status == Result.STOP:
            if ctx.dry:
                warn("in a real run this would stop here; carrying on to show the rest")
                continue
            stopped_at = step
            break

    # The summary.
    print()
    print(_paint("1", "Summary"))
    for step, result in results:
        status = "would do" if (ctx.dry and result.status == Result.DONE) else result.status
        print(f"  {step.name:<16} {status}")
    if stopped_at:
        rest = [s.name for s in steps[steps.index(stopped_at) + 1:]]
        if rest:
            print(f"  {'(not run)':<16} {', '.join(rest)}")
    todo = [(step, t) for step, result in results if result.status in (Result.YOURS, Result.STOP)
            for t in result.todo]
    if todo:
        print()
        print(_paint("1", "Over to you"))
        for step, t in todo:
            print(f"  - [{step.name}] {t}")
    print()
    if stopped_at and not ctx.dry:
        print(f"Run it again when that's sorted: python scripts/golive.py --from {stopped_at.name}")
        return 1
    if ctx.dry and any(r.status == Result.STOP for _, r in results):
        print("A real run would stop at the first step marked stopped.")
        return 1
    if not todo and not ctx.dry and args.command != "backup":
        address = site_address(ctx)
        print(f"All done. The shop is at https://{address}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
