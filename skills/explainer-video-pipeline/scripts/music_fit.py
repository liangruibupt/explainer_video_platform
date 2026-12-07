"""Fit a long music track to a video's scene cuts (used by mix_bgm.py).

YuE2 background music comes out 3-5 minutes long with its own intro and outro, while a
video is usually 1-3 minutes. Trimming the track and fading it out ends the video in the
middle of a phrase. Instead, plan() keeps the track's opening for the first part of the
video and its real ending for the last part, joined by one short crossfade that sits on
a scene cut (where the picture changes anyway). Both sides of the seam are snapped to a
musical onset, so the beat carries across the join.

Everything works on seconds. onsets() needs numpy; plan() is pure Python.
"""
import json
import os
import subprocess

SR = 11025          # analysis sample rate
HOP = 256           # ~23 ms analysis hop
XF = 1.5            # seam crossfade, seconds
MIN_PART = 8.0      # each side of the seam keeps at least this much music
CUT_SNAP = 0.75     # the seam may move this far from the scene cut to land on an onset
SRC_SNAP = 1.5      # the tail's start may move this far to land on an onset
TAIL_MAX = 40.0     # the ending part is about half the video, at most this long


def scene_cuts(durations_path: str, fps: int = 30) -> list:
    """Scene start times in seconds after the first scene (narrate.py durations.json)."""
    frames = json.load(open(durations_path))
    out, t = [], 0
    for n in frames[:-1]:
        t += n
        out.append(t / fps)
    return out


def onsets(path: str, ffmpeg: str) -> list:
    """Onset times (s): peaks of the positive change in log energy, at most ~4 per second."""
    import numpy as np
    raw = subprocess.run([ffmpeg, '-v', 'error', '-i', path, '-ac', '1', '-ar', str(SR),
                          '-f', 's16le', '-'], check=True, capture_output=True).stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
    n = len(x) // HOP
    if n < 4:
        return []
    e = np.log10((x[:n * HOP].reshape(n, HOP) ** 2).mean(axis=1) + 1e-8)
    flux = np.maximum(np.diff(e, prepend=e[0]), 0)
    k = 11                                        # local mean over ~0.25 s
    base = np.convolve(flux, np.ones(k) / k, mode='same')
    thr = base + 0.5 * flux.std()
    gap = int(0.25 * SR / HOP)                    # peaks at least 0.25 s apart
    out, last = [], -gap
    for i in range(1, n - 1):
        if flux[i] > thr[i] and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1] and i - last >= gap:
            out.append(round(i * HOP / SR, 3)); last = i
    return out


def _nearest(points, t, win):
    best = min(points, key=lambda p: abs(p - t), default=None)
    return best if best is not None and abs(best - t) <= win else None


def plan(T: float, L: float, cuts: list, ons: list) -> dict | None:
    """Splice plan for a T-second video and an L-second track, or None (loop instead).

    Returns {"seam": output time of the join, "cut": the scene cut it sits on,
    "tail_src": where in the track the ending part starts, "on_beat": [head, tail]}.
    The output is head = track[0:seam] then track[tail_src:], so it ends at track time
    tail_src + (T - seam) <= L (the real ending, cut by at most SRC_SNAP)."""
    if L < T + XF + 2:
        return None
    want = T - min(T / 2, TAIL_MAX)               # ideal seam time
    ok = [c for c in cuts if c >= MIN_PART and T - c >= MIN_PART]
    if not ok:
        return None
    cut = min(ok, key=lambda c: abs(c - want))
    h = _nearest(ons, cut, CUT_SNAP)
    seam = h if h is not None else cut
    nominal = L - (T - seam)
    if nominal < seam + XF:                       # head and tail would overlap
        return None
    # prefer an onset at or before the nominal start, so the track's last bar still plays
    early = [p for p in ons if nominal - SRC_SNAP <= p <= nominal]
    t = max(early) if early else _nearest(ons, nominal, SRC_SNAP)
    tail_src = t if t is not None else nominal
    return {"seam": round(seam, 3), "cut": round(cut, 3), "tail_src": round(tail_src, 3),
            "on_beat": [h is not None, t is not None]}


def filtergraph(p: dict, T: float, inp: str = '0:a') -> str:
    """ffmpeg filter (one input) producing [m]: head, crossfade centred on the seam, tail."""
    s, t0, hx = p["seam"], p["tail_src"], XF / 2
    return (f'[{inp}]asplit=2[h0][t0];'
            f'[h0]atrim=0:{s + hx:.3f},asetpts=PTS-STARTPTS[h];'
            f'[t0]atrim=start={max(t0 - hx, 0):.3f},asetpts=PTS-STARTPTS[t];'
            f'[h][t]acrossfade=d={XF}:c1=tri:c2=tri,apad,atrim=0:{T:.3f}[m]')


def describe(p: dict, T: float, L: float) -> str:
    beat = {(True, True): 'both sides on an onset', (True, False): 'head on an onset',
            (False, True): 'tail on an onset', (False, False): 'no onset nearby'}[tuple(p["on_beat"])]
    end = p["tail_src"] + (T - p["seam"])
    return (f'fit seam {p["seam"]:.2f}s (scene cut {p["cut"]:.2f}s), ending from '
            f'{p["tail_src"]:.2f}s, track ends {end:.2f}/{L:.2f}s, {beat}')


if __name__ == '__main__':  # quick look: music_fit.py MUSIC DURATIONS.json T
    import sys
    ff = os.environ.get('FFMPEG', 'ffmpeg')
    fp = os.environ.get('FFPROBE', 'ffprobe')
    L = float(subprocess.check_output([fp, '-v', 'error', '-show_entries', 'format=duration',
                                       '-of', 'csv=p=0', sys.argv[1]]).decode())
    T = float(sys.argv[3])
    pl = plan(T, L, scene_cuts(sys.argv[2]), onsets(sys.argv[1], ff))
    print(describe(pl, T, L) if pl else 'no fit (loop)')
