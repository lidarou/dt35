#!/usr/bin/env python3
"""Flash the adc4 STM32F407 firmware through DAPLink/CMSIS-DAP and OpenOCD."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ELF = PROJECT_ROOT / "build" / "Debug" / "adc4.elf"


def resolve_from_project(value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return (PROJECT_ROOT / path).resolve()


def tcl_path(path: Path) -> str:
    # OpenOCD receives this through Tcl. Braces preserve spaces in Windows paths.
    return "{" + path.resolve().as_posix() + "}"


def command_line_for_display(command: list[str]) -> str:
    return subprocess.list2cmdline(command)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Flash build/Debug/adc4.elf to an STM32F407 target through "
            "DAPLink/CMSIS-DAP using OpenOCD."
        )
    )
    parser.add_argument(
        "--elf",
        default=str(DEFAULT_ELF),
        help="ELF file to program. Default: build/Debug/adc4.elf",
    )
    parser.add_argument(
        "--openocd",
        default="openocd",
        help="OpenOCD executable name or path. Default: openocd",
    )
    parser.add_argument(
        "--scripts",
        action="append",
        default=[],
        help="OpenOCD scripts directory. Repeat if needed.",
    )
    parser.add_argument(
        "--interface",
        default="interface/cmsis-dap.cfg",
        help="OpenOCD interface config. Default: interface/cmsis-dap.cfg",
    )
    parser.add_argument(
        "--target",
        default="target/stm32f4x.cfg",
        help="OpenOCD target config. Default: target/stm32f4x.cfg",
    )
    parser.add_argument(
        "--speed",
        default="4000",
        help="SWD adapter speed in kHz. Default: 4000",
    )
    parser.add_argument(
        "--serial",
        default="",
        help="Optional CMSIS-DAP serial number when multiple probes are connected.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=90,
        help="OpenOCD timeout in seconds. Default: 90",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the OpenOCD command without running it.",
    )
    return parser.parse_args()


def find_openocd(openocd: str) -> str | None:
    path = Path(openocd)
    if path.exists():
        return str(path.resolve())
    return shutil.which(openocd)


def build_openocd_command(args: argparse.Namespace, elf: Path, openocd: str) -> list[str]:
    command = [openocd]

    for scripts_dir in args.scripts:
        command.extend(["-s", str(resolve_from_project(scripts_dir))])

    command.extend(["-f", args.interface])

    if args.serial:
        command.extend(["-c", f"cmsis_dap_serial {args.serial}"])

    command.extend(
        [
            "-c",
            "transport select swd",
            "-f",
            args.target,
            "-c",
            f"adapter speed {args.speed}",
            "-c",
            f"program {tcl_path(elf)} verify reset exit",
        ]
    )
    return command


def report_result(returncode: int, output: str) -> int:
    lower_output = output.lower()
    has_error = any(
        marker in lower_output
        for marker in (
            "error:",
            "failed",
            "unable to",
            "timed out",
            "no device",
            "couldn't",
        )
    )
    verified = "verified ok" in lower_output

    if returncode == 0 and verified:
        print("[OK] Flash download and verify succeeded.")
        return 0

    if returncode == 0 and not has_error:
        print("[OK] OpenOCD exited successfully.")
        print("[WARN] The usual 'Verified OK' marker was not found; check the log above.")
        return 0

    print("[FAIL] Flash download failed.")
    print(f"[FAIL] OpenOCD exit code: {returncode}")
    return returncode if returncode else 1


def main() -> int:
    args = parse_args()
    elf = resolve_from_project(args.elf)

    if not elf.exists():
        print(f"[FAIL] ELF file not found: {elf}")
        print("[HINT] Build the adc4 target in CMake Tools first.")
        return 2

    openocd = find_openocd(args.openocd)
    if openocd is None:
        if args.dry_run:
            openocd = args.openocd
            print(f"[WARN] OpenOCD executable not found yet: {args.openocd}")
            print("[WARN] Dry run will still print the command.")
        else:
            print(f"[FAIL] OpenOCD executable not found: {args.openocd}")
            print("[HINT] Add OpenOCD to PATH or pass --openocd C:/path/to/openocd.exe")
            return 2

    command = build_openocd_command(args, elf, openocd)
    print("[INFO] Project root:", PROJECT_ROOT)
    print("[INFO] Firmware ELF:", elf)
    print("[INFO] OpenOCD command:")
    print(command_line_for_display(command))

    if args.dry_run:
        print("[OK] Dry run complete; OpenOCD was not started.")
        return 0

    try:
        completed = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=args.timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        print("[FAIL] OpenOCD timed out.")
        if exc.stdout:
            print(exc.stdout)
        return 124

    output = completed.stdout or ""
    print(output, end="" if output.endswith("\n") else "\n")
    return report_result(completed.returncode, output)


if __name__ == "__main__":
    sys.exit(main())
