#!/usr/bin/env python3
"""Calibrate DT35 raw ADC values through the MCU UART command interface."""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

try:
    import serial
    from serial.tools import list_ports
except ImportError as exc:  # pragma: no cover - depends on local environment
    print("[FAIL] pyserial is required. Install it with: python -m pip install pyserial")
    raise SystemExit(2) from exc


RAW_RE = re.compile(r"^raw:(\d+),(\d+),(\d+),(\d+)")
DEFAULT_DISTANCES_M = "0.1,0.5,1.0"
TOOLS_DIR = Path(__file__).resolve().parents[1]
DEFAULT_KB_TXT_PATH = TOOLS_DIR / "dt35_kb.txt"
ADC_CHANNEL_COUNT = 4


@dataclass
class CalibrationPoint:
    distance_m: float
    raw_mean: list[float]
    raw_stdev: list[float]
    samples: int


@dataclass
class FitResult:
    channel: int
    k_cm_per_raw: float
    b_cm: float
    rmse_cm: float
    max_abs_error_cm: float
    r2: float


def parse_float_list(text: str) -> list[float]:
    values = []
    for part in text.split(","):
        part = part.strip()
        if part:
            values.append(float(part))
    if len(values) < 2:
        raise argparse.ArgumentTypeError("provide at least two distances")
    return values


def parse_channel_list(text: str) -> list[int]:
    channels = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        channel = int(part)
        if channel < 0 or channel >= ADC_CHANNEL_COUNT:
            raise argparse.ArgumentTypeError("channels must be in range 0..3")
        channels.append(channel)
    if not channels:
        raise argparse.ArgumentTypeError("provide at least one channel")
    return channels


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Collect raw ADC data from the MCU, fit distance_cm = k * raw + b, "
            "and optionally write k/b back with the firmware set command."
        )
    )
    parser.add_argument("--port", help="UART COM port, for example COM7. If omitted, choose interactively.")
    parser.add_argument("--baud", type=int, default=115200, help="UART baud rate. Default: 115200.")
    parser.add_argument(
        "--distances-m",
        type=parse_float_list,
        default=parse_float_list(DEFAULT_DISTANCES_M),
        help=f"Comma-separated known distances in meters. Default: {DEFAULT_DISTANCES_M}",
    )
    parser.add_argument(
        "--channels",
        type=parse_channel_list,
        help="Comma-separated channels to calibrate. If omitted, choose interactively in the script.",
    )
    parser.add_argument("--samples", type=int, default=20, help="Raw frames per distance point. Default: 20.")
    parser.add_argument("--settle-s", type=float, default=1.0, help="Delay before sampling each point.")
    parser.add_argument("--sample-timeout-s", type=float, default=15.0, help="Timeout for collecting one point.")
    parser.add_argument("--check-samples", type=int, default=5, help="Raw frames averaged per channel check update.")
    parser.add_argument("--apply", action="store_true", help="Apply fitted k/b to the MCU without prompting.")
    parser.add_argument("--no-apply", action="store_true", help="Only print the fitted k/b values.")
    parser.add_argument("--output", help="Optional JSON path for saving raw means and fit results.")
    parser.add_argument(
        "--kb-txt",
        default=str(DEFAULT_KB_TXT_PATH),
        help=f"Text path for appending applied channel k/b values. Default: {DEFAULT_KB_TXT_PATH}",
    )
    parser.add_argument("--list-ports", action="store_true", help="List serial ports and exit.")
    return parser.parse_args()


def get_serial_ports() -> list[object]:
    return list(list_ports.comports())


def print_ports() -> None:
    ports = get_serial_ports()
    if not ports:
        print("[INFO] No serial ports found.")
        return

    print("[INFO] Serial ports:")
    for index, port in enumerate(ports, start=1):
        print(f"  [{index}] {port.device:8s} {port.description} {port.hwid}")


def choose_port() -> str | None:
    ports = get_serial_ports()
    if not ports:
        print("[INFO] No serial ports found.")
        manual = input("[ASK] Enter COM port manually, or leave empty to cancel: ").strip()
        return manual or None

    print("[INFO] Select UART port:")
    for index, port in enumerate(ports, start=1):
        print(f"  [{index}] {port.device:8s} {port.description} {port.hwid}")

    while True:
        answer = input("[ASK] Port number or COM name: ").strip()
        if not answer:
            return None

        if answer.isdigit():
            index = int(answer)
            if 1 <= index <= len(ports):
                return ports[index - 1].device
            print(f"[WARN] Choose a number from 1 to {len(ports)}.")
            continue

        return answer


def choose_channel(remaining_channels: set[int]) -> int | None:
    choices = ", ".join(str(channel) for channel in sorted(remaining_channels))
    while True:
        answer = input(f"[ASK] Channel to calibrate [{choices}], or q to finish: ").strip().lower()
        if answer in {"q", "quit", "exit", ""}:
            return None

        try:
            channel = int(answer)
        except ValueError:
            print("[WARN] Enter a channel number, for example 0.")
            continue

        if channel not in remaining_channels:
            print(f"[WARN] Choose one of: {choices}.")
            continue

        return channel


def ask_yes_no(prompt: str, default: bool = False) -> bool:
    suffix = "[Y/n]" if default else "[y/N]"
    answer = input(f"{prompt} {suffix} ").strip().lower()
    if not answer:
        return default
    return answer in {"y", "yes"}


def send_line(ser: serial.Serial, line: str) -> None:
    ser.write((line.rstrip("\r\n") + "\r\n").encode("ascii"))
    ser.flush()


def parse_raw_line(line: str) -> list[int] | None:
    match = RAW_RE.search(line.strip())
    if match is None:
        return None
    return [int(match.group(i + 1)) for i in range(ADC_CHANNEL_COUNT)]


def read_raw_samples(ser: serial.Serial, sample_count: int, timeout_s: float) -> list[list[int]]:
    samples: list[list[int]] = []
    deadline = time.monotonic() + timeout_s

    while len(samples) < sample_count and time.monotonic() < deadline:
        raw_line = ser.readline()
        if not raw_line:
            continue

        line = raw_line.decode("ascii", errors="ignore").strip()
        raw_values = parse_raw_line(line)
        if raw_values is not None:
            samples.append(raw_values)

    if len(samples) < sample_count:
        raise RuntimeError(f"only collected {len(samples)}/{sample_count} raw frames")

    return samples


def read_raw_mean(ser: serial.Serial, sample_count: int, timeout_s: float) -> list[float]:
    samples = read_raw_samples(ser, sample_count, timeout_s)
    return [statistics.fmean(sample[channel] for sample in samples) for channel in range(ADC_CHANNEL_COUNT)]


def read_fresh_raw_mean(ser: serial.Serial, sample_count: int, timeout_s: float) -> list[float]:
    ser.reset_input_buffer()
    return read_raw_mean(ser, sample_count, timeout_s)


def drain_text(ser: serial.Serial, seconds: float) -> str:
    deadline = time.monotonic() + seconds
    chunks: list[str] = []
    while time.monotonic() < deadline:
        raw_line = ser.readline()
        if raw_line:
            chunks.append(raw_line.decode("ascii", errors="ignore"))
    return "".join(chunks)


def start_raw_stream(ser: serial.Serial) -> None:
    ser.reset_input_buffer()
    send_line(ser, "raw")
    time.sleep(0.3)
    ser.reset_input_buffer()


def run_channel_check(ser: serial.Serial, channel: int, args: argparse.Namespace) -> bool:
    print()
    print(f"[CHECK] Channel check for ch{channel}.")
    print("[CHECK] Move the target in front of the selected sensor only.")
    print("[CHECK] The selected channel should have the largest changing delta.")
    print("[CHECK] Enter/read samples the current raw data once; b resets baseline; ok confirms; skip bypasses; q cancels.")

    start_raw_stream(ser)
    baseline = read_fresh_raw_mean(ser, args.check_samples, args.sample_timeout_s)
    print("[BASE] " + format_raw_and_delta(baseline, baseline, channel))

    while True:
        answer = input("[ASK] Move target, then Enter/read/b/ok/skip/q: ").strip().lower()
        if answer in {"q", "quit", "exit"}:
            return False
        if answer in {"ok", "y", "yes"}:
            print(f"[OK] ok channel: ch{channel}")
            return True
        if answer in {"skip", "s"}:
            print("[WARN] Channel check skipped by user.")
            return True
        if answer in {"b", "base", "baseline", "r", "reset"}:
            baseline = read_fresh_raw_mean(ser, args.check_samples, args.sample_timeout_s)
            print("[BASE] " + format_raw_and_delta(baseline, baseline, channel))
            continue
        if answer not in {"", "read", "data", "now"}:
            print("[WARN] Unknown command. Use Enter/read/b/ok/skip/q.")
            continue

        current = read_fresh_raw_mean(ser, args.check_samples, args.sample_timeout_s)
        print("[DATA] " + format_raw_and_delta(current, baseline, channel))


def format_raw_and_delta(current: list[float], baseline: list[float], selected_channel: int) -> str:
    fields = []
    deltas = [current[i] - baseline[i] for i in range(ADC_CHANNEL_COUNT)]
    max_delta_channel = max(range(ADC_CHANNEL_COUNT), key=lambda idx: abs(deltas[idx]))

    for channel in range(ADC_CHANNEL_COUNT):
        marker = "*" if channel == selected_channel else " "
        fields.append(f"{marker}ch{channel}={current[channel]:.1f} d={deltas[channel]:+.1f}")

    verdict = "OK" if max_delta_channel == selected_channel else f"CHECK ch{max_delta_channel} moves most"
    return " | ".join(fields) + f" | {verdict}"


def collect_point(ser: serial.Serial, distance_m: float, args: argparse.Namespace) -> CalibrationPoint:
    print()
    input(f"[STEP] Place target at {distance_m:.3f} m, then press Enter...")

    start_raw_stream(ser)
    time.sleep(args.settle_s)
    ser.reset_input_buffer()

    samples = read_raw_samples(ser, args.samples, args.sample_timeout_s)
    raw_mean: list[float] = []
    raw_stdev: list[float] = []

    for channel in range(ADC_CHANNEL_COUNT):
        channel_values = [sample[channel] for sample in samples]
        raw_mean.append(statistics.fmean(channel_values))
        raw_stdev.append(statistics.pstdev(channel_values) if len(channel_values) > 1 else 0.0)

    print(
        "[DATA] raw mean: "
        + ", ".join(f"ch{idx}={value:.2f}" for idx, value in enumerate(raw_mean))
    )
    print(
        "[DATA] raw stdev: "
        + ", ".join(f"ch{idx}={value:.2f}" for idx, value in enumerate(raw_stdev))
    )

    return CalibrationPoint(
        distance_m=distance_m,
        raw_mean=raw_mean,
        raw_stdev=raw_stdev,
        samples=len(samples),
    )


def collect_channel_points(ser: serial.Serial, channel: int, args: argparse.Namespace) -> list[CalibrationPoint]:
    print()
    print(f"[INFO] Calibrating ch{channel} with distances: " + ", ".join(f"{d * 100:.0f}cm" for d in args.distances_m))
    return [collect_point(ser, distance_m, args) for distance_m in args.distances_m]


def fit_channel(points: list[CalibrationPoint], channel: int) -> FitResult:
    xs = [point.raw_mean[channel] for point in points]
    ys = [point.distance_m * 100.0 for point in points]
    n = len(xs)

    sum_x = sum(xs)
    sum_y = sum(ys)
    sum_xx = sum(x * x for x in xs)
    sum_xy = sum(x * y for x, y in zip(xs, ys))
    denominator = n * sum_xx - sum_x * sum_x
    if abs(denominator) < 1e-9:
        raise RuntimeError(f"channel {channel}: raw values are too close to fit a line")

    k = (n * sum_xy - sum_x * sum_y) / denominator
    b = (sum_y - k * sum_x) / n
    predictions = [k * x + b for x in xs]
    residuals = [pred - y for pred, y in zip(predictions, ys)]
    rmse = (sum(error * error for error in residuals) / n) ** 0.5
    max_abs_error = max(abs(error) for error in residuals)

    mean_y = sum_y / n
    ss_tot = sum((y - mean_y) * (y - mean_y) for y in ys)
    ss_res = sum(error * error for error in residuals)
    r2 = 1.0 if ss_tot == 0.0 else 1.0 - (ss_res / ss_tot)

    return FitResult(
        channel=channel,
        k_cm_per_raw=k,
        b_cm=b,
        rmse_cm=rmse,
        max_abs_error_cm=max_abs_error,
        r2=r2,
    )


def print_fit(fit: FitResult) -> None:
    print(
        f"  ch{fit.channel}: "
        f"k={fit.k_cm_per_raw:.9g}, "
        f"b={fit.b_cm:.9g}, "
        f"rmse={fit.rmse_cm:.3f} cm, "
        f"max={fit.max_abs_error_cm:.3f} cm, "
        f"r2={fit.r2:.6f}"
    )


def apply_fit(ser: serial.Serial, fit: FitResult) -> None:
    print(
        f"[APPLY] ch{fit.channel}: "
        f"k={fit.k_cm_per_raw:.9g} cm/raw, b={fit.b_cm:.9g} cm"
    )
    ser.reset_input_buffer()
    send_line(ser, f"set {fit.channel}")
    time.sleep(0.2)
    send_line(ser, f"{fit.k_cm_per_raw:.9g}")
    time.sleep(0.2)
    send_line(ser, f"{fit.b_cm:.9g}")
    time.sleep(0.4)

    response = drain_text(ser, 0.2).strip()
    if response:
        print(response)


def save_output(path: str, records: list[dict[str, object]]) -> None:
    payload = {"calibrations": records}
    Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"[OK] Saved calibration data: {path}")


def append_kb_txt(path: str, fit: FitResult) -> None:
    if not path:
        return

    kb_path = Path(path)
    kb_path.parent.mkdir(parents=True, exist_ok=True)

    needs_header = not kb_path.exists() or kb_path.stat().st_size == 0
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    lines = []
    if needs_header:
        lines.append("timestamp\tchannel\tk_cm_per_raw\tb_cm\n")
    lines.append(
        f"{timestamp}\tch{fit.channel}\t{fit.k_cm_per_raw:.9g}\t{fit.b_cm:.9g}\n"
    )

    with kb_path.open("a", encoding="utf-8") as file:
        file.writelines(lines)

    print(f"[OK] Saved ch{fit.channel} k/b txt: {kb_path}")


def get_requested_channels(args: argparse.Namespace) -> set[int]:
    if args.channels is None:
        return set(range(ADC_CHANNEL_COUNT))
    return set(args.channels)


def should_apply_fit(args: argparse.Namespace, fit: FitResult) -> bool:
    if args.no_apply:
        return False
    if args.apply:
        return True
    return ask_yes_no(f"[ASK] Apply ch{fit.channel} k/b to the MCU now?", default=True)


def main() -> int:
    args = parse_args()

    if args.list_ports:
        print_ports()
        return 0

    port = args.port
    if port is None:
        port = choose_port()
        if port is None:
            print("[INFO] Calibration canceled.")
            return 2

    if args.samples <= 0:
        print("[FAIL] --samples must be positive.")
        return 2

    if args.check_samples <= 0:
        print("[FAIL] --check-samples must be positive.")
        return 2

    print("[CHECK] Before running this script:")
    print("  1. DT35 QA/Q2 output is set to 0-10V.")
    print("  2. DT35 speed is set as needed, usually Super Slow for stable calibration.")
    print("  3. DT35 Q2 near/far has been taught to your 50cm and 250cm reference points.")
    print("  4. MCU firmware is running and UART is connected.")
    print()

    records: list[dict[str, object]] = []
    fitted_channels: set[int] = set()
    remaining_channels = get_requested_channels(args)

    with serial.Serial(port, args.baud, timeout=0.2, write_timeout=2.0) as ser:
        print(f"[INFO] Opened {port} at {args.baud} baud.")

        while remaining_channels:
            channel = choose_channel(remaining_channels)
            if channel is None:
                break

            if not run_channel_check(ser, channel, args):
                print(f"[INFO] ch{channel} canceled before calibration.")
                if not ask_yes_no("[ASK] Choose another channel?", default=True):
                    break
                continue

            points = collect_channel_points(ser, channel, args)
            fit = fit_channel(points, channel)
            print()
            print("[RESULT] distance_cm = k * raw + b")
            print_fit(fit)

            if should_apply_fit(args, fit):
                apply_fit(ser, fit)
                append_kb_txt(args.kb_txt, fit)
                send_line(ser, "dis")
                print(f"[OK] Applied ch{channel} calibration and switched MCU output to dis mode.")
            else:
                print(f"[INFO] ch{channel} calibration was not applied to the MCU.")

            records.append({
                "channel": channel,
                "points": [asdict(point) for point in points],
                "fit": asdict(fit),
            })
            fitted_channels.add(channel)
            remaining_channels.remove(channel)

            if not remaining_channels:
                break
            if not ask_yes_no("[ASK] Continue calibrating another channel?", default=True):
                break

    if args.output and records:
        save_output(args.output, records)

    if fitted_channels:
        print("[OK] Calibrated channels: " + ", ".join(f"ch{channel}" for channel in sorted(fitted_channels)))
        return 0

    print("[INFO] No channel was calibrated.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
