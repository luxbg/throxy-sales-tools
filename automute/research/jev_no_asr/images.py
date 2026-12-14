"""Render a call prefix (file audio 0..n s, pickup at 1 s) as a PNG for Jev 1.14 images. Pure numpy + PIL.
kind 'mel'   : log-mel spectrogram (64 mels, 0-8 kHz, 10 ms hop), time axis in s from pickup.
kind 'melvad': same + a speech-probability strip (Silero, from features) and loudness curve underneath.
kind 'wave'  : loudness envelope only (dB per 10 ms) with the same axis. Smallest image.
Run: python3 images.py <file> <n> <kind>  -> writes sample_<kind>.png"""
import io, sys
import numpy as np, librosa
from PIL import Image, ImageDraw
from features import load, SR, FRAME
PX_S, MAXW, H_SPEC, H_STRIP, H_AX = 200, 1500, 256, 48, 28

def cmap(x):  # 0..1 -> dark blue..yellow, simple perceptual-ish ramp
    r = np.clip(1.5 * x - 0.3, 0, 1); g = np.clip(1.3 * x - 0.1, 0, 1) ** 1.2; b = np.clip(0.6 - 0.8 * np.abs(x - 0.35), 0, 1) + 0.15 * (x < 0.2)
    return (np.stack([r, g, b], -1) * 255).astype(np.uint8)

def axis(draw, y, w, n):
    draw.rectangle([0, y, w, y + H_AX], fill=(255, 255, 255))
    for s in range(int(n) + 1):
        x = int(s / n * (w - 1)); draw.line([x, y, x, y + 6], fill=(0, 0, 0))
        draw.text((min(x + 2, w - 30), y + 8), "pickup" if s == 1 else f"{s - 1:+d}s", fill=(0, 0, 0))

def render(f, n, kind="mel", vad=None):
    a = load(f)[: int(n * SR)]
    w = max(300, min(MAXW, int(PX_S * n)))
    rows = []
    if kind in ("mel", "melvad"):
        m = librosa.power_to_db(librosa.feature.melspectrogram(y=a, sr=SR, n_fft=512, hop_length=160, n_mels=64, fmax=8000), ref=1.0)
        m = np.clip((m + 75) / 65, 0, 1)[::-1]  # fixed scale -75..-10 dB so loudness is comparable across calls
        rows.append(np.array(Image.fromarray(cmap(m)).resize((w, H_SPEC), Image.NEAREST)))
    if kind in ("melvad", "wave"):
        hop = 160; e = 20 * np.log10(np.sqrt(np.convolve(a ** 2, np.ones(hop) / hop, "same")[::hop]) + 1e-6)
        e = np.clip((e + 80) / 70, 0, 1); x = np.linspace(0, len(e) - 1, w).astype(int)
        hh = H_STRIP if kind == "melvad" else 280 - H_AX
        img = np.full((hh, w, 3), 255, np.uint8)
        for i, xi in enumerate(x): img[hh - 1 - int(e[xi] * (hh - 1)):, i] = (60, 60, 60)
        if vad is not None:  # speech prob > 0.5 -> green bar on top
            fr = np.linspace(0, min(len(vad), int(n * SR / FRAME)) - 1, w).astype(int)
            for i, j in enumerate(fr):
                if vad[j] > 0.5: img[:6, i] = (0, 170, 0)
        rows.append(img)
    im = Image.fromarray(np.vstack(rows)); out = Image.new("RGB", (w, im.height + H_AX), "white"); out.paste(im, (0, 0))
    axis(ImageDraw.Draw(out), im.height, w, n)
    x1 = int(1 / n * (w - 1)); ImageDraw.Draw(out).line([x1, 0, x1, im.height], fill=(255, 0, 0), width=2)  # pickup line
    if out.height < 280: out = out.resize((w, 280))
    buf = io.BytesIO(); out.save(buf, "PNG", optimize=True); return buf.getvalue()

if __name__ == "__main__":
    open(f"sample_{sys.argv[3]}.png", "wb").write(render(sys.argv[1], float(sys.argv[2]), sys.argv[3]))
