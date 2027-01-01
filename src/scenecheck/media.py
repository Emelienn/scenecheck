"""Bounded local frame extraction, PNG output and simple visual descriptors."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import zlib

from .manifest import STILL_EXT

W, H = 144, 256
TIMEOUT = 35


class MediaError(RuntimeError):
    pass


@dataclass(frozen=True)
class Frame:
    time: float
    pixels: bytes
    hash: int
    histogram: tuple[float, ...]


def run(args: list[str], *, timeout: int = TIMEOUT) -> bytes:
    try:
        p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, check=False)
    except FileNotFoundError as e:
        raise MediaError(f"required program not found: {args[0]}") from e
    except subprocess.TimeoutExpired as e:
        raise MediaError(f"{args[0]} exceeded {timeout}s timeout") from e
    if p.returncode:
        # Avoid echoing absolute file paths, binary content or sensitive metadata.
        raise MediaError(f"{args[0]} could not read or decode the media (exit {p.returncode})")
    return p.stdout


def positive_float(v) -> float | None:
    try:
        x = float(v)
        return x if math.isfinite(x) and x > 0 else None
    except (TypeError, ValueError):
        return None


def fraction(v) -> float | None:
    if not isinstance(v, str) or "/" not in v:
        return positive_float(v)
    a, b = v.split("/", 1)
    x, y = positive_float(a), positive_float(b)
    return x / y if x and y else None


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def probe(path: Path) -> dict:
    if not path.is_file():
        raise MediaError("media file is missing or not a regular file")
    raw = run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
               "-show_streams", "-show_format", "-of", "json", str(path)])
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise MediaError("ffprobe returned invalid JSON") from e
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise MediaError("no video/image stream")
    width, height = video.get("width"), video.get("height")
    if not all(type(v) is int and 0 < v <= 32768 for v in (width, height)):
        raise MediaError("unsupported or invalid visual dimensions")
    # FFmpeg autorotates during extraction. Use rotation metadata for display geometry.
    rotation = 0
    for side in video.get("side_data_list", []):
        if "rotation" in side:
            rotation = side["rotation"]
            break
    else:
        rotation = video.get("tags", {}).get("rotate", 0)
    try:
        rotation = int(round(float(rotation))) % 360
    except (ValueError, TypeError, OverflowError):
        rotation = 0
    display_w, display_h = (height, width) if rotation in (90, 270) else (width, height)
    sar = fraction(video.get("sample_aspect_ratio", "").replace(":", "/")) or 1.0
    aspect = (width / height) * sar
    if rotation in (90, 270):
        aspect = 1 / aspect
    fmt = data.get("format", {})
    still = path.suffix.lower() in STILL_EXT
    duration = positive_float(video.get("duration")) or positive_float(fmt.get("duration"))
    fps = fraction(video.get("avg_frame_rate")) or fraction(video.get("r_frame_rate"))
    return {
        "kind": "image" if still else "video", "width": display_w, "height": display_h,
        "encoded_width": width, "encoded_height": height,
        "rotation": rotation, "aspect_ratio": round(aspect, 6),
        "duration": round(duration, 6) if duration and not still else None,
        "fps": round(fps, 6) if fps and not still else None,
        "codec": video.get("codec_name", "unknown"), "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
        "file_bytes": path.stat().st_size, "sha256": sha256(path),
    }


def descriptor(pixels: bytes) -> tuple[int, tuple[float, ...]]:
    if len(pixels) != W * H * 3:
        raise MediaError("unexpected frame size")
    # dHash: compare average luminance in 9x8 thumbnail cells.
    means = []
    for y in range(8):
        for x in range(9):
            total = 0
            cnt = 0
            for yy in range(y * H // 8, (y + 1) * H // 8, 2):
                for xx in range(x * W // 9, (x + 1) * W // 9, 2):
                    i = (yy * W + xx) * 3
                    r, g, b = pixels[i:i + 3]
                    total += 299 * r + 587 * g + 114 * b
                    cnt += 1
            means.append(total / cnt)
    dhash = 0
    for y in range(8):
        for x in range(8):
            dhash = (dhash << 1) | int(means[y * 9 + x] > means[y * 9 + x + 1])
    counts = [0] * 64
    for i in range(0, len(pixels), 3):
        r, g, b = pixels[i:i + 3]
        counts[((r >> 6) << 4) | ((g >> 6) << 2) | (b >> 6)] += 1
    return dhash, tuple(c / (W * H) for c in counts)


def distances(a: Frame, b: Frame) -> tuple[int, float]:
    return (a.hash ^ b.hash).bit_count(), round(sum(abs(x - y) for x, y in zip(a.histogram, b.histogram)) / 2, 6)


def pixel_distance(a: Frame, b: Frame) -> float:
    # Unlike a histogram, this preserves spatial pixel differences.
    return round(sum(abs(x - y) for x, y in zip(a.pixels, b.pixels)) / (255 * len(a.pixels)), 6)


def extract(path: Path, t: float) -> Frame:
    args = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "1",
            "-filter_threads", "1", "-protocol_whitelist", "file,pipe"]
    if t:
        args += ["-ss", f"{t:.6f}"]
    args += ["-i", str(path), "-map", "0:V:0", "-an", "-sn",
             "-vf", f"scale={W}:{H}:force_original_aspect_ratio=decrease,setsar=1,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black",
             "-frames:v", "1", "-pix_fmt", "rgb24", "-threads", "1", "-f", "rawvideo", "pipe:1"]
    pixels = run(args)
    h, hist = descriptor(pixels)
    return Frame(round(t, 6), pixels, h, hist)


def sample(path: Path, meta: dict, count: int) -> list[Frame]:
    duration, fps = meta["duration"], meta["fps"]
    if meta["kind"] == "image" or not duration:
        times = [0.0]
    else:
        end = max(0.0, duration - (1 / fps if fps else .08))
        # One sample means center, otherwise spread over the interior.
        times = [min(end, duration * ((n + .5) / count)) for n in range(count)]
        if fps:
            # Distinct eligible frame intervals. Never inflate sample count on very short clips.
            times = [min(end, math.floor(t * fps + 1e-6) / fps) for t in times]
        times = sorted(set(round(t, 6) for t in times))
    frames = []
    for t in times:
        try:
            frames.append(extract(path, t))
        except MediaError:
            if not frames:
                if not t:
                    raise
                frames.append(extract(path, 0.0))
            # Some codecs report a duration longer than the actual last frame.
            # Missing later samples remain transparent in the count.
    if not frames:
        raise MediaError("no decodable frames")
    return frames


def png(path: Path, width: int, height: int, pixels: bytes) -> None:
    if len(pixels) != width * height * 3:
        raise ValueError("RGB size mismatch")
    def chunk(tag, b):
        return struct.pack(">I", len(b)) + tag + b + struct.pack(">I", zlib.crc32(tag + b) & 0xFFFFFFFF)
    rows = bytearray()
    for y in range(height):
        rows += b"\x00" + pixels[y * width * 3:(y + 1) * width * 3]
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
                     chunk(b"IDAT", zlib.compress(rows, level=6)) + chunk(b"IEND", b""))


def sheet(path: Path, frames: list[Frame | None], *, cols: int = 5) -> None:
    cols = min(cols, max(1, len(frames)))
    rows = max(1, math.ceil(len(frames) / cols))
    gap = 8
    width, height = cols * W + (cols + 1) * gap, rows * H + (rows + 1) * gap
    # Solid gray placeholder cells for unreadable selected shots.
    canvas = bytearray(b"\x19\x28\x37" * (width * height))
    placeholder = b"\x4b\x55\x63" * (W * H)
    for n, frame in enumerate(frames):
        ox, oy = gap + (n % cols) * (W + gap), gap + (n // cols) * (H + gap)
        px = frame.pixels if frame else placeholder
        for y in range(H):
            i = ((oy + y) * width + ox) * 3
            canvas[i:i + W * 3] = px[y * W * 3:(y + 1) * W * 3]
    png(path, width, height, bytes(canvas))
