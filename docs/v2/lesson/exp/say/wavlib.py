import wave
import numpy as np
S = ["A private equity firm wants to buy a company worth one hundred million dollars.",
     "It puts in only thirty million of its own money.",
     "The other seventy million is borrowed, and the company itself will repay that loan.",
     "That is the whole trick of a leveraged buyout."]
def load(p):
    w = wave.open(p); n = w.getnframes(); sr = w.getframerate()
    a = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768
    return a, sr
def edges(a, sr, thr_db=-45, win=0.01):
    h = int(sr*win); k = len(a)//h
    rms = np.sqrt((a[:k*h].reshape(k, h)**2).mean(1)) + 1e-9
    db = 20*np.log10(rms); on = np.where(db > thr_db)[0]
    return on[0]*win, (on[-1]+1)*win, len(a)/sr
