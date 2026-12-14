"""Windowed three-axis acceleration, amplitudes in g and integrated PSD in g²."""
import cmath
import math
import statistics
from functools import lru_cache
try:
    from numpy.fft import rfft
except ImportError:
    rfft = None

BANDS = ((0.5,3),(3,10),(10,30),(30,45))

def dominant_bin(amplitudes):
    peak=max(range(1,len(amplitudes)),key=amplitudes.__getitem__)
    # At Nyquist the periodic Hann leaks half into the neighbouring FFT bin.
    # Doubling that interior amplitude creates a tie with the endpoint.
    if peak==len(amplitudes)-2 and math.isclose(amplitudes[peak],amplitudes[-1],rel_tol=1e-12):
        return len(amplitudes)-1
    return peak

@lru_cache(maxsize=16)
def roots(n):
    return tuple(cmath.exp(-2j*math.pi*k/n) for k in range(n//2))

def fft(values):
    if len(values)==1:
        return values
    even, odd = fft(values[::2]), fft(values[1::2])
    terms = [v*w for v,w in zip(odd,roots(len(values)))]
    return [a+b for a,b in zip(even,terms)] + [a-b for a,b in zip(even,terms)]

def analyze(axes, rate, window="hann", bands=BANDS, combine="rss"):
    n = len(axes)
    if n < 4 or n & (n-1) or rate<=0 or window not in ("hann","rect"):
        raise ValueError("Expected power-of-two window, positive rate and hann/rect")
    weights = [0.5-0.5*math.cos(2*math.pi*i/n) if window=="hann" else 1 for i in range(n)]
    scale = sum(weights)
    power_scale = n*sum(w*w for w in weights)
    bins = [k*rate/n for k in range(n//2+1)]
    combined = [0.0]*len(bins)
    power = [0.0]*len(bins)
    result, centered, spectra = {}, [], []
    for name,axis in zip("xyz",zip(*axes)):
        mean = statistics.fmean(axis)
        dynamic = [x-mean for x in axis]
        centered.append(dynamic)
        rms = math.sqrt(sum(x*x for x in dynamic)/n)
        result[f"rms_{name}_g"] = result[f"std_{name}_g"] = rms
        result[f"peak_to_peak_{name}_g"] = max(axis)-min(axis)
        values = [x*w for x,w in zip(dynamic,weights)]
        spectrum = rfft(values) if rfft else fft(values)[:len(bins)]
        amplitudes = []
        for k,z in enumerate(spectrum):
            factor = 1 if k in (0,n//2) else 2
            amplitude = factor*abs(z)/scale
            amplitudes.append(amplitude)
            combined[k] += amplitude**2
            power[k] += factor*abs(z)**2/power_scale
        spectra.append(amplitudes)
        peak = dominant_bin(amplitudes)
        result[f"dominant_frequency_{name}_hz"] = bins[peak] if amplitudes[peak] else None
    if combine not in ("rss","strongest-axis"):raise ValueError("Unknown spectrum combination")
    total = [math.sqrt(v) for v in combined] if combine=="rss" else list(map(max,zip(*spectra)))
    peak = dominant_bin(total)
    result["dominant_frequency_total_hz"] = bins[peak] if total[peak] else None
    result["dominant_amplitude_g"] = total[peak]
    local=[k for k in range(1,len(total)) if total[k]>total[k-1] and (k+1==len(total) or total[k]>=total[k+1])]
    if total[peak] and peak==len(total)-1 and peak-1 in local and math.isclose(total[peak-1],total[peak],rel_tol=1e-12):
        local.remove(peak-1)
    peaks=([peak]+sorted((k for k in local if k!=peak),key=total.__getitem__,reverse=True))[:3] if total[peak] else []
    for i in range(3):
        result[f"peak_{i+1}_hz"]=bins[peaks[i]] if i<len(peaks) else None
        result[f"peak_{i+1}_g"]=total[peaks[i]] if i<len(peaks) else None
    noise = statistics.median(total[1:])
    result["spectral_peak_quality"] = total[peak]/noise if noise else None
    result["peak_acceleration_g"] = max(math.hypot(*v) for v in zip(*centered))
    result["rms_total_g"] = math.hypot(*(result[f"rms_{a}_g"] for a in "xyz"))
    for lo,hi in bands:
        result[f"bandpower_{lo:g}_{hi:g}_g2"] = sum(p for f,p in zip(bins,power) if lo<=f<hi)
    return result,bins,spectra
