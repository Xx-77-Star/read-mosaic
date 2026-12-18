"""Locate candidate mosaic boundaries in an original-resolution luminance array."""
import numpy as np


def _edges(z, offset):
    jumps = np.maximum(np.abs(np.diff(z, axis=1)) - 7, 0).sum(axis=0)
    peaks = (jumps > np.r_[0, jumps[:-1]]) & (jumps >= np.r_[jumps[1:], 0])
    x = np.flatnonzero(peaks & (jumps >= max(35, .1 * jumps.max(), 2.5 * np.median(jumps))))
    x = np.sort(x[np.argsort(jumps[x])[-64:]])
    return x + offset + 1, jumps[x] ** .5


def _fit(x, w, period):
    # Vote for a phase, then accept boundaries within JPEG / pixel rounding tolerance.
    tol = min(.23 * period, 1.1)
    d = x[:, None] - x
    d = d - np.rint(d / period) * period
    j = np.argmax((abs(d) <= tol) @ w)
    good = abs(d[j]) <= tol
    phase = np.average(x[good] - period * np.rint((x[good] - x[j]) / period), weights=w[good])
    # Prefer exact zero/half-cell or integer offsets only when observed pixels allow it.
    phase %= period
    for anchor in (0., .5 * period, round(phase)):
        r = (x[good] - anchor) / period
        if np.max(abs((r - np.rint(r)) * period)) <= .501:
            phase = anchor % period
            break
    err = abs(x - phase - np.rint((x - phase) / period) * period)
    good = err <= tol
    if not good.any():
        return None
    rms = np.average(err[good] ** 2, weights=w[good]) ** .5
    score = w[good].sum() / w.sum() - (.35 * rms + .85 * tol) / period
    return float(score), int(good.sum()), float(period), float(phase), round(float(rms), 3)


def _estimate(x, w, size):
    if len(x) < 4 or np.ptp(x) < 9:
        return None
    # Fourier peaks of the sparse edge positions. The phase estimate rejects outliers.
    span = np.ptp(x)
    freq = np.linspace(max(1.8 / span, 1/256), 1/3, min(16000, 8 * span))
    amp = abs(np.exp(2j * np.pi * freq[:, None] * x) @ w) / w.sum()
    peaks = np.flatnonzero((amp >= .62) & (amp > np.r_[0, amp[:-1]]) & (amp >= np.r_[amp[1:], 0]))
    fits = []
    for i in peaks[np.argsort(amp[peaks])[-6:]]:
        p = 1 / freq[i]
        k = np.rint((x - x[0]) / p)
        r = x - p * k
        ok = abs(r - np.median(r)) < 1.6
        if ok.sum() < 4 or np.ptp(k[ok]) == 0:
            continue
        p = float(np.polyfit(k[ok], x[ok], 1)[0])
        if p < 2.95:
            continue
        for q in (round(p), size / max(1, round(size / p)), p):
            fit = _fit(x, w, q)
            if fit and fit[0] >= .66 and fit[1] >= 4:
                fits.append(fit)
                if fit[-1] < .37 and fit[1] >= ok.sum():
                    break
    return max(fits, key=lambda t: t[0] + .005 * np.log(t[2]), default=None)


def detect(a, box):
    """Return [x pitch, y pitch, x phase, y phase] in full-image coordinates or None."""
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= a.shape[1] and 0 <= y0 < y1 <= a.shape[0]):
        raise ValueError("探测框超出图像范围或为空")
    z = np.asarray(a[y0:y1, x0:x1], dtype=np.float32)
    result = {"grid": None, "evidence": {}, "notes": []}
    notes = result["notes"]
    if min(z.shape) < 4 or np.ptp(z) < 12:
        notes.append("区域过小或近似纯色，没有足够的亮度跳变。")
        return result
    axes = [_edges(z, x0), _edges(z.T, y0)]
    fits = [_estimate(*e, size) for e, size in zip(axes, a.shape[::-1])]
    if any(fits):
        i = max(range(2), key=lambda n: fits[n][1] * fits[n][0] if fits[n] else 0)
        j = 1 - i
        if len(axes[j][0]):
            same = _fit(*axes[j], fits[i][2])
            if same and same[0] >= .59 and (not fits[j] or fits[j][1] < 6 or same[0] >= fits[j][0] - .015):
                fits[j] = same
                if same[1] < 6:
                    notes.append(f"{'xy'[j]} 轴边界较少，借用另一轴的步长，假定为正方形。")
    for name, (x, w), fit in zip("xy", axes, fits):
        result["evidence"][name] = dict(edges=x.tolist(), inliers=fit[1] if fit else 0,
                                       error=fit[-1] if fit else None)
    if not all(fits):
        notes.append("两轴无法同时拟合。请缩紧探测框并保留尽量多的整格边界。")
    else:
        result["grid"] = [t[b] for b in (2, 3) for t in fits]
        notes.append("相位指格子边界。周期吻合不代表已证实取样方式，需用可见笔画交叉核对。")
    return result
