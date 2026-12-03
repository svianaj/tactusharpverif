#!/usr/bin/env python3
"""Launch the HARP Shiny apps for results stored by tactusharpverif."""

import argparse
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    try:
        import tomli as tomllib
    except ModuleNotFoundError:
        try:
            import toml as tomllib
        except ModuleNotFoundError:
            tomllib = None


DEFAULT_DYNAMIC_PORT = 9999
DEFAULT_STATIC_PORT = 9998
STARTUP_TIMEOUT = 60
DEFAULT_CONFIG = Path(__file__).resolve().with_name("tactusharpverif.toml")


def parse_args():
    parser = argparse.ArgumentParser(
        description="Launch the HARP RDS and PNG visualization apps on ATOS."
    )
    parser.add_argument(
        "--verif-home",
        help="Verification output root (overrides $VERIF_HOME and the TOML config).",
    )
    parser.add_argument(
        "--harpscripts-home",
        help="HARP scripts root (overrides $HARPSCRIPTS_HOME and the TOML config).",
    )
    parser.add_argument(
        "--case-dir",
        help="Directory substituted for @CASEDIR@ (overrides $CASEDIR and cwd).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help=f"TOML configuration file (default: {DEFAULT_CONFIG}).",
    )
    parser.add_argument(
        "--dynamic-port",
        type=int,
        default=DEFAULT_DYNAMIC_PORT,
        help=f"Port for the interactive RDS app (default: {DEFAULT_DYNAMIC_PORT}).",
    )
    parser.add_argument(
        "--static-port",
        type=int,
        default=DEFAULT_STATIC_PORT,
        help=f"Port for the PNG app (default: {DEFAULT_STATIC_PORT}).",
    )
    return parser.parse_args()


def fail(message):
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


def _config_table(config, key, parent=None):
    """Return a TOML table, failing clearly when a setting has the wrong type."""
    value = config.get(key, {})
    if not isinstance(value, dict):
        prefix = f"{parent}." if parent else ""
        fail(f"TOML configuration setting [{prefix}{key}] must be a table")
    return value


def _configured_path(value, setting, case_dir, verif_home=None):
    """Expand the Tactus path macros used by the TOML configuration."""
    if not isinstance(value, str) or not value.strip():
        fail(f"TOML configuration setting {setting} must be a non-empty path")

    def replace_macro(match):
        macro = match.group(1)
        if macro == "CASEDIR":
            return str(case_dir)
        if macro == "HARPVERIF.VERIF_HOME" and verif_home is not None:
            return str(verif_home)
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", macro):
            value = os.environ.get(macro)
            if value:
                return value
            fail(
                f"environment variable {macro!r} in TOML configuration setting "
                f"{setting} is not set"
            )
        fail(f"cannot resolve @{macro}@ in TOML configuration setting {setting}")

    expanded = re.sub(r"@([^@]+)@", replace_macro, value)
    expanded = os.path.expandvars(os.path.expanduser(expanded))
    unresolved_variable = re.search(
        r"\$(?:[A-Za-z_][A-Za-z0-9_]*|\{[^}]+\})", expanded
    )
    if unresolved_variable:
        fail(
            f"environment variable {unresolved_variable.group(0)!r} in "
            f"TOML configuration setting {setting} is not set"
        )
    return Path(expanded).resolve()


def configured_settings(args):
    """Resolve output paths and system module commands from the TOML config."""
    verif_home = args.verif_home or os.environ.get("VERIF_HOME")
    harpscripts_home = args.harpscripts_home or os.environ.get("HARPSCRIPTS_HOME")
    if tomllib is None:
        fail(
            "reading TOML configuration requires Python 3.11+ or the 'tomli'/'toml' "
            "package"
        )

    config_path = args.config.expanduser().resolve()
    try:
        config_contents = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        fail(f"cannot read TOML configuration {config_path}: {error}")
    try:
        config = tomllib.loads(config_contents)
    except ValueError as error:
        fail(f"invalid TOML configuration {config_path}: {error}")

    harpverif_config = _config_table(config, "harpverif")
    oper_harp_config = _config_table(config, "oper-harp-verif")
    verif_home = verif_home or harpverif_config.get("verif_home")
    harpscripts_home = harpscripts_home or oper_harp_config.get("path")
    if not verif_home:
        fail(
            "set VERIF_HOME, pass --verif-home, or configure "
            "harpverif.verif_home in the TOML configuration"
        )
    if not harpscripts_home:
        fail(
            "set HARPSCRIPTS_HOME, pass --harpscripts-home, or configure "
            "oper-harp-verif.path in the TOML configuration"
        )

    case_dir_value = args.case_dir or os.environ.get("CASEDIR") or os.getcwd()
    case_dir = Path(
        os.path.expandvars(os.path.expanduser(case_dir_value))
    ).resolve()
    verif_home = _configured_path(
        verif_home, "harpverif.verif_home", case_dir
    )
    harpscripts_home = _configured_path(
        harpscripts_home,
        "oper-harp-verif.path",
        case_dir,
        verif_home=verif_home,
    )

    submission_config = _config_table(config, "submission")
    types_config = _config_table(
        submission_config, "types", parent="submission"
    )
    group_config = _config_table(
        types_config,
        "tactusharpverif_group",
        parent="submission.types",
    )
    modules_config = _config_table(
        group_config,
        "MODULES",
        parent="submission.types.tactusharpverif_group",
    )
    module_commands = []
    for name, command in modules_config.items():
        if (
            not isinstance(command, list)
            or not command
            or any(not isinstance(part, str) or not part for part in command)
        ):
            fail(
                "TOML configuration setting "
                f"submission.types.tactusharpverif_group.MODULES.{name} "
                "must be a non-empty list of strings"
            )
        module_commands.append("module " + shlex.join(command))

    return str(verif_home), str(harpscripts_home), module_commands


def available_port(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def check_port(port, option):
    if not 1 <= port <= 65535:
        fail(f"{option} must be between 1 and 65535")
    if not available_port(port):
        fail(f"port {port} is already in use; choose another value for {option}")


def stop_processes(processes):
    for process in processes:
        if process.poll() is None:
            process.terminate()
    for process in processes:
        if process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def wait_until_ready(apps):
    deadline = time.monotonic() + STARTUP_TIMEOUT
    ready = set()
    while time.monotonic() < deadline:
        for name, process, port, log_path in apps:
            if name in ready:
                continue
            if process.poll() is not None:
                fail(
                    f"{name} exited during startup; see its log: {log_path}"
                )
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.25)
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    ready.add(name)
        if len(ready) == len(apps):
            return
        time.sleep(0.25)
    fail(
        "timed out waiting for the Shiny apps to start; check logs: "
        + ", ".join(str(app[3]) for app in apps)
    )


def main():
    args = parse_args()
    configured_verif_home, configured_harpscripts_home, module_commands = (
        configured_settings(args)
    )
    verif_home = Path(configured_verif_home).expanduser().resolve()
    harpscripts_home = Path(configured_harpscripts_home).expanduser().resolve()
    if not verif_home.is_dir():
        fail(f"VERIF_HOME is not a directory: {verif_home}")
    if not harpscripts_home.is_dir():
        fail(f"HARPSCRIPTS_HOME is not a directory: {harpscripts_home}")
    bash = shutil.which("bash")
    if bash is None:
        fail("bash was not found on PATH; it is required to load system modules")

    visualization_dir = harpscripts_home / "visualization"
    dynamic_launcher = visualization_dir / "launch_dynamicapp_atos.R"
    static_launcher = visualization_dir / "launch_visapp_atos.R"
    for launcher in (dynamic_launcher, static_launcher):
        if not launcher.is_file():
            fail(f"HARP visualization launcher not found: {launcher}")

    if args.dynamic_port == args.static_port:
        fail("--dynamic-port and --static-port must be different")
    check_port(args.dynamic_port, "--dynamic-port")
    check_port(args.static_port, "--static-port")

    logs = (verif_home / "dynamicapp.log", verif_home / "visapp.log")
    commands = (
        (
            "Interactive RDS app",
            [
                str(dynamic_launcher),
                str(verif_home),
                str(args.dynamic_port),
            ],
            args.dynamic_port,
            logs[0],
        ),
        (
            "PNG visualization app",
            [
                str(static_launcher),
                "-img_dir",
                str(verif_home),
                "-port",
                str(args.static_port),
            ],
            args.static_port,
            logs[1],
        ),
    )

    processes = []
    apps = []
    try:
        for name, command, port, log_path in commands:
            module_setup = " && ".join(module_commands)
            if module_setup:
                module_setup += " && "
            shell_command = (
                f"cd -- {shlex.quote(str(harpscripts_home))} && "
                f"{module_setup}exec Rscript {shlex.join(command)}"
            )
            with log_path.open("w", encoding="utf-8") as log:
                process = subprocess.Popen(
                    [bash, "-lc", shell_command],
                    cwd=harpscripts_home,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            processes.append(process)
            apps.append((name, process, port, log_path))
        wait_until_ready(apps)
    except (OSError, SystemExit, KeyboardInterrupt):
        stop_processes(processes)
        raise

    print(f"Visualization apps are running from {verif_home}.")
    host = os.environ.get("HOST", "").strip() or "<ATOS_HOST>"
    print("To view both apps in Firefox:")
    print("1. Open a new terminal on the machine where Firefox will run.")
    print(
        "2. Set up SSH port forwarding with:\n"
        f"   ssh -L {args.dynamic_port}:localhost:{args.dynamic_port} "
        f"-L {args.static_port}:localhost:{args.static_port} {host}"
    )
    if host == "<ATOS_HOST>":
        print("   Replace <ATOS_HOST> with the ATOS host running these apps.")
    print("3. Open these URLs in Firefox:")
    print(f"   Interactive RDS results: http://127.0.0.1:{args.dynamic_port}/")
    print(f"   PNG figures:             http://127.0.0.1:{args.static_port}/")
    print("Keep this ATOS session available while using the apps.")
    print(f"App process IDs: {processes[0].pid} (RDS), {processes[1].pid} (PNG)")
    print(f"App logs: {logs[0]} and {logs[1]}")


if __name__ == "__main__":
    main()
