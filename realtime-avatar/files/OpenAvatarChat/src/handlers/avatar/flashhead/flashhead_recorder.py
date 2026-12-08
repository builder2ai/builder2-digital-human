"""Builder² addition: session recorder for the FlashHead avatar.

Writes exactly what the viewer gets: every frame the frame collector emits (25 fps, speech and idle) and the audio
paired with it, so picture and sound stay in sync without any screen-capture tool. Video goes to ffmpeg over a pipe
(libx264), audio to a float WAV; close() muxes them into <record_dir>/live_<time>.mp4.
Sync: before frame k's audio is written, the WAV is padded with silence up to k * samples_per_frame.
The question asked into the microphone is not in the recording.
"""
import os
import subprocess
import time
from typing import Optional

import numpy as np
import soundfile as sf
from loguru import logger


class FlashHeadRecorder:
    def __init__(self, record_dir: str, fps: int, sample_rate: int):
        os.makedirs(record_dir, exist_ok=True)
        self.stem = os.path.join(record_dir, time.strftime('live_%Y%m%d_%H%M%S'))
        self.fps, self.sr = fps, sample_rate
        self.spf = sample_rate // fps
        self.n_frames = 0
        self.n_audio = 0
        self.t0 = time.time()
        self.proc: Optional[subprocess.Popen] = None
        self.wav = sf.SoundFile(self.stem + '_audio.wav', 'w', samplerate=sample_rate, channels=1, subtype='FLOAT')
        logger.info(f'FlashHead recorder: recording to {self.stem}.mp4')

    def video(self, frame_bgr: np.ndarray):
        try:
            if self.proc is None:
                h, w = frame_bgr.shape[:2]
                self.proc = subprocess.Popen(
                    ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{w}x{h}',
                     '-r', str(self.fps), '-i', '-', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18',
                     '-pix_fmt', 'yuv420p', self.stem + '_video.mp4'],
                    stdin=subprocess.PIPE)
            # keep audio level with the frames written so far (frame k's audio starts at k * spf)
            gap = self.n_frames * self.spf - self.n_audio
            if gap > 0:
                self.wav.write(np.zeros(gap, dtype=np.float32))
                self.n_audio += gap
            self.proc.stdin.write(np.ascontiguousarray(frame_bgr, dtype=np.uint8).tobytes())
            self.n_frames += 1
        except Exception as e:  # noqa: BLE001  (never break the live session over the recording)
            logger.warning(f'FlashHead recorder: video write failed: {e}')

    def audio(self, audio: np.ndarray):
        try:
            a = np.asarray(audio, dtype=np.float32).reshape(-1)
            self.wav.write(a)
            self.n_audio += len(a)
        except Exception as e:  # noqa: BLE001
            logger.warning(f'FlashHead recorder: audio write failed: {e}')

    def close(self):
        try:
            self.wav.close()
            if self.proc is not None:
                self.proc.stdin.close()
                self.proc.wait(timeout=120)
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', self.stem + '_video.mp4', '-i',
                                self.stem + '_audio.wav', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
                                '-shortest', self.stem + '.mp4'], timeout=600)
                if os.path.exists(self.stem + '.mp4'):
                    os.remove(self.stem + '_video.mp4')
                    os.remove(self.stem + '_audio.wav')
            logger.info(f'FlashHead recorder: saved {self.stem}.mp4 ({self.n_frames / self.fps:.1f}s), '
                        f'session started {time.strftime("%H:%M:%S", time.localtime(self.t0))}')
        except Exception as e:  # noqa: BLE001
            logger.warning(f'FlashHead recorder: close failed: {e}')
