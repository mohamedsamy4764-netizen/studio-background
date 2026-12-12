"""Studio edge refinement.

The cutout model works at 1024 px, so on a 24-40 MP photo its edge is a blurred
guess, it often fills small gaps (between arm and body, between fingers), and the
grey of the backdrop stays mixed into the edge pixels.

A studio photo has one big advantage: the backdrop is a smooth, known surface. So:
1. rebuild the backdrop behind the person (a clean plate) from the pixels that are
   surely backdrop,
2. snap the model's soft edge to the real edges of the photo at full resolution
   (guided filter),
3. open any part near the edge that looks exactly like the backdrop (gaps),
4. take the backdrop colour back out of the edge pixels, so no grey halo is left.
Only ever removes what looks like backdrop: it never adds shadows or the backdrop.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

try:
    import cv2
except ImportError:  # refinement is skipped without OpenCV
    cv2 = None


def _blur(a: np.ndarray, sigma: float) -> np.ndarray:
    k = int(sigma * 3) * 2 + 1
    return cv2.GaussianBlur(a, (k, k), sigma, borderType=cv2.BORDER_REPLICATE)


def clean_plate(img: np.ndarray, alpha: np.ndarray) -> tuple[np.ndarray, float]:
    """Smooth backdrop colour at every pixel (H x W x 3, 0..255) and the backdrop's noise level."""
    H, W = alpha.shape
    k = 512 / max(H, W)
    sw, sh = max(8, round(W * k)), max(8, round(H * k))
    small = cv2.resize(img, (sw, sh), interpolation=cv2.INTER_AREA)
    a_s = cv2.resize(alpha, (sw, sh), interpolation=cv2.INTER_AREA)
    sure_bg = (a_s < 0.02).astype(np.uint8)
    sure_bg = cv2.erode(sure_bg, np.ones((7, 7), np.uint8)).astype(np.float32)
    if sure_bg.sum() < 50:
        return None, 0.0
    plate = np.zeros_like(small)
    filled = np.zeros((sh, sw), np.float32)
    for sigma in (6, 14, 30, 60, 120):
        num = _blur(small * sure_bg[:, :, None], sigma)
        den = _blur(sure_bg, sigma)
        ok = (den > 0.02) & (filled == 0)
        plate[ok] = num[ok] / den[ok][:, None]
        filled[ok] = 1
    if (filled == 0).any():
        mean = (small * sure_bg[:, :, None]).sum((0, 1)) / sure_bg.sum()
        plate[filled == 0] = mean
    plate = _blur(plate, 4)
    resid = np.linalg.norm(small - plate, axis=2)[sure_bg > 0]
    noise = float(np.median(resid) * 1.4826 + 1.0)
    return cv2.resize(plate, (W, H), interpolation=cv2.INTER_CUBIC), noise


def guided_filter(guide: np.ndarray, src: np.ndarray, r: int, eps: float) -> np.ndarray:
    """He et al. guided filter (grey guide), all float32."""
    box = lambda x: cv2.boxFilter(x, -1, (2 * r + 1, 2 * r + 1), borderType=cv2.BORDER_REPLICATE)  # noqa: E731
    mean_i = box(guide)
    mean_p = box(src)
    cov = box(guide * src) - mean_i * mean_p
    var = box(guide * guide) - mean_i * mean_i
    a = cov / (var + eps)
    b = mean_p - a * mean_i
    return box(a) * guide + box(b)


def refine(img_pil: Image.Image, mask: Image.Image, strength: float = 1.0):
    """Return (refined alpha as an L image, foreground colours without backdrop spill as RGB, info)."""
    if cv2 is None:
        return mask, None, {"refined": False}
    img = np.asarray(img_pil, dtype=np.float32)
    H, W = img.shape[:2]
    if mask.size != (W, H):
        mask = mask.resize((W, H), Image.LANCZOS)
    a0 = np.asarray(mask, dtype=np.float32) / 255.0
    plate, noise = clean_plate(img, a0)
    if plate is None:
        return mask, None, {"refined": False}

    long = max(H, W)
    # 1. a band around the model's edge: everything that may change lives here
    band_r = max(6, round(long * 0.012))
    edge = ((a0 > 0.03) & (a0 < 0.97)).astype(np.uint8)
    solid = (a0 >= 0.5).astype(np.uint8)
    border = cv2.morphologyEx(solid, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    seed = np.maximum(edge, border)
    band = cv2.dilate(seed, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * band_r + 1,) * 2)) > 0

    # 2. snap the soft edge to the photo's real edges
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) / 255.0
    r = max(2, round(long / 900))
    a_gf = np.clip(guided_filter(gray, a0, r, 1e-4), 0, 1)
    a_gf = np.clip((a_gf - 0.5) * 1.15 + 0.5, 0, 1)

    # 3. does each pixel look like the backdrop? Compared by colour, allowing the backdrop
    #    to be a bit darker or brighter there (shadow between arm and body, extra light).
    dot = (img * plate).sum(axis=2)
    pp = (plate * plate).sum(axis=2) + 1e-6
    k = dot / pp
    resid = np.linalg.norm(img - k[:, :, None] * plate, axis=2)
    lo, hi = 1.5 * noise + 1.0, 1.5 * noise + 7.0
    same_colour = 1 - np.clip((resid - lo) / (hi - lo), 0, 1)
    same_light = np.clip((k - 0.72) / 0.12, 0, 1) * np.clip((1.38 - k) / 0.12, 0, 1)
    looks_fg = 1 - same_colour * same_light
    looks_fg = cv2.GaussianBlur(looks_fg.astype(np.float32), (0, 0), 0.8)

    a = a0.copy()
    # sharpen the edge, but never thin out what the model is confident about
    a[band] = np.where(a0[band] >= 0.9, np.maximum(a0[band], a_gf[band]), a_gf[band])
    # only where the model itself was unsure: what it is sure about is never cut away
    unsure = band & (a0 < 0.9)
    a[unsure] = np.minimum(a[unsure], looks_fg[unsure])
    # tiny specks of "person" left out in the backdrop
    keep = (a > 0.5).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(keep, connectivity=8)
    if n > 2:
        min_area = H * W * 0.0004
        small_ids = np.where(stats[1:, cv2.CC_STAT_AREA] < min_area)[0] + 1
        if len(small_ids):
            a[np.isin(lab, small_ids)] = 0

    # small holes punched inside the person (where it happens to share the backdrop's
    # colour) are put back; real gaps, like between arm and body, are far bigger
    low = (a < 0.5).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(low, connectivity=4)
    if n > 1:
        max_hole = H * W * 0.00005
        x, y, w, h, area = (stats[1:, i] for i in range(5))
        inner = (x > 0) & (y > 0) & (x + w < W) & (y + h < H) & (area < max_hole)
        ids = np.where(inner)[0] + 1
        if len(ids):
            m = np.isin(lab, ids)
            m = cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            a[m] = np.maximum(a[m], a0[m])

    # 4. foreground colour without the backdrop mixed in
    safe = np.maximum(a, 0.25)[:, :, None]
    corr = np.clip((img - plate) * (1 / safe - 1), -45, 45)   # never push a pixel too far
    fg = np.clip(img + corr, 0, 255)
    soft = ((a > 0.002) & (a < 0.985))[:, :, None]
    fg = np.where(soft, fg, img)

    alpha_img = Image.fromarray(np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8))
    fg_img = Image.fromarray(fg.astype(np.uint8))
    opened = float(((a0 > 0.5) & (a < 0.5)).mean())
    return alpha_img, fg_img, {"refined": True, "noise": round(noise, 1), "opened": round(opened, 5)}
