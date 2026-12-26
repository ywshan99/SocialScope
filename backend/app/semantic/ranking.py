"""Shared retrieval, evaluation and duplicate classification primitives."""
import numpy as np

WIDTH = 192
STEP = 144
DUPLICATE = .92
RELATED = .80


def windows(text):
    """Character offsets remain stable even with supplementary Unicode characters."""
    start = 0
    while start < len(text):
        yield start, text[start:start+WIDTH]
        if start + WIDTH >= len(text):
            break
        start += STEP
    # A short closing sentence can be swamped by boilerplate in the last window.
    if len(text) > WIDTH:
        end = len(text.rstrip('。！？!?\n '))
        tail = max(text.rfind(ch, 0, end) for ch in '。！？!?\n') + 1
        if tail > start and 6 <= end - tail <= 96:
            yield tail, text[tail:end+1]


def encode_chunks(body, embed, check):
    slices = [s for _, s in windows(body)]
    unique = list(dict.fromkeys(slices))
    batches = []
    for i in range(0, len(unique), 16):
        check(12 + int(28*i/len(unique)), "分批编码完整正文")
        batches.append(embed(unique[i:i+16]))
    lookup = dict(zip(unique, np.concatenate(batches), strict=True))
    return np.stack([lookup[s] for s in slices])


def blend(center, best, exact):
    return .32 * center + .68 * best + .08 * exact


def metrics(labels, scores, threshold):
    positives = np.asarray(labels, dtype=bool)
    predicted = np.asarray(scores) >= threshold
    tp = int((predicted & positives).sum())
    precision = tp / max(1, int(predicted.sum()))
    recall = tp / max(1, int(positives.sum()))
    return dict(precision=precision, recall=recall,
                f1=2*precision*recall/max(1e-9, precision+recall), fp=int(predicted.sum())-tp,
                fn=int(positives.sum())-tp)


def calibrate(labels, scores):
    choices = []
    for n in range(80, 100):
        threshold = n/100
        m = metrics(labels, scores, threshold)
        choices.append((m["f1"], m["precision"], -abs(n-93), threshold))
    return max(choices)[-1]

