"""线性灰码合成教学原照。

同一套月面模型与两枚校验小光点：静置原照为一次单闪；三闪原照由等亮的三次
曝光在同一张原片上叠加，三次曝光的整套场景沿直线平移 -v、0、+v。

光点按其连续光心位置直接解析渲染（高斯 PSF 本就是连续函数），避免像素平移
插值在亚像素移动时引入低通软化；低频月面背景只用于画面质感，不参与光点的
净光加权矩。所有亮度在线性浮点空间计算后四舍五入到 0..255 的线性灰码
（不做 gamma），以三通道相等的 RGB PNG 落盘；暗底偏置与读出噪声每张原照独立。

PSF 宽度 0.62 像素是在工卡 13×13 固定检查窗（半宽 6、步长 5）下经网格采样
与截断偏差标定的甜点：静置与三闪散布差的三项在全方向上都能稳定落进
工卡 0.1 像素²的相容判定。
"""

import math

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates

from .cards import window_rect

SPOT_SIGMA = 0.6
SPOT_AMPLITUDE = 225.0
DEFAULT_NOISE = 0.03
BACKGROUND_BASE = 18.0
#: 所有原照统一暗底偏置，保证各照扣暗底时尺度一致、可直接比较散布。
DARK_BIAS = 4.0


def lunar_background(card, seed):
    """生成低频月壤质感背景。

    光点检查窗与暗底参照窗内强制平坦，且平坦区向外扩出整整一个工卡步长：
    三闪时场景平移 ±v，窗外纹理会被带进检查窗，若不平坦就会污染净光加权
    矩。因此所有在任一闪光站位可能落入检查窗的像素都回填统一底电平。
    窗外用平缓渐变与环形山体现月壤质感，供画面与剖线辨认。
    """
    rng = np.random.default_rng(seed)
    height, width = card["height"], card["width"]
    y, x = np.mgrid[:height, :width].astype(np.float64)
    level = BACKGROUND_BASE + 0.03 * y + 2.6 * np.sin(x / 9.0 + 1.3) + 2.0 * np.cos(y / 7.5)
    margin = int(math.ceil(card["step_length"])) + 1
    protected = [card["dark_window"]] + [window_rect(card, spot) for spot in card["spots"]]
    flat_mask = np.zeros((height, width), dtype=bool)
    for x0, y0, x1, y1 in protected:
        xa, ya = max(0, x0 - margin), max(0, y0 - margin)
        xb, yb = min(width - 1, x1 + margin), min(height - 1, y1 + margin)
        flat_mask[ya:yb + 1, xa:xb + 1] = True
    for _ in range(7):
        cx, cy = rng.uniform(8, width - 8), rng.uniform(8, height - 8)
        radius = rng.uniform(2.5, 6.0)
        if any(_inside(cx, cy, [max(0, x0 - margin), max(0, y0 - margin),
                                min(width - 1, x1 + margin), min(height - 1, y1 + margin)])
               for x0, y0, x1, y1 in protected):
            continue
        amp = rng.uniform(-5.0, 5.0)
        level += amp * np.exp(-(((x - cx) ** 2 + (y - cy) ** 2) / (2 * radius ** 2)))
    # 受保护包络内回填统一底电平，保证任一闪光站位的净光权重都不含月面纹理。
    level[flat_mask] = BACKGROUND_BASE
    return np.clip(level, 6.0, 46.0)


def _inside(x, y, rect):
    x0, y0, x1, y1 = rect
    return x0 - 1 <= x <= x1 + 1 and y0 - 1 <= y <= y1 + 1


def build_scene(card, seed=20261202):
    """组装一套月面模型：低频背景 + 两枚位于整数光心的高斯小光点。"""
    background = lunar_background(card, seed)
    height, width = card["height"], card["width"]
    y, x = np.mgrid[:height, :width].astype(np.float64)
    spot_layer = np.zeros((height, width))
    spots = []
    for index, (cx, cy) in enumerate(card["spots"]):
        spot = SPOT_AMPLITUDE * np.exp(
            -(((x - cx) ** 2 + (y - cy) ** 2) / (2 * SPOT_SIGMA ** 2)))
        spot_layer += spot
        spots.append({"center": [float(cx), float(cy)], "amplitude": SPOT_AMPLITUDE,
                      "sigma": SPOT_SIGMA, "index": index})
    return {"width": width, "height": height, "background": background,
            "spot_layer": spot_layer, "scene": background + spot_layer,
            "spots": spots, "seed": seed}


def _shift_background(background, dx, dy, fill):
    """低频背景做亚像素双线性平移；它不进入光点散布权重。"""
    y, x = np.mgrid[:background.shape[0], :background.shape[1]].astype(np.float64)
    return map_coordinates(background, [y - dy, x - dx], order=1,
                           mode="constant", cval=fill)


def _render_spots(card, dx, dy, amplitude_scale=1.0):
    """把两枚光点按连续光心解析渲染到网格上。"""
    height, width = card["height"], card["width"]
    y, x = np.mgrid[:height, :width].astype(np.float64)
    layer = np.zeros((height, width))
    for cx, cy in card["spots"]:
        layer += (SPOT_AMPLITUDE * amplitude_scale) * np.exp(
            -(((x - (cx + dx)) ** 2 + (y - (cy + dy)) ** 2) / (2 * SPOT_SIGMA ** 2)))
    return layer


def _finish(linear, dark_bias, noise_sigma, rng):
    """加暗底偏置与读出噪声，按线性灰码量化为 RGB 数组。"""
    noisy = linear + dark_bias
    if noise_sigma > 0:
        noisy = noisy + rng.normal(scale=noise_sigma, size=noisy.shape)
    gray = np.clip(np.rint(noisy), 0, 255).astype(np.uint8)
    return np.repeat(gray[:, :, None], 3, axis=2)


def render_static(card, scene, dark_bias=DARK_BIAS, noise_sigma=DEFAULT_NOISE, seed=1,
                  spot_boost=0.0):
    """一次单闪的静置原照。"""
    rng = np.random.default_rng(seed)
    composed = scene["background"] + _render_spots(card, 0.0, 0.0, 1.0 + spot_boost / SPOT_AMPLITUDE)
    return _finish(composed, dark_bias, noise_sigma, rng)


def render_flash(card, scene, vector, dark_bias=DARK_BIAS, noise_sigma=DEFAULT_NOISE, seed=2,
                 spot_boost=0.0):
    """三闪等亮同片：整套场景分别平移 -v、0、+v，各按 1/3 权重叠加。"""
    vx, vy = vector
    rng = np.random.default_rng(seed)
    fill = float(np.median(scene["background"][:4, :4]))
    scale = 1.0 + spot_boost / SPOT_AMPLITUDE
    exposures = []
    for t in card["flash_offsets"]:
        background = _shift_background(scene["background"], t * vx, t * vy, fill)
        spots = _render_spots(card, t * vx, t * vy, scale)
        exposures.append(background + spots)
    stacked = np.mean(exposures, axis=0)
    return _finish(stacked, dark_bias, noise_sigma, rng)


def to_pil(rgb):
    return Image.fromarray(rgb, "RGB")
