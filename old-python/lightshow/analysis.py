"""Turns sound into things an effect can use: levels, a spectrum, drum hits, tempo and mood."""
import numpy as np

from .audio import FFT_SIZE, HOPS_PER_SECOND

BANDS = 36
DT = 1 / HOPS_PER_SECOND
QUIET = 1e-3  # anything below this counts as silence


def _fade(seconds):
    """How much of a value survives one 10 ms step when it fades with this time constant."""
    return np.exp(-DT / np.asarray(seconds, float))


class Onset:
    """Spots sudden rises (spectral flux) that stand out from the last second of sound."""

    def __init__(self, bands, gap, fade, spread=1.7):
        self.bands, self.gap, self.fade, self.spread = bands, gap, _fade(fade), spread
        self.history = np.zeros(HOPS_PER_SECOND)
        self.since = 10.0
        self.count = 0
        self.level = 0.0  # jumps to the hit's strength, then fades

    def update(self, rise, awake, sensitivity):
        flux = rise[self.bands].mean()
        mean, std = self.history.mean(), self.history.std()
        self.history = np.append(self.history[1:], flux)
        self.since += DT
        self.level *= self.fade
        limit = mean + self.spread * std / sensitivity + 0.02
        if awake and flux > limit and self.since > self.gap:
            self.since = 0.0
            self.count += 1
            self.level = float(np.clip(0.65 + 0.35 * (flux - limit) / (limit + 1e-6), 0.65, 1))
        return max(0.0, flux - mean - std)  # what stands out, for the tempo


class Tempo:
    """Finds the beat length by autocorrelation and keeps a clock running in step with it."""

    LENGTH = 6 * HOPS_PER_SECOND
    LATE = 2  # steps between a hit and its peak in the flux
    BLUR = np.hanning(11)[1:-1] / 5  # hits land a few steps apart, so let them overlap

    def __init__(self):
        self.flux = np.zeros(self.LENGTH)
        self.step = 0
        self.period = 0.5 * HOPS_PER_SECOND  # in 10 ms steps
        self.rival, self.votes = self.period, 0  # another beat length and how often it was seen
        self.confidence = 0.0
        self.position = 0.0  # whole beats plus the fraction of the current one

    @property
    def bpm(self):
        return 60 * HOPS_PER_SECOND / self.period if self.confidence > 0.15 else 0.0

    def update(self, flux):
        self.flux[:-1] = self.flux[1:]
        self.flux[-1] = flux
        self.position += 1 / self.period
        self.step += 1
        if self.step % 40 == 0:
            self._estimate()

    def _estimate(self):
        smooth = np.convolve(self.flux, self.BLUR, "same")
        x = smooth - smooth.mean()
        spectrum = np.fft.rfft(x, 2 * self.LENGTH)
        auto = np.fft.irfft(np.abs(spectrum) ** 2)[:self.LENGTH]
        if auto[0] < 1e-6:
            self.confidence *= 0.7
            return
        auto = auto / auto[0] * self.LENGTH / (self.LENGTH - np.arange(self.LENGTH) * 0.7)
        lags = np.arange(33, 109)  # 182 down to 55 beats a minute
        likely = np.exp(-0.5 * (np.log2(50 / lags) / 0.8) ** 2)  # people tap near 120
        score = (auto[lags] + 0.5 * auto[2 * lags]) * likely
        peaks = np.flatnonzero((score[1:-1] >= score[:-2]) & (score[1:-1] >= score[2:])) + 1
        if not len(peaks):
            return
        best = lags[peaks[score[peaks].argmax()]]
        period = float(best)
        for beats in (1, 2, 4):  # each longer stretch pins the length down more precisely
            middle = round(period * beats)
            near = middle - 3 + auto[middle - 3:middle + 4].argmax()
            a, b, c = auto[near - 1:near + 2]
            if b > max(a, c, 0.1):  # a real peak, so read between the steps
                period = (near + 0.5 * (a - c) / (a - 2 * b + c)) / beats
        self.confidence += 0.4 * (np.clip(auto[best], 0, 1) - self.confidence)

        if abs(period / self.period - 1) < 0.04:
            self.period += 0.3 * (period - self.period)
            self.votes = 0
        elif self.votes and abs(period / self.rival - 1) < 0.04:
            self.votes += 1
        else:
            self.rival, self.votes = period, 1
        # A surer clock takes more convincing, so a drum fill doesn't throw it off.
        if self.votes >= 2 + 6 * self.confidence:
            self.period, self.votes = self.rival, 0

        # Slide the clock towards the offset where past beats line up with past hits.
        offsets = np.arange(int(self.period))
        beats = np.arange(8)
        index = self.LENGTH - 1 - (offsets[:, None] + beats * self.period).round().astype(int)
        weight = 0.88 ** beats
        ago = (np.where(index >= 0, smooth[index.clip(0)], 0) * weight).sum(axis=1).argmax()
        error = ((ago + self.LATE) / self.period - self.position) % 1
        self.position += 0.4 * (error - 1 if error > 0.5 else error)


class Analyser:
    def __init__(self, rate, sensitivity=1.0):
        # The window leans on the newest samples, so the light doesn't trail the sound.
        ramp = np.linspace(0, 1, FFT_SIZE, dtype=np.float32)
        self.window = ramp ** 6 * np.clip((1 - ramp) * 32, 0, 1)
        self.window /= self.window.sum() / 2
        freqs = np.fft.rfftfreq(FFT_SIZE, 1 / rate)
        self.ranges = [(freqs >= lo) & (freqs < hi) for lo, hi in ((30, 150), (150, 2000), (2000, 10000))]

        # Overlapping bands spaced the way we hear pitch, so every LED gets something to do.
        self.centres = np.geomspace(38, 13000, BANDS)
        below = np.maximum(self.centres * 0.17, 1.4 * freqs[1])[:, None]
        weights = np.clip(1 - np.abs(freqs - self.centres[:, None]) / below, 0, None)
        self.filters = (weights / weights.sum(axis=1, keepdims=True)).astype(np.float32)
        self.tilt = (self.centres / 1000) ** 0.6  # treble carries less energy than bass

        self.sensitivity = sensitivity
        self.peaks = np.full(3, QUIET)
        self.levels = np.zeros(3)      # bass, mid, high
        self.band_peaks = np.full(BANDS, QUIET)
        self.band_means = np.zeros(BANDS)
        self.spectrum = np.zeros(BANDS)
        self.spectrum_peak = 0.25
        self.logs = [np.zeros(BANDS)] * 3
        index = lambda lo, hi: slice(np.searchsorted(self.centres, lo), np.searchsorted(self.centres, hi))
        self.kick = Onset(index(35, 160), gap=0.22, fade=0.16)
        self.snare = Onset(index(300, 4000), gap=0.20, fade=0.14, spread=2.0)
        self.hat = Onset(index(6000, 13500), gap=0.09, fade=0.07, spread=1.6)
        self.tempo = Tempo()
        self.pitch = 0.3        # where most of the sound sits, 0 low to 1 high
        self.loudness = 0.0     # quick overall level
        self.intensity = 0.0    # how busy the last few seconds were
        self.calm = 0.0         # the same over a longer time, to notice a drop
        self.drops = 0
        self.since_drop = 0.0

    def advance(self, windows):
        for samples in windows:
            self._step(samples)

    def _step(self, samples):
        mag = np.abs(np.fft.rfft(samples * self.window))
        sens = self.sensitivity

        # Follow the loudest recent level so quiet and loud songs both fill the range.
        raw = np.array([np.sqrt(np.sum(mag[r] ** 2)) for r in self.ranges])
        self.peaks = np.maximum(np.maximum(raw, self.peaks * _fade(6)), QUIET)
        level = np.clip(raw / self.peaks * sens, 0, 1) ** 1.4
        self.levels = np.maximum(level, self.levels * _fade((0.14, 0.18, 0.10)))

        # Each band is judged partly against itself, so cymbals show up next to a heavy bass line.
        bands = np.sqrt(np.einsum("ij,j->i", self.filters, mag * mag)) * self.tilt  # @ would reserve 30 MB
        self.band_peaks = np.maximum(np.maximum(bands, self.band_peaks * _fade(10)), QUIET / 2)
        level = np.sqrt(bands / (0.15 * self.band_peaks.max() + 0.85 * self.band_peaks))
        self.band_means += (level - self.band_means) * (1 - _fade(1.5))
        steady = 0.7 * self.band_means  # take away the constant hum to leave the movement
        level = np.clip((level - steady) / (1 - steady), 0, 1)
        self.spectrum_peak = max(level.max(), self.spectrum_peak * _fade(3), 0.25)
        level = np.clip(level / self.spectrum_peak * sens, 0, 1)
        self.spectrum = np.maximum(level, self.spectrum * _fade(np.linspace(0.16, 0.08, BANDS)))

        # Compare with 20 ms ago, and with neighbouring bands so vibrato isn't taken for a hit.
        log = np.log10(1 + bands / self.band_peaks.max() * 60)
        before = self.logs[0]
        before = np.maximum(before, np.maximum(np.append(before[1:], 0), np.append(0, before[:-1])))
        rise = np.maximum(log - before, 0)
        self.logs = self.logs[1:] + [log]
        awake = raw.max() > 2 * QUIET
        kick = self.kick.update(rise, awake and raw[0] > 0.25 * self.peaks[0], sens)
        snare = self.snare.update(rise, awake, sens)
        self.hat.update(rise, awake and raw[2] > 0.2 * self.peaks[2], sens)
        self.tempo.update((kick + 0.6 * snare) if awake else 0.0)

        total = self.spectrum.sum()
        if total > 0.3:
            pitch = (self.spectrum * np.linspace(0, 1, BANDS)).sum() / total
            self.pitch += (pitch - self.pitch) * (1 - _fade(0.12))
        loud = min(1.0, 0.55 * self.levels[0] + 0.3 * self.levels[1] + 0.15 * self.levels[2])
        self.loudness = max(loud, self.loudness * _fade(0.12))
        busy = float(awake) * min(1.0, 0.5 * raw.sum() / self.peaks.sum() + 1.6 * self.spectrum.mean())
        self.intensity += (busy - self.intensity) * (1 - _fade(1.5))
        self.calm += (busy - self.calm) * (1 - _fade(7))
        self.since_drop += DT
        if self.intensity > 1.35 * self.calm + 0.08 and self.since_drop > 8:
            self.since_drop = 0.0
            self.drops += 1
