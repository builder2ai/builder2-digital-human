"""逐镜头调色：把我们画面的亮度往参考片的亮度拉，只压暗、不提亮，输出 ffmpeg 滤镜（不输出任何画面）。

为什么要有这一步：AI 出的画面总是比电影亮很多、颜色也更艳。我们量过：参考片平均亮度 19（满分 255），
我们的画面是 53。只读参考片的亮度数字（每个镜头 10%、50%、95% 位置的亮度），不拷贝它的画面。
提亮会让皮肤发白发荧光，曲线最亮一段的斜率限制在 0.9 以内，高光不会炸。

用法：python tone_match.py <breakdown.json> <参考片.mp4> <我们的拼接片.mp4> <输出.json> [强度=0.6]
  breakdown.json 是 rea-video 拆解出来的（里面有每个镜头的起止时间）；两条片子的镜头时间轴要一致。
  plan.json 里写了字卡的镜头号时，用环境变量 CARDS=1,2,9 跳过它们。
"""
import json
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

bd, ref, ours, outj = sys.argv[1:5]
K = float(sys.argv[5]) if len(sys.argv) > 5 else 0.6
CARD = {int(x) for x in os.environ.get('CARDS', '').split(',') if x}
FULL = {int(x) for x in os.environ.get('FULL_STRENGTH', '').split(',') if x}   # 这些镜头要完全压到参考片的亮度
j = json.load(open(bd, encoding='utf-8'))
tmp = os.path.join(tempfile.gettempdir(), '_tm.png')


def pcts(path, t):
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-ss', f'{t:.2f}', '-i', path, '-frames:v', '1', '-vf', 'scale=640:360', tmp], check=True)
    g = np.asarray(Image.open(tmp).convert('L'), dtype=np.float32)
    return np.percentile(g, [10, 50, 95])


res = {}
for i, s in enumerate(j['shots'], 1):
    if i in CARD:
        continue
    a, b = s['start'], s['end']
    ts = [a + (b - a) * f for f in (0.25, 0.5, 0.75)]
    O = np.mean([pcts(ref, t) for t in ts], axis=0)
    M = np.mean([pcts(ours, t) for t in ts], axis=0)
    Ki = 1.0 if i in FULL else K
    T = M + Ki * (O - M)
    xs = [max(0.02, M[0] / 255), max(0.05, M[1] / 255), max(0.1, M[2] / 255)]
    ys = [max(0.0, min(T[k], M[k]) / 255) for k in range(3)]   # 只压暗
    for k in range(1, 3):
        if xs[k] <= xs[k - 1] + 0.01:
            xs[k] = xs[k - 1] + 0.01
        if ys[k] <= ys[k - 1] + 0.005:
            ys[k] = ys[k - 1] + 0.005
    ye = min(1.0, ys[2] + (1 - xs[2]) * 0.9)
    pts = '0/0 ' + ' '.join(f'{x:.3f}/{y:.3f}' for x, y in zip(xs, ys)) + f' 1/{ye:.3f}'
    res[i] = f"curves=all='{pts}'"
    print(i, '我们 p10/50/95', [round(float(v)) for v in M], '参考', [round(float(v)) for v in O], '-> 目标', [round(float(v)) for v in T])
json.dump(res, open(outj, 'w'))
