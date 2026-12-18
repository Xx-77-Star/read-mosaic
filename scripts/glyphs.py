"""Calibrate a typeface against visible, same-size characters. Read-only."""
import glob
from pathlib import Path

import numpy as np
from PIL import ImageFont

BUNDLED = Path(__file__).resolve().parent.parent / "assets" / "OPPO Sans 4.0.ttf"


def norm(a, colors):
    bg, ink = colors
    if not 0 <= min(colors) <= max(colors) <= 255 or abs(ink - bg) < 5:
        raise ValueError("请检查 colors 中的背景、笔画灰度")
    return np.clip((a.astype(float) - bg) / (ink - bg), 0, 1)


def references(a, p, refs, colors):
    result = {}
    for x, y, text, *palette in refs:
        for i, c in enumerate(text):
            l = x + p*i
            if x < 0 or y < 0 or y+p > len(a) or l+p > a.shape[1]:
                raise ValueError("清晰样字超出图片范围")
            m = norm(a[y:y+p, l:l+p], palette or colors)
            if m.max() > .35:
                result.setdefault(c, m)
    return result


def stock_fonts():
    yield {"path": "oppo", "weights": [400, 417, 460]}
    for pattern, index in [
        ("/System/Library/AssetsV2/com_apple_MobileAsset_Font*/*/AssetData/PingFang.ttc", 3),
        ("/System/Library/Fonts/PingFang.ttc", 3),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
        ("C:/Windows/Fonts/msyh.ttc", 0),
    ]:
        for f in glob.glob(pattern)[:1]:
            yield {"path": f, "index": index}


def font_for(d, s):
    file = BUNDLED if d["path"] == "oppo" else Path(d["path"]).expanduser()
    f = ImageFont.truetype(str(file), int(round(d["size"]*s)), index=d.get("index", 0))
    if d.get("weight") is not None:
        f.set_variation_by_axes([d["weight"]])
    return f


def mask(c, f):
    m, offset = f.getmask2(c, mode="L", anchor="ls")
    return np.asarray(m, dtype=np.uint8).reshape(m.size[::-1]), offset


def draw(m, p, s, dx, baseline):
    ink, (x, y) = m
    h, w = ink.shape
    x += int(round(dx*s))
    y += int(round(baseline*s))
    out = np.zeros((p*s, p*s), np.uint8)
    l, t, r, b = max(0, x), max(0, y), min(p*s, x+w), min(p*s, y+h)
    if l < r and t < b:
        out[t:b, l:r] = ink[t-y:b-y, l-x:r-x]
    return out.reshape(p, s, p, s).mean(axis=(1, 3)) / 255


def coarse_fit(font, p, refs):
    # Search a shared baseline and x offset. Never optimize each letter independently.
    pad = max(4, round(.15*p))
    losses = np.zeros((2*pad+1, 2*pad+1))
    base = round(p*.82)
    for c, obs in refs.items():
        g = draw(mask(c, font), p+2*pad, 1, pad, pad+base)
        views = np.lib.stride_tricks.sliding_window_view(g, (p, p))
        losses += np.einsum("ijkl,ijkl->ij", views, views, optimize=False)
        losses -= 2*np.einsum("ijkl,kl->ij", views, obs, optimize=False)
        losses += np.sum(obs*obs)
    yi, xi = np.unravel_index(losses.argmin(), losses.shape)
    return float(losses.min()), int(pad-xi), int(pad+base-yi)


def calibrate(cfg, p, refs):
    if cfg.get("font"):
        chosen = dict(cfg["font"])
        chosen.setdefault("scale", 6)
    else:
        if not refs:
            raise ValueError("自动校准需要 refs 中的清晰样字，也可手填 font")
        train = dict(list(refs.items())[:5])
        trial = []
        for spec in cfg.get("fonts") or stock_fonts():
            for wt in spec.get("weights", [None]):
                for size in spec.get("sizes", range(max(5, p-3), p+2)):
                    d = dict(path=spec["path"], index=spec.get("index", 0), weight=wt, size=size)
                    loss, dx, bl = coarse_fit(font_for(d, 1), p, train)
                    trial.append((loss, dict(d, dx=dx, baseline=bl)))
        if not trial:
            raise ValueError("没有可校准的字体")
        best = float("inf")
        # Retain nearby sizes, as the coarse pixel fit can miss a fractional offset.
        seen = {}
        for _, d in sorted(trial, key=lambda q: q[0]):
            k = d["path"], d["index"], d["weight"]
            if seen.get(k, 0) >= 3:
                continue
            seen[k] = seen.get(k, 0)+1
            for s in [1, 6]:
                ft = font_for(d, s)
                masks = {c: mask(c, ft) for c in train}
                corr = [0] if s == 1 else [0, -2, 2, -4, 4, -6, 6]
                for ix in corr:
                    for iy in corr:
                        x, y = d["dx"]+ix/s, d["baseline"]+iy/s
                        loss = sum(np.mean((draw(m, p, s, x, y) - train[c])**2)
                                   for c, m in masks.items())/len(masks)
                        if loss < best:
                            best, chosen = loss, dict(d, scale=s, dx=x, baseline=y)
    s = chosen["scale"]
    if not isinstance(s, int) or not 1 <= s <= 12:
        raise ValueError("font.scale 应为 1 到 12 的整数")
    f = font_for(chosen, s)
    missing = mask(chr(0x10FFFF), f)[0]

    def render(c):
        m = mask(c, f)
        if not c.isspace() and (not m[0].size or np.array_equal(m[0], missing)):
            return None
        return draw(m, p, s, chosen["dx"], chosen["baseline"])

    errors = []
    for c, obs in refs.items():
        g = render(c)
        if g is not None:
            errors.append(np.mean((g-obs)**2))
    return render, {"font": chosen, "ref_count": len(errors),
                    "ref_rmse": round(float(np.sqrt(np.mean(errors))), 4) if errors else None}
