import unittest
from unittest.mock import Mock, patch
from threading import Event
import audio_capture as ac
from transcriber import Jobs


class LiveTests(unittest.TestCase):
    def test_device_modes(self):
        audio = Mock()
        mic = dict(isLoopbackDevice=False, maxInputChannels=2)
        speakers = dict(isLoopbackDevice=True, maxInputChannels=2)
        audio.get_default_wasapi_device.return_value = mic
        audio.get_default_wasapi_loopback.return_value = speakers
        self.assertIs(ac.select(audio, (True,None)), mic)
        audio.get_default_wasapi_device.assert_called_once_with(d_in=True)
        self.assertIs(ac.select(audio, (False,None)), speakers)
        audio.get_default_wasapi_device.return_value = speakers
        with self.assertRaises(ValueError):
            ac.select(audio, (True,None))

    def test_lag(self):
        queue = Jobs()
        queue.put(0, None, b'a', True)
        queue.put(0, None, b'ab', True)
        self.assertEqual(queue.get()[2], b'ab')
        queue.put(0, None, b'abc', True)
        queue.put(0, None, b'final')
        queue.put(0, None, b'next', True)
        self.assertEqual(queue.get()[2], b'final')
        self.assertEqual(queue.get()[2], b'next')

    def test_capture(self):
        import pyaudiowpatch, webrtcvad
        stop, force = Event(), Event()
        results = []
        def finish(data):
            results.append(('final', len(data)))
            stop.set()
        def fake_open(**kwargs):
            self.assertEqual(kwargs['input_device_index'], 7)
            for i in range(148):
                kwargs['stream_callback'](bytes(960*4),960,None,0)
            return Mock()
        with patch.object(pyaudiowpatch, 'PyAudio') as driver, patch.object(webrtcvad, 'Vad') as vad:
            audio = driver.return_value.__enter__.return_value
            audio.get_default_wasapi_device.return_value = dict(
                name='test', index=7, isLoopbackDevice=False, maxInputChannels=2, defaultSampleRate=48000)
            audio.open.side_effect = fake_open
            vad.return_value.is_speech.side_effect = [True]*44 + [False]*55
            ac.capture((True,None), stop, force, finish, Mock(), Mock(),
                       lambda data:results.append(('draft',len(data))))
        self.assertEqual(results, [('draft',40*960), ('final',80*960)])

    def test_channels(self):
        import numpy as np
        x=np.array([[400,-400],[600,-600],[0,0]],dtype='<i2')
        self.assertTrue(np.allclose(ac.downmix(x.tobytes(),2),x[:,0]/32768.))
        x[:,1]=0
        self.assertTrue(np.allclose(ac.downmix(x.tobytes(),2),x[:,0]/32768.))

    def test_filter(self):
        import numpy as np
        filt=ac.SpeechFilter(10)
        self.assertEqual(filt.process(bytes(960)),bytes(960))
        offset=np.full(480, 2000, dtype='<i2')
        filt.process(offset.tobytes())
        self.assertLessEqual(max(abs(np.frombuffer(filt.process(offset.tobytes()),'<i2'))),1)
        impulse=np.zeros(480,dtype='<i2')
        impulse[10]=32767
        impulse[11]=-32768
        self.assertLessEqual(max(abs(np.frombuffer(filt.process(impulse.tobytes()),'<i2'))),31800)

    def test_stop_drains(self):
        import pyaudiowpatch, webrtcvad
        stop, force = Event(), Event()
        results=[]
        def fake_open(**kwargs):
            for i in range(8):
                kwargs['stream_callback'](bytes(882*2),882,None,0)
            stop.set()
            return Mock()
        with patch.object(pyaudiowpatch,'PyAudio') as driver, patch.object(webrtcvad,'Vad') as vad:
            audio=driver.return_value.__enter__.return_value
            audio.get_default_wasapi_device.return_value=dict(
                name='test',index=2,isLoopbackDevice=False,maxInputChannels=1,defaultSampleRate=44100)
            audio.open.side_effect=fake_open
            vad.return_value.is_speech.return_value=True
            ac.capture((True,None),stop,force,results.append,Mock(),Mock(),Mock(),'Тихий голос')
        self.assertEqual([len(x) for x in results],[6*960])


if __name__ == '__main__':
    unittest.main()
