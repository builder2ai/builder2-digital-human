"""把每个镜头的 H3 视频按原片的镜头顺序和时长拼成一条（只用我们自己的画面，不放别人的画面和声音）。

plan.json 里要有：
  shots    每个镜头的 dur（秒）
  cards    字卡镜头的编号（用你自己的字卡视频，文件名 card_01.mp4 这样）
  picks    镜头号 -> 种子，想用哪个种子的版本（没写就用 plan 里 default_seed）
  grade    镜头号 -> 一段 ffmpeg 滤镜（比如 tone_match.py 的输出），可选

用法：python assemble.py plan.json <视频文件夹> <字卡文件夹> <输出.mp4> [宽=1280] [高=720]
环境变量 GRADE_JSON：tone_match.py 输出的调色文件，会叠加到 plan.json 里的 grade 上。
"""
import json
import os
import subprocess
import sys

plan_path, clips, cards, out = sys.argv[1:5]
W = int(sys.argv[5]) if len(sys.argv) > 5 else 1280
H = int(sys.argv[6]) if len(sys.argv) > 6 else 720
plan = json.load(open(plan_path, encoding='utf-8'))
shots = {int(k): v for k, v in plan['shots'].items()}
CARD = set(plan.get('cards', []))
PICK = {int(k): v for k, v in plan.get('picks', {}).items()}
GRADE = {int(k): v for k, v in plan.get('grade', {}).items()}
if os.environ.get('GRADE_JSON'):
    for k, v in json.load(open(os.environ['GRADE_JSON'])).items():
        GRADE[int(k)] = (GRADE[int(k)] + ',' if int(k) in GRADE else '') + v
default_seed = plan.get('default_seed', 1)
tmp = os.path.join(os.path.dirname(os.path.abspath(out)), '_seg')
os.makedirs(tmp, exist_ok=True)


def dur(p):
    return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', p]).decode().strip())


lst, missing = [], []
for i in sorted(shots):
    seg = os.path.join(tmp, f'seg_{i:02d}.mp4')
    d = shots[i]['dur']
    if i in CARD:
        src = os.path.join(cards, f'card_{i:02d}.mp4')
        vf = f'fps=24,scale={W}:{H},format=yuv420p'
    else:
        seed = PICK.get(i, default_seed)
        src = os.path.join(clips, f'v{i:02d}_s{seed}.mp4')
        if not os.path.exists(src):
            missing.append(i)
            continue
        r = dur(src) / d
        sp = min(r, 1.1) if r > 1 else 1.0   # 视频比需要的长，最多加速到 1.1 倍，其余截掉
        g = GRADE.get(i, '')
        vf = f'setpts=PTS/{sp:.4f},fps=24,scale={W}:-2,crop={W}:{H}' + (',' + g if g else '') + ',format=yuv420p'
    if not os.path.exists(src):
        missing.append(i)
        continue
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', src, '-vf', vf, '-t', f'{d:.3f}', '-an', '-c:v', 'libx264', '-crf', '17', seg], check=True)
    lst.append(seg)
with open(os.path.join(tmp, 'list.txt'), 'w') as f:
    for s in lst:
        f.write("file '" + s.replace('\\', '/') + "'\n")
subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', os.path.join(tmp, 'list.txt'), '-c:v', 'libx264', '-crf', '17', '-pix_fmt', 'yuv420p', out], check=True)
print('缺少的镜头', missing, '总时长', round(dur(out), 1))
