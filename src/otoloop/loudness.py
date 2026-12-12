"""ラウドネス(ITU-R BS.1770 / LUFS)の計測。ゲームや配信の音量基準に使う。"""
import numpy as np
from scipy.signal import lfilter

SR = 44100


def _biquad_highshelf(fs, fc=1500.0, gain_db=4.0, q=1 / np.sqrt(2)):
    A = 10 ** (gain_db / 40)
    w0 = 2 * np.pi * fc / fs
    alpha = np.sin(w0) / (2 * q)
    c = np.cos(w0)
    sa = 2 * np.sqrt(A) * alpha
    b = [A * ((A + 1) + (A - 1) * c + sa), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - sa)]
    a = [(A + 1) - (A - 1) * c + sa, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - sa]
    return np.array(b) / a[0], np.array(a) / a[0]


def _biquad_highpass(fs, fc=38.0, q=0.5):
    w0 = 2 * np.pi * fc / fs
    alpha = np.sin(w0) / (2 * q)
    c = np.cos(w0)
    b = [(1 + c) / 2, -(1 + c), (1 + c) / 2]
    a = [1 + alpha, -2 * c, 1 - alpha]
    return np.array(b) / a[0], np.array(a) / a[0]


def k_weight(x, fs=SR):
    b1, a1 = _biquad_highshelf(fs)
    b2, a2 = _biquad_highpass(fs)
    return lfilter(b2, a2, lfilter(b1, a1, x, axis=0), axis=0)


def lufs(x, fs=SR, loop=False, pre=None):
    """統合ラウドネス(LUFS)。loop=True ならループとして(末尾を少し前に足してフィルタを定常状態にして)測る。
    pre を渡すと、測る前に各チャンネルへその処理をかける(長い曲でも全体のコピーを作らずに済む)"""
    x = np.asarray(x)
    if x.ndim == 1:
        x = x[:, None]
    n = len(x)
    w = min(n, int(2 * fs)) if loop else 0
    power = np.zeros(n)
    for c in range(x.shape[1]):
        ch = x[:, c].astype(float)
        if pre is not None:
            ch = pre(ch)
        if w:
            ch = np.concatenate([ch[n - w:], ch])
        power += k_weight(ch, fs)[w:] ** 2
    blk = int(0.4 * fs)
    hop = int(0.1 * fs)
    if n < blk:
        return float(-0.691 + 10 * np.log10(np.mean(power) + 1e-20))
    cs = np.concatenate([[0], np.cumsum(power)])
    starts = np.arange(0, n - blk + 1, hop)
    z = (cs[starts + blk] - cs[starts]) / blk
    lk = -0.691 + 10 * np.log10(z + 1e-20)
    z = z[lk > -70]
    if len(z) == 0:
        return -70.0
    rel = -0.691 + 10 * np.log10(np.mean(z)) - 10
    z2 = z[(-0.691 + 10 * np.log10(z)) > rel]
    return float(-0.691 + 10 * np.log10(np.mean(z2 if len(z2) else z)))


def true_peak_db(x, oversample=4):
    """4倍オーバーサンプリングでのピーク(dBTP)。サンプル間で生じるピークも拾う"""
    from scipy.signal import resample_poly
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n == 0:
        return -240.0
    # 長い曲でもメモリを食わないよう、少し重ねた区切りごとに測る(区切りの端は捨てるので結果は一括と同じ)
    block, margin = 1 << 18, 256
    peak = 0.0
    for s in range(0, n, block):
        a, b = max(0, s - margin), min(n, s + block + margin)
        y = resample_poly(x[a:b], oversample, 1, axis=0)
        y = y[(s - a) * oversample:(s - a + min(block, n - s)) * oversample]
        peak = max(peak, float(np.max(np.abs(y))))
    return float(20 * np.log10(peak + 1e-12))
