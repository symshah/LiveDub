"""
Speaker gender estimation from pitch.

Full speaker diarization is far too slow for live dubbing, but we don't need
it: we only need to know whether to use a male or a female voice. Average
vocal pitch separates those well enough.

Typical fundamental frequency:
    adult male     85 - 165 Hz
    adult female  165 - 255 Hz

We estimate the fundamental with autocorrelation over short frames, take the
median across voiced frames only (silence and noise produce garbage), and
compare against a threshold.
"""

import numpy as np

SAMPLE_RATE = 16000

F0_MIN = 70.0
F0_MAX = 320.0
FRAME = 1024          # 64 ms
HOP = 512             # 32 ms

# Two boundaries rather than one dividing line. Below MALE_MAX is confidently
# male, above FEMALE_MIN is confidently female, and the gap between them is
# genuinely ambiguous - male and female ranges really do overlap there. Rather
# than flip a coin on those lines, we report "unknown" and let the caller keep
# whoever was speaking last.
DEFAULT_MALE_MAX = 155.0
DEFAULT_FEMALE_MIN = 190.0

# Kept for anything still referring to a single split point.
DEFAULT_SPLIT_HZ = 172.0


def estimate_f0_frame(frame: np.ndarray, sr: int = SAMPLE_RATE) -> float:
    """Fundamental frequency of one frame, or 0.0 if it isn't voiced."""
    frame = frame - frame.mean()
    energy = float(np.sqrt(np.mean(frame ** 2)))
    if energy < 1e-4:
        return 0.0

    # Autocorrelation via FFT.
    n = 1 << (2 * len(frame) - 1).bit_length()
    spec = np.fft.rfft(frame, n)
    corr = np.fft.irfft(spec * np.conj(spec), n)[:len(frame)]

    if corr[0] <= 0:
        return 0.0
    corr = corr / corr[0]

    min_lag = int(sr / F0_MAX)
    max_lag = min(int(sr / F0_MIN), len(corr) - 1)
    if max_lag <= min_lag:
        return 0.0

    window = corr[min_lag:max_lag]
    peak = int(np.argmax(window)) + min_lag

    # A weak peak means unvoiced (fricatives, noise, music).
    if corr[peak] < 0.3:
        return 0.0

    # Parabolic interpolation for sub-sample accuracy.
    if 0 < peak < len(corr) - 1:
        a, b, c = corr[peak - 1], corr[peak], corr[peak + 1]
        denom = (a - 2 * b + c)
        if denom != 0:
            peak = peak + 0.5 * (a - c) / denom

    if peak <= 0:
        return 0.0
    return float(sr) / float(peak)


def median_f0(audio: np.ndarray, sr: int = SAMPLE_RATE) -> tuple[float, int]:
    """Median pitch across voiced frames. Returns (hz, voiced_frame_count)."""
    if audio.size < FRAME:
        return 0.0, 0

    values = []
    for start in range(0, len(audio) - FRAME + 1, HOP):
        f0 = estimate_f0_frame(audio[start:start + FRAME], sr)
        if F0_MIN <= f0 <= F0_MAX:
            values.append(f0)

    if not values:
        return 0.0, 0

    # Octave errors show up as scattered outliers; the median ignores them.
    return float(np.median(values)), len(values)


def classify(audio: np.ndarray, sr: int = SAMPLE_RATE,
             male_max: float = DEFAULT_MALE_MAX,
             female_min: float = DEFAULT_FEMALE_MIN) -> tuple[str, float, float]:
    """
    Returns (gender, pitch_hz, confidence).

    gender is "male", "female", or "unknown" - the latter both when there
    isn't enough voiced audio to measure and when the pitch lands in the
    overlapping middle band where a guess would be no better than a coin flip.
    """
    # Tolerate the two boundaries being given the wrong way round.
    if female_min < male_max:
        male_max, female_min = female_min, male_max

    hz, voiced = median_f0(audio, sr)

    # Fewer than ~5 voiced frames (roughly 160 ms of actual voice) isn't
    # enough to trust.
    if hz <= 0 or voiced < 5:
        return "unknown", hz, 0.0

    if hz <= male_max:
        # Confidence grows with distance from the boundary, saturating at 40 Hz.
        return "male", hz, min(1.0, (male_max - hz) / 40.0 + 0.25)

    if hz >= female_min:
        return "female", hz, min(1.0, (hz - female_min) / 40.0 + 0.25)

    return "unknown", hz, 0.0
