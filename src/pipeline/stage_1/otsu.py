import numpy as np



def otsu_threshold(x, bins=100, lo=0.0, hi=1.0):
    h, e = np.histogram(x, bins=bins, range=(lo, hi))
    c = (e[:-1] + e[1:]) / 2
    w0 = np.cumsum(h); w1 = w0[-1] - w0
    s0 = np.cumsum(h * c)
    mu0 = s0 / np.maximum(w0, 1); mu1 = (s0[-1] - s0) / np.maximum(w1, 1)
    return float(e[np.argmax(w0 * w1 * (mu0 - mu1) ** 2) + 1])