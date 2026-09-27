import subprocess, sys
from wavlib import S, load, edges
for voice, rate in [(None,120),(None,100),("Samantha",None),("Samantha",150),("Samantha",140)]:
    tot_w = tot_speech = 0
    for i, s in enumerate(S):
        raw = f"v{voice}_{rate}_{i}.aiff"; wav = raw.replace(".aiff",".wav")
        subprocess.run(["say","-o",raw] + (["-v",voice] if voice else []) + (["-r",str(rate)] if rate else []) + [s], check=True)
        subprocess.run(["ffmpeg","-v","error","-y","-i",raw,"-ar","48000","-ac","1","-c:a","pcm_s16le",wav], check=True)
        a, sr = load(wav); on, off, L = edges(a, sr)
        tot_w += len(s.split()); tot_speech += off-on
    print(f"voice={voice} rate={rate}: speech wpm={60*tot_w/tot_speech:.0f}")
