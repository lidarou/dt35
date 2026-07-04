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
DEFAULT_DISTANCES_M = "0.1,0.2,0.3,0.5,0.8,1.2,1.7,2.1,2.5"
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
        default=parse_channel_list("0,1,2,3"),
        help="Comma-separated channels to fit/apply. Default: 0,1,2,3.",
    )
    parser.add_argument("--samples", type=int, default=20, help="Raw frames per distance point. Default: 20.")
    parser.add_argument("--settle-s", type=float, default=1.0, help="Delay before sampling each point.")
    parser.add_argument("--sample-timeout-s", type=float, default=15.0, help="Timeout for collecting one point.")
    parser.add_argument("--apply", action="store_true", help="Apply fitted k/b to the MCU without prompting.")
    parser.add_argument("--no-apply", action="store_true", help="Only print the fitted k/b values.")
    parser.add_argument("--output", help="Optional JSON path for saving raw means and fit results.")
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


def drain_text(ser: serial.Serial, seconds: float) -> str:
    deadline = time.monotonic() + seconds
    chunks: list[str] = []
    while time.monotonic() < deadline:
        raw_line = ser.readline()
        if raw_line:
            chunks.append(raw_line.decode("ascii", errors="ignore"))
    return "".join(chunks)


def collect_point(ser: serial.Serial, distance_m: float, args: argparse.Namespace) -> CalibrationPoint:
    print()
    input(f"[STEP] Place target at {distance_m:.3f} m, then press Enter...")

    ser.reset_input_buffer()
    send_line(ser, "raw")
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


def save_output(path: str, points: list[CalibrationPoint], fits: list[FitResult]) -> None:
    payload = {
        "points": [asdict(point) for point in points],
        "fits": [asdict(fit) for fit in fits],
    }
    Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"[OK] Saved calibration data: {path}")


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

    print("[CHECK] Before running this script:")
    print("  1. DT35 QA/Q2 output is set to 0-10V.")
    print("  2. DT35 speed is set as needed, usually Super Slow for stable calibration.")
    print("  3. DT35 Q2 near/far has been taught to your 10cm and 250cm reference points.")
    print("  4. MCU firmware is running and UART is connected.")
    print()

    with serial.Serial(port, args.baud, timeout=0.2, write_timeout=2.0) as ser:
        print(f"[INFO] Opened {port} at {args.baud} baud.")
        points = [collect_point(ser, distance_m, args) for distance_m in args.distances_m]

        fits = [fit_channel(points, channel) for channel in args.channels]
        print()
        print("[RESULT] distance_cm = k * raw + b")
        for fit in fits:
            print(
                f"  ch{fit.channel}: "
                f"k={fit.k_cm_per_raw:.9g}, "
                f"b={fit.b_cm:.9g}, "
                f"rmse={fit.rmse_cm:.3f} cm, "
                f"max={fit.max_abs_error_cm:.3f} cm, "
                f"r2={fit.r2:.6f}"
            )

        if args.output:
            save_output(args.output, points, fits)

        should_apply = args.apply
        if args.no_apply:
            should_apply = False
        elif not args.apply:
            answer = input("[ASK] Apply these k/b values to the MCU now? [y/N] ")
            should_apply = answer.strip().lower() in {"y", "yes"}

        if should_apply:
            for fit in fits:
                apply_fit(ser, fit)
            send_line(ser, "dis")
            print("[OK] Applied calibration and switched MCU output to dis mode.")
        else:
            print("[INFO] Calibration was not applied to the MCU.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
