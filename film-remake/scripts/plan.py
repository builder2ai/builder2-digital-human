"""读取镜头计划 plan.json，给出每个镜头的首帧提示词、视频提示词和帧数。

plan.json 的格式见 plan.example.json：
  refs   人物参考图（放在 ComfyUI 的 input 文件夹里），按人物代号分组
  look   每个人物代号对应的外貌文字，一句话，写「和 <Picture 1> 里的人一致」之类
  style  首帧的统一风格文字；video_style 是视频的统一动作文字
  shots  镜头号 -> {dur 时长秒, cast 人物代号, image 首帧文字, motion 动作文字}
         可选 image_style / video_style 单独覆盖，flip 为 true 时首帧先水平翻转再做视频

提示词只写想要的东西（正面写法），不要写人名和片名。
"""
import json
import os


def load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class Plan:
    def __init__(self, path):
        self.p = load(path)
        self.shots = {int(k): v for k, v in self.p['shots'].items()}

    def ids(self):
        return sorted(self.shots)

    def refs(self, i):
        return self.p.get('refs', {}).get(self.shots[i].get('cast', ''), [])

    def img_prompt(self, i):
        s = self.shots[i]
        look = self.p.get('look', {}).get(s.get('cast', ''), '')
        return look + s['image'] + s.get('image_style', self.p.get('style', ''))

    def vid_prompt(self, i):
        s = self.shots[i]
        return s['motion'] + s.get('video_style', self.p.get('video_style', ''))

    def frames(self, i):
        """H3 视频的帧数要是 5 + 17n：按 24 帧/秒、时长向上取整"""
        f = int(round(self.shots[i]['dur'] * 24))
        n = max(1, -(-(f - 5) // 17))
        return 5 + 17 * n

    def flip(self, i):
        return bool(self.shots[i].get('flip'))


if __name__ == '__main__':
    import sys
    pl = Plan(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), 'plan.example.json'))
    for i in pl.ids():
        print(i, '帧数', pl.frames(i), '| 参考图', pl.refs(i))
        print('  首帧:', pl.img_prompt(i)[:80], '…')
        print('  视频:', pl.vid_prompt(i)[:80], '…')
