import numpy as np

def fit_pca(x_sample, d):
    """x_sample: (n, D) float32, rows already L2-normalised. Returns mean, components (d, D), explained ratio."""
    mean = x_sample.mean(0, dtype=np.float64)
    xc = x_sample.astype(np.float64) - mean
    cov = xc.T @ xc / (len(xc) - 1)
    w, v = np.linalg.eigh(cov)
    order = np.argsort(w)[::-1][:d]
    return mean.astype(np.float32), v[:, order].T.astype(np.float32), float(w[order].sum() / w.sum())

def l2(x):
    x = np.asarray(x, np.float32)
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)
