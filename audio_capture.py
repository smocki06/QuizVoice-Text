import time
from collections import deque
from threading import Lock


DEFAULTS = {"Системный звук · по умолчанию": (False, None),
            "Микрофон · по умолчанию": (True, None)}
driver_lock = Lock()
PROFILES = {"Обычная речь": (2, 5), "Тихий голос": (1, 10), "Шумное помещение": (3, 2)}


def downmix(raw, channels):
    """If the mix loses most of the signal, use the strongest channel."""
    import numpy as np
    data = np.frombuffer(raw, '<i2').reshape(-1,channels).astype('float32') / 32768
    if channels == 1:
        return data[:, 0]
    avg = data.mean(axis=1)
    power = (data*data).mean(axis=0)
    best = int(power.argmax())
    if float((avg*avg).mean()) < .3 * float(power[best]):
        return data[:,best].copy()
    return avg


class SpeechFilter:
    """Stateful 70 Hz high-pass and peak-limited gain for 30 ms at 16 kHz."""
    def __init__(self, limit):
        import numpy as np
        self.weights = np.exp((-2*np.pi*70/16000)*np.arange(1,481))
        self.prev_x = self.prev_y = 0.
        self.gain = 1.
        self.limit = limit

    def process(self, frame):
        import numpy as np
        x = np.frombuffer(frame, '<i2').astype('float64') / 32768
        y = self.weights * (self.prev_y + np.cumsum(np.diff(x,prepend=self.prev_x)/self.weights))
        self.prev_x, self.prev_y = x[-1], y[-1]
        level = float(np.sqrt(np.mean(y*y)))
        target = min(self.limit, .065 / max(level,.0001)) if level > .00045 else 1.
        self.gain += (.18 if target > self.gain else .6) * (target - self.gain)
        self.gain = min(self.gain, .97 / max(.001, float(np.abs(y).max())))
        return (y * (32767*self.gain)).astype('<i2').tobytes()


class Buffer:
    def __init__(self):
        self.lead = deque(maxlen=16)
        self.frames = []
        self.quiet = 0
        self.last_preview = 0

    def preview(self):
        if self.quiet or len(self.frames) - self.last_preview < 40:
            return None
        self.last_preview = len(self.frames)
        return b''.join(self.frames)

    def push(self, frame, voiced):
        if not self.frames:
            self.lead.append(frame)
            if not voiced:
                return
            self.frames = list(self.lead)
            self.lead.clear()
        else:
            self.frames.append(frame)
        self.quiet = 0 if voiced else self.quiet + 1
        if self.quiet >= 36 or len(self.frames) >= 900 or (len(self.frames)>=650 and self.quiet>=9):
            return self.flush()

    def flush(self):
        data = b''.join(self.frames)
        self.frames.clear()
        self.last_preview = 0
        self.quiet = 0
        return data


def devices():
    import pyaudiowpatch as pa
    with driver_lock, pa.PyAudio() as audio:
        host = audio.get_host_api_info_by_type(pa.paWASAPI)['index']
        choices = {}
        for dev in audio.get_device_info_generator():
            if dev['hostApi'] != host or dev['maxInputChannels'] <= 0:
                continue
            mic = not dev.get('isLoopbackDevice')
            label = 'Микрофон' if mic else 'Системный звук'
            choices[f"{label} {dev['index']} · {dev['name']}"] = (mic, (dev['index'], dev['name']))
        return choices


def select(audio, source):
    mic, chosen = source
    if chosen is None:
        if mic:
            dev = audio.get_default_wasapi_device(d_in=True)
        else:
            dev = audio.get_default_wasapi_loopback()
    else:
        index, name = chosen
        dev = audio.get_device_info_by_index(index)
        if dev['name'] != name:
            raise ValueError('Устройства изменились. Обновите список.')
    if not dev or bool(dev.get('isLoopbackDevice')) == mic or dev['maxInputChannels'] < 1:
        raise ValueError('Выберите доступный источник звука.')
    return dev


def capture(source, stop, force, submit, notify, meter, preview, profile="Обычная речь"):
    import numpy as np
    import pyaudiowpatch as pa
    import webrtcvad
    import soxr
    from queue import Queue, Empty, Full
    chunks = Queue(150)
    mode, limit = PROFILES[profile]
    vad = webrtcvad.Vad(mode)
    enhance = SpeechFilter(limit)
    buf = Buffer()
    dropped = False

    def callback(data, count, timing, flags):
        nonlocal dropped
        if stop.is_set():
            return None, pa.paComplete
        if flags & pa.paInputOverflow:
            dropped = True
        try:
            chunks.put_nowait(data)
        except Full:
            dropped = True
        return None, pa.paContinue

    with driver_lock, pa.PyAudio() as audio:
        if stop.is_set():
            return
        dev = select(audio, source)
        rate, channels = int(dev['defaultSampleRate']), int(dev['maxInputChannels'])
        if rate <= 0 or channels < 1:
            raise ValueError('Неверный формат аудиоустройства.')
        resample = soxr.ResampleStream(rate, 16000, 1, dtype='float32')
        stream = audio.open(format=pa.paInt16, channels=channels, rate=rate,
                            input=True, input_device_index=dev['index'],
                            frames_per_buffer=max(1, rate // 50), stream_callback=callback)
        try:
            notify('Слушаю · ' + dev['name'])
            pending = bytearray()
            last = time.monotonic()
            last_sound = last
            def feed(mono, end=False):
                samples = resample.resample_chunk(mono, last=end)
                pending.extend((np.clip(samples, -1, 1) * 32767).astype('<i2').tobytes())
                if end:
                    resample.clear()
                    pending.extend(bytes((-len(pending)) % 960))
                while len(pending) >= 960:
                    frame = enhance.process(bytes(pending[:960]))
                    del pending[:960]
                    phrase = buf.push(frame, vad.is_speech(frame, 16000))
                    if phrase:
                        submit(phrase)
                    elif not end:
                        partial = buf.preview()
                        if partial:
                            preview(partial)

            def finish(manual=False):
                feed(np.empty(0,dtype='float32'), True)
                if buf.frames:
                    submit(buf.flush())
                elif manual:
                    data = b''.join(buf.lead)
                    if data and any(data):
                        submit(data)
                    else:
                        notify('Буфер пуст. Проверьте уровень звука.')
                buf.lead.clear()

            active = False
            while not stop.is_set() or not chunks.empty():
                try:
                    raw = chunks.get(timeout=.1)
                except Empty:
                    if stop.is_set():
                        break
                    if not stream.is_active():
                        if active:
                            finish()
                        raise RuntimeError('Устройство отключено. Выберите источник заново.')
                    if active and time.monotonic() - last >= 1.08:
                        meter(0)
                        finish()
                        active = False
                else:
                    last = time.monotonic()
                    active = True
                    mono = downmix(raw, channels)
                    level = float(np.sqrt(np.mean(mono ** 2)))
                    meter(min(1, max(0, (20*np.log10(max(level,1e-6))+65)/60)))
                    if level > .001:
                        last_sound = last
                    feed(mono)
                if force.is_set():
                    force.clear()
                    finish(True)
                    active = False
                if dropped:
                    notify('Перегрузка аудиовхода. Часть звука пропущена.')
                    dropped = False
                if time.monotonic() - last_sound > 10:
                    notify('Нет звука. Проверьте доступ к микрофону и его уровень.' if source[0]
                           else 'Нет звука. Проверьте выбранные динамики или наушники.')
                    last_sound = time.monotonic()
            if active:
                finish()
        finally:
            stream.close()
