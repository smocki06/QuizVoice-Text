from collections import deque
from threading import Condition


class Jobs:
    """Keep finalized phrases in order and at most one waiting draft."""
    def __init__(self):
        self.lock = Condition()
        self.finished = deque()
        self.partial = None

    def put(self, epoch, config, data, draft=False):
        job = (epoch, config, data, draft)
        with self.lock:
            if draft:
                self.partial = job
            else:
                self.partial = None
                if len(self.finished) >= 10:
                    return False
                self.finished.append(job)
            self.lock.notify()
            return True

    def get(self):
        with self.lock:
            self.lock.wait_for(lambda: self.finished or self.partial is not None)
            if self.finished:
                return self.finished.popleft()
            job, self.partial = self.partial, None
            return job

    def clear(self):
        with self.lock:
            self.partial = None
            self.finished.clear()


def load(name, device):
    from faster_whisper import WhisperModel
    options = dict(device=device, compute_type='int8' if device == 'cpu' else 'int8_float16')
    try:
        return WhisperModel(name, local_files_only=True, **options)
    except (OSError, ValueError, RuntimeError):
        return WhisperModel(name, **options)


def recognize(model, data, draft=False):
    import numpy as np
    audio = np.frombuffer(data, '<i2').astype('float32') / 32768
    if not audio.size or np.max(np.abs(audio)) < .0008:
        return ''
    segments, _ = model.transcribe(audio, language='ru', beam_size=1 if draft else 3,
                                   temperature=0.0, condition_on_previous_text=False,
                                   vad_filter=False, without_timestamps=True)
    return ' '.join(s.text.strip() for s in segments).strip()
