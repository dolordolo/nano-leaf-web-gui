"""Records what Windows is playing, straight from the default output (WASAPI loopback)."""
import threading
import time

import numpy as np
import pyaudiowpatch as pyaudio

FFT_SIZE = 4096
HOPS_PER_SECOND = 100
SILENCE = 1e-4  # quieter than this is nothing: paused programs can send noise around 3e-5
MAX_HOPS = 10  # after a hiccup, skip old sound instead of catching up


class Loopback:
    def __init__(self):
        self.lock = threading.Lock()
        self.pa = self.stream = None
        self.name = None
        self.ring = np.zeros(FFT_SIZE + 12000, np.float32)
        self.total = self.used = 0
        self.heard = self.silent_since = 0.0
        try:
            self.open()
        except (OSError, LookupError):
            self.close()
            raise

    def open(self):
        """(Re)connect to the current default output. Returns True if it is a different one."""
        self.close()
        self.pa = pyaudio.PyAudio()
        device = self.pa.get_default_wasapi_loopback()
        name = device["name"].replace(" [Loopback]", "")
        changed, self.name = name != self.name, name
        self.rate = int(device["defaultSampleRate"])
        self.channels = device["maxInputChannels"]
        self.stream = self.pa.open(
            format=pyaudio.paFloat32, channels=self.channels, rate=self.rate, input=True,
            input_device_index=device["index"], frames_per_buffer=self.rate // HOPS_PER_SECOND,
            stream_callback=self._on_audio)
        return changed

    def close(self):
        if self.stream:
            self.stream.close()
            self.stream = None
        if self.pa:
            self.pa.terminate()
            self.pa = None

    def _on_audio(self, data, count, timing, status):
        mono = np.frombuffer(data, np.float32).reshape(-1, self.channels).mean(axis=1)[-FFT_SIZE:]
        with self.lock:
            self.ring = np.concatenate((self.ring[len(mono):], mono))
            self.total += len(mono)
            if np.abs(mono).max(initial=0) > SILENCE:
                self.heard = time.perf_counter()
        return None, pyaudio.paContinue

    def quiet_for(self):
        return time.perf_counter() - self.heard

    def windows(self, now):
        """One window of recent samples for every 10 ms that passed since the last call."""
        hop = self.rate // HOPS_PER_SECOND
        if self.quiet_for() > 0.15:
            # Windows sends nothing during silence, so stand in for it to let the lights fade.
            self.silent_since = self.silent_since or now
            hops = int((now - self.silent_since) * HOPS_PER_SECOND)
            self.silent_since += hops / HOPS_PER_SECOND
            self.used = self.total
            return [np.zeros(FFT_SIZE, np.float32)] * min(hops, MAX_HOPS)
        self.silent_since = 0.0
        with self.lock:
            ring, total = self.ring, self.total
        hops = (total - self.used) // hop
        self.used += hops * hop
        left = total - self.used
        ends = [len(ring) - left - i * hop for i in reversed(range(min(hops, MAX_HOPS)))]
        return [ring[end - FFT_SIZE:end] for end in ends]
