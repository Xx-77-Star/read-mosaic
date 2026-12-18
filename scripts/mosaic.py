#!/usr/bin/env python3
"""Read-only screenshot analysis. The bundled reference face is OPPO Sans 4.0."""
import argparse
import json
import math
from pathlib import Path
import sys
import numpy as np
from PIL import Image, ImageOps

from glyphs import calibrate, norm, references
from grid import detect

PUNCT = "，。！？、；：…—～“”‘’（）《》【】　"
FIXED = PUNCT + "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"


def read(path):
    with Image.open(path) as im:
        return np.asarray(ImageOps.exif_transpose(im).convert("L"))


def common():
    return "".join(bytes([i, j]).decode("gb2312", errors="ignore")
                   for i in range(176, 216) for j in range(161, 255))


def axis(l, r, step, phase, delta):
    if not 2 <= step <= 4096 or abs(delta) >= step/2:
        raise ValueError("网格步长或取样偏移不合理")
    for k in range(math.floor((l-phase)/step)-1, math.ceil((r-phase)/step)+1):
        a = phase + k*step
        center = math.floor(a+step/2+delta+1e-8)
        if l <= center < r:
            yield center, math.floor(a+.5), math.floor(a+step+.5)


def cells(a, cfg, grid):
    x, y, p, n = cfg["line"]
    l, t, r, b = cfg["box"]
    sx, sy, px, py = grid
    dx, dy = cfg.get("offset", [0, 0])
    for cy, y1, y2 in axis(max(t,y), min(b,y+p), sy, py, dy):
        for cx, x1, x2 in axis(max(l,x), min(r,x+p*n), sx, px, dx):
            if any(u<=cx<v and w<=cy<z for u,w,v,z in cfg.get("exclude", [])):
                continue
            mx, my = min(2, (x2-x1)//4), min(2, (y2-y1)//4)
            block = a[max(y1+my,0):min(y2-my,len(a)),max(x1+mx,0):min(x2-mx,a.shape[1])]
            if not block.size or block.std() > cfg.get("flat_sd", 8):
                continue
            yield cx, cy, float(np.median(block)), (max(x1,0), max(y1,0), x2, y2)


def observe(a, cfg, points):
    x, y, p, n = cfg["line"]
    observed = np.full((n, p, p), np.nan, dtype=np.float32)
    for cx, cy, value, _ in points:
        i, u = divmod(cx-x, p)
        observed[i, cy-y, u] = value
    # Only user-identified, unpixelated fragments can constrain the full stroke shape.
    for l, t, r, b in cfg.get("visible", []):
        if not (x<=l<r<=x+p*n and y<=t<b<=y+p):
            raise ValueError("visible 中的残笔框应位于 line 内")
        for col in range(l, r):
            i, u = divmod(col-x, p)
            observed[i, t-y:b-y, u] = a[t:b, col]
    return observed


def verification(a, truth, points):
    if a.shape != truth.shape:
        raise ValueError("两张图的像素尺寸不一致，请先核实位置和比例")
    if not points:
        return {"note": "没有有效的平坦格子"}
    raw = np.array([z for _,_,z,_ in points])
    samples = np.array([truth[y, x] for x,y,_,_ in points], float)
    avgs = np.array([truth[t:b,l:r].mean() for *_,(l,t,r,b) in points])
    def metric(v):
        err = abs(raw-v)
        return dict(mae=round(float(err.mean()),2), p90=round(float(np.percentile(err,90)),2),
                    within_10=int(sum(err<=10)))
    return {"count": len(points), "center": metric(samples), "mean": metric(avgs)}


def match(a, cfg, obs):
    x, y, p, n = cfg["line"]
    colors = cfg["colors"]
    refs = references(a, p, cfg.get("refs", []), colors)
    render, fit = calibrate(cfg, p, refs)
    queries = list(dict.fromkeys(cfg.get("queries", [])))
    if any(len(q)!=n for q in queries):
        raise ValueError("queries 每句必须与格数相等。半角、变宽、合字请单独排版检验")
    wanted = list(dict.fromkeys("".join(queries) + cfg.get("include", "") + "".join(refs)))
    pool = list(dict.fromkeys("".join(wanted)+FIXED+(common() if cfg.get("common") else "")))
    masks, labels, excluded = [], [], []
    for c in pool:
        m = refs.get(c)
        if m is None:
            m = render(c)
        if m is None:
            excluded.append(c)
        else:
            masks.append(np.rint(m*255).astype(np.uint8))
            labels.append(c)
    if not masks:
        raise ValueError("没有可用字形")
    bank = np.stack(masks)
    rows, query_errors = [], {q:[] for q in queries}
    band = float(cfg.get("band", .08))
    if not 0 <= band <= 1:
        raise ValueError("band 应在 0 到 1 之间")
    for idx, raw in enumerate(obs):
        valid = np.isfinite(raw)
        values = raw[valid].astype(int).tolist()
        row = {"pos":idx+1, "samples":len(values)}
        if len(values) <= 20:
            row["gray"] = values
        rows.append(row)
        if not values:
            row["note"] = "无观测，保留未知"
            for q in queries:
                query_errors[q].append(None)
            continue
        target = norm(raw[valid], colors)
        errs = np.sqrt(np.mean((bank[:,valid]/255.-target)**2, axis=1))
        best = float(errs.min())
        near = [labels[i] for i in np.argsort(errs,kind="stable") if errs[i]<=best+band]
        eligible = set(near)
        row.update(best_rmse=round(best,4), near_count=len(near),
                   punctuation="".join(c for c in PUNCT if c in eligible),
                   from_image="".join(c for c in near if c in refs),
                   from_font="".join(c for c in near if c not in refs and (c in wanted or c in PUNCT)),
                   shortlist="".join(c for c in near if c in wanted),
                   preview="".join(near[:cfg.get("limit",40)]))
        if np.max(target)<.08:
            row["note"] = "仅采到背景，标点、留白及笔画错开采样点的字符都可能"
        elif best>.22:
            row["note"] = "连最佳候选的误差也较大，检查字形、网格、遮挡或缺字"
        scores = dict(zip(labels, errs))
        for q in queries:
            err = scores.get(q[idx])
            query_errors[q].append(None if err is None else round(float(err),4))
    results = []
    for q, es in query_errors.items():
        valid = [e for e in es if e is not None]
        sources = ["未知" if err is None else ("同图" if c in refs else "字体")
                   for c, err in zip(q, es)]
        results.append({"text":q, "errors":es, "sources":sources,
                        "mean_rmse":round(float(np.mean(valid)),4) if len(valid)==n else None})
    return dict(fit=fit, template_chars="".join(refs), pool_size=len(labels),
                missing="".join(excluded), positions=rows, queries=results)


def run(args):
    a = read(args.image)
    if args.command=="scan":
        l,t,r,b = args.box
        out = detect(a, args.box)
        z = a[t:b,l:r]
        return {**out,"image_wh":list(a.shape[::-1]),
                "gray_percentiles_1_50_99":np.percentile(z,[1,50,99]).round(1).tolist()}
    cfg = json.loads(Path(args.job).read_text(encoding="utf-8"))
    x,y,p,n = cfg["line"]
    if not (4<=p<=256 and 1<=n<=256 and 0<=x<=a.shape[1]-n*p and 0<=y<=a.shape[0]-p):
        raise ValueError("line 需要在图内，依次填首格左上角 x、y，字距及格数")
    out = detect(a, cfg["box"])
    grid = cfg.get("grid") or out["grid"]
    if not grid:
        return out
    if cfg.get("grid"):
        out["override_grid"] = grid
    points = list(cells(a,cfg,grid))
    out["flat_cells"] = len(points)
    if args.command == "verify":
        out["validation"] = verification(a,read(args.clear),points)
        return out
    if not points and not cfg.get("visible"):
        out["notes"].append("没有平坦格子或已确认的残笔，停止匹配。")
        return out
    if points and np.ptp([v for _,_,v,_ in points])<10:
        out["notes"].append("格子几乎同色，不能用它们推断整句。")
        if not cfg.get("visible"):
            return out
    obs = observe(a,cfg,points)
    out.update(match(a,cfg,obs))
    if out["fit"]["ref_count"]<3 or (out["fit"]["ref_rmse"] or 0)>.15:
        out["notes"].append("模拟字体校准样本少或误差较大，先检查自动选字和位置。逐格看 from_image 里的同图样字，它们不依赖模拟字体。")
    return out


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="本地只读分析像素化文字，内含 OPPO Sans 4.0 参照字体")
    sub=parser.add_subparsers(dest="command",required=True)
    scan=sub.add_parser("scan",help="定位规则色块，报告候选网格")
    scan.add_argument("image")
    scan.add_argument("box",type=int,nargs=4,metavar=("X0","Y0","X1","Y1"))
    for mode in ["match","verify"]:
        cmd=sub.add_parser(mode,help="按字形比较" if mode=="match" else "用另给的清晰原图复核采样模型")
        cmd.add_argument("image")
        cmd.add_argument("job")
        if mode=="verify":
            cmd.add_argument("clear")
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False,indent=2,allow_nan=False))
    except (OSError, KeyError, ValueError, TypeError, IndexError) as err:
        sys.exit("分析失败，请核对参数和文件 — "+str(err))
