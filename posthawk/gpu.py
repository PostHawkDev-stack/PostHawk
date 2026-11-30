"""Ask the graphics card driver how much memory is free (NVIDIA cards only).

A helper for plugins and for the Plugins page: "say what each plugin costs
before loading it". It only runs the driver's own nvidia-smi tool and reads
its answer. Nothing is changed. On a PC without it, the answer is simply empty.
"""
import os
import subprocess


def parse(text):
    """Lines like '0, Quadro P6000, 24576, 312, 24264' -> a list of
    {'index', 'name', 'total', 'used', 'free'} with memory in MiB."""
    out = []
    for line in text.strip().splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) < 5:
            continue
        try:
            out.append({"index": int(p[0]), "name": p[1], "total": int(p[2]), "used": int(p[3]), "free": int(p[4])})
        except ValueError:
            continue
    return out


def gpu_info():
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,name,memory.total,memory.used,memory.free",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
            creationflags=0x08000000 if os.name == "nt" else 0)     # no console window flash on Windows
        return parse(r.stdout) if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        return []


def free_mb(index):
    """The info for one card (numbered as nvidia-smi numbers them), or None."""
    for g in gpu_info():
        if g["index"] == index:
            return g
    return None


def describe(cards):
    """['GPU 0  Quadro P6000: 13.1 GB free of 24.0 GB', ...]"""
    return [f"GPU {g['index']}  {g['name']}: {g['free'] / 1024:.1f} GB free of {g['total'] / 1024:.1f} GB"
            for g in cards]
