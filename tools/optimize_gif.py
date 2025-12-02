#!/usr/bin/env python3
"""
optimize_gif.py

Small helper to reduce pixelation / improve quality of animated GIFs by
re-encoding with ffmpeg using palettegen + paletteuse and lanczos scaling.

If ffmpeg is NOT present this script will try a Pillow-based fallback
that resamples frames with LANCZOS and writes a GIF (less powerful than
ffmpeg's palette optimizations but works offline).

Usage:
  python tools/optimize_gif.py input.gif output.gif --scale 2 --fps 15

Options:
  --scale N       Upscaling multiplier (e.g. 2 -> double size). Mutually exclusive with --width.
  --width W       Target width in pixels (preserve aspect ratio)
  --fps F         Target frames per second (optional — lower reduces size and may improve smoothness)
  --webp          Output webp instead of gif (better quality/compression, supported by Discord for avatars/banners)

Notes:
 - ffmpeg is strongly recommended for best output (palette generation + usage)
 - Resulting GIF will usually look sharper and have fewer blocky artifacts.
 - If you plan to use the result as a Discord banner, consider outputting webp and setting appropriate dimensions.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

try:
    from PIL import Image, ImageSequence
except Exception:
    Image = None


def has_ffmpeg() -> bool:
    return shutil.which('ffmpeg') is not None


def run_ffmpeg(input_path: Path, output_path: Path, scale: int | None, target_width: int | None, fps: int | None, to_webp: bool) -> int:
    # Use palettegen/paletteuse method for high-quality GIFs
    tmp_palette = output_path.parent / (output_path.stem + '_palette.png')
    vf_parts = []
    if fps:
        vf_parts.append(f'fps={fps}')
    if target_width:
        vf_parts.append(f'scale={target_width}:-1:flags=lanczos')
    elif scale and scale != 1:
        vf_parts.append(f'scale=iw*{scale}:ih*{scale}:flags=lanczos')

    vf = ','.join(vf_parts) if vf_parts else 'fps=15'

    if to_webp:
        # direct webp re-encode; ffmpeg handles animated webp well
        cmd_webp = [
            'ffmpeg', '-y', '-i', str(input_path),
            '-vf', vf,
            '-lossless', '0', '-compression_level', '6', '-q:v', '50',
            str(output_path)
        ]
        print('Running:', ' '.join(cmd_webp))
        return subprocess.call(cmd_webp)

    # generate palette
    cmd_palette = ['ffmpeg', '-y', '-i', str(input_path), '-vf', vf + ',palettegen', str(tmp_palette)]
    print('Generating palette ->', ' '.join(cmd_palette))
    r1 = subprocess.call(cmd_palette)
    if r1 != 0:
        print('ffmpeg palette generation failed')
        return r1

    # use palette
    cmd_use = [
        'ffmpeg', '-y', '-i', str(input_path), '-i', str(tmp_palette),
        '-lavfi', vf + '[x];[x][1:v] paletteuse=dither=bayer:bayer_scale=5',
        str(output_path)
    ]
    print('Encoding optimized gif ->', ' '.join(cmd_use))
    r2 = subprocess.call(cmd_use)

    try:
        tmp_palette.unlink()
    except Exception:
        pass
    return r2


def pillow_fallback(input_path: Path, output_path: Path, scale: int | None, target_width: int | None, fps: int | None, to_webp: bool) -> int:
    if Image is None:
        print('Pillow is not installed. Please `pip install pillow` or install ffmpeg for best results.')
        return 2

    im = Image.open(input_path)
    frames = []

    target_size = None
    if target_width:
        # compute target size from first frame
        w, h = im.size
        target_size = (target_width, int(h * (target_width / w)))
    elif scale and scale != 1:
        target_size = (int(im.width * scale), int(im.height * scale))

    for i, frame in enumerate(ImageSequence.Iterator(im)):
        frame = frame.convert('RGBA')
        if target_size:
            frame = frame.resize(target_size, resample=Image.LANCZOS)
        # convert back to P mode for GIF
        frames.append(frame.convert('P', palette=Image.ADAPTIVE))

    if to_webp:
        # Save animated webp
        frames[0].save(str(output_path), save_all=True, append_images=frames[1:], format='WEBP', duration=im.info.get('duration', 100), loop=0)
    else:
        frames[0].save(str(output_path), save_all=True, append_images=frames[1:], format='GIF', duration=im.info.get('duration', 100), loop=0)

    return 0


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser()
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--scale', type=int, default=None)
    parser.add_argument('--width', type=int, default=None)
    parser.add_argument('--fps', type=int, default=None)
    parser.add_argument('--webp', action='store_true', help='Output animated webp instead of gif')

    args = parser.parse_args(argv)

    if not args.input.exists():
        print('Input file not found:', args.input)
        return 2

    to_webp = args.webp or args.output.suffix.lower() in ('.webp',)

    if has_ffmpeg():
        rc = run_ffmpeg(args.input, args.output, args.scale, args.width, args.fps, to_webp)
        if rc == 0:
            print('Success. Output:', args.output)
            return 0
        print('ffmpeg failed; trying Pillow fallback')

    rc = pillow_fallback(args.input, args.output, args.scale, args.width, args.fps, to_webp)
    if rc == 0:
        print('Success (Pillow) ->', args.output)
    else:
        print('Failed to generate optimized file')
    return rc


if __name__ == '__main__':
    raise SystemExit(main())
