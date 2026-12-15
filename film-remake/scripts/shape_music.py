"""把生成出来的配乐的响度起伏，对到参考配乐的响度曲线上（每秒一个点，平滑）。只用参考配乐的响度数字，不用它的任何声音。

用法：python shape_music.py <参考配乐.wav> <我们的配乐.wav> <输出.wav>
需要 ffmpeg 和 numpy。
"""
import subprocess
import sys
import wave

import numpy as np

orig, ours, out = sys.argv[1:4]
SR = 44100


def load(p):
    b = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', p, '-f', 'f32le', '-ac', '2', '-ar', str(SR), '-'])
    return np.frombuffer(b, dtype=np.float32).reshape(-1, 2)


def rms_curve(x, win=SR):
    n = len(x) // win
    m = x[:n * win].mean(axis=1).reshape(n, win)
    return np.sqrt((m ** 2).mean(axis=1))


def smooth(v, k):
    w = np.hanning(k)
    w /= w.sum()
    return np.convolve(np.pad(v, (k // 2, k // 2), mode='edge'), w, mode='valid')[:len(v)]


O, M = load(orig), load(ours)
ro, rm = smooth(rms_curve(O), 3), smooth(rms_curve(M), 5)
n = min(len(ro), len(rm))
scale = np.percentile(rm[:n], 90) / max(np.percentile(ro[:n], 90), 1e-6)   # 我们最响的地方保持不变
tgt = ro[:n] * scale
g = smooth(np.clip(tgt / np.maximum(rm[:n], 1e-4), 0.02, 2.5), 3)
gain = np.interp(np.arange(len(M)) / SR, np.arange(n) + 0.5, g)
Y = M * gain[:, None]
peak = np.abs(Y).max()
Y = Y * (0.89 / peak) if peak > 0 else Y
with wave.open(out, 'wb') as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((np.clip(Y, -1, 1) * 32767).astype('<i2').tobytes())
print('秒数', round(len(M) / SR, 1), '增益范围', round(float(g.min()), 2), round(float(g.max()), 2))
