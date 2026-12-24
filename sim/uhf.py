# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""uhf.py [--jobs N] : 70 cm slice, 2GFSK uncoded BER under the Rayleigh alpine/stress channels and the OFDM cyclic-prefix ISI limit.
Cells: profile x baud rate x chunk of 25 of the 100 channels (40 cells), one seed per cell (modem.parallel), so the result does not depend on --jobs;
the channel set is drawn once per profile (seed 7). The random streams differ from the version before 2026-10-22; the printed table is the only output."""
import sys, argparse
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from cmp import *
R=100; CHUNK=25; BAUDS=(50e3,100e3,200e3,300e3,600e3)

def ber_chunk(arg):
    chans,baud,seed=arg
    rng=np.random.default_rng(seed)
    return [fsk_ber(rng,d,a,baud,30,nbits=3000) for d,a in chans]

# OFDM option-2-like ISI limit: Tu=96us, Tcp=24us
def ofdm_sir(prof,Tu=96.0,Tcp=24.0):
    d=np.array([x[0] for x in PROFILES[prof]],float); w=10**(np.array([x[1] for x in PROFILES[prof]])/10); w/=w.sum()
    sig=0;intf=0
    for di,wi in zip(d,w):
        ex=max(di-Tcp,0)/Tu
        sig+=wi*(1-ex); intf+=wi*(2*ex-ex*ex)
    return 10*np.log10(sig/intf) if intf>0 else np.inf

if __name__=="__main__":
    ap=argparse.ArgumentParser(); add_jobs_argument(ap); a=ap.parse_args()
    rng=np.random.default_rng(7)
    print("70cm slice: 2GFSK (h=0.5, GBT 0.5) uncoded BER under Rayleigh alpine channel, Eb/N0=30 dB (ISI-dominated)")
    profs=("ALPINE","STRESS")
    chans={prof:[draw_channel(rng,PROFILES[prof]) for _ in range(R)] for prof in profs}
    cells=[(prof,baud,c0) for prof in profs for baud in BAUDS for c0 in range(0,R,CHUNK)]
    out=pmap(ber_chunk,[(chans[p][c0:c0+CHUNK],baud,sd) for (p,baud,c0),sd in zip(cells,spawn_seeds(7,len(cells)))],jobs=a.jobs)
    ber={}
    for (p,baud,c0),v in zip(cells,out): ber.setdefault((p,baud),[]).extend(v)
    for prof in profs:
        for baud in BAUDS:
            b=np.array(ber[(prof,baud)])
            print(f"{prof:6s} {baud/1e3:5.0f} kbaud (T={1e6/baud:5.1f}us): median BER {np.median(b):.1e}, usable(BER<1e-2): {np.mean(b<1e-2)*100:3.0f}%, good(BER<1e-3): {np.mean(b<1e-3)*100:3.0f}%")
    for prof in profs:
        print(prof,"OFDM (Tu=96us, CP=24us) ISI-limited SIR: %.1f dB"%ofdm_sir(prof))
        print(prof,"OFDM with CP=48us:", "%.1f dB"%ofdm_sir(prof,Tu=96,Tcp=48))
