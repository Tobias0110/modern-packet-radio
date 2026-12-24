# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
import sys
import numpy as np
PART=sys.argv[1] if len(sys.argv)>1 else "part"   # prefix of the run3.py outputs: "part" (committed) or "part_par" (parallel run3.py default)
GRID=np.array(range(-5,36,5)); BAUDS=[4800,9600,19200,28800,36000]
RS=[28.3e3,14.15e3,7.08e3]; MAC=0.75; MARG=1.0; PIL=8/9
# datasheet-calibrated ladder (AWGN, PER20%, 182B): (name, info bits/sym, threshold dB Es/N0, PAPR dB)
LAD=[("4QAM r.52",1.04,3.5,5.2),("4QAM r.75",1.5,8.8,5.2),("16QAM r.52",2.08,11.0,6.8),
     ("16QAM r.75",3.0,13.3,6.8),("32QAM r.80",4.0,15.7,7.3),("64QAM r.83",4.98,21.2,7.3)]
OFDM_PAPR=8.5; OFDM_RS=28.6e3
def interp(row,x): return np.interp(x,GRID,row)   # linear in dB, clamp at ends
def qam_rate(sinr_curve_fn,rs,pep,eff=PIL):
    best=0
    for nm,b,th,pp in LAD:
        s=sinr_curve_fn(pep-pp)
        if s>=th+MARG: best=max(best,rs*b*eff*MAC)
    return best
def fsk_rate(be,ri,gi):
    r=0
    for bi,b in enumerate(BAUDS):
        v=be[bi,ri,gi]
        if v<=4e-3: r=max(r,b*0.875)
        elif v<=1e-2: r=max(r,b*0.749)
    return r*MAC
def run(prof):
    P=np.stack([np.load(f"p2_{prof}_{g}.npy") for g in GRID],axis=-1)   # (4,R,G)
    parts=[np.load(f"{PART}_{prof}_{g}.npz") for g in GRID]
    of=np.stack([p['of'] for p in parts],axis=-1)           # (R,G)
    be=np.stack([p['be'] for p in parts],axis=-1)           # (nb,R,G)
    R=P.shape[1]; out={}
    for pep in (10,15,20,25,30,35):
        gi=list(GRID).index(pep)
        fs=[];ce=[];cn=[];of_=[]
        for ri in range(R):
            fs.append(fsk_rate(be,ri,gi))
            # chip QAM with multipath-capable equaliser: best over 3 symbol rates
            ce.append(max(qam_rate(lambda x,i=i:interp(P[i,ri],x),RS[i],pep) for i in range(3)))
            # chip QAM where equaliser does NOT handle multipath
            cn.append(qam_rate(lambda x:interp(P[3,ri],x),RS[0],pep))
            # OFDM: modes + repetition x1,x2,x4
            best=0
            for rep,gain in ((1,0),(2,3.0),(4,6.0)):
                for nm,b,th,pp in LAD:
                    s=interp(of[ri],pep-OFDM_PAPR)+gain
                    if s>=th+MARG: best=max(best,OFDM_RS*b*MAC/rep)
            of_.append(best)
        out[pep]=[np.mean(x)/1e3 for x in (fs,ce,cn,of_)]+[np.mean(np.array(x)==0) for x in (fs,ce,cn,of_)]
    return out
for prof in ("ALPINE","STRESS"):
    o=run(prof)
    print("\n",prof,"net kbps @ peak-power SNR in 34kHz  |  outage fraction")
    print("PEP  FSK  QAM(+multipath EQ)  QAM(no multipath EQ)  OFDM || outage FSK / QAM-EQ / QAM-noEQ / OFDM")
    for pep,v in o.items():
        print(f"{pep:3d}  {v[0]:5.1f}  {v[1]:8.1f}  {v[2]:12.1f}  {v[3]:9.1f} ||  {v[4]:.2f} / {v[5]:.2f} / {v[6]:.2f} / {v[7]:.2f}")
    for pep in (5,):
        pass
