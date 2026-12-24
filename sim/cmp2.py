# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
import numpy as np
from cmp import draw_channel, apply_channel, rrc, PROFILES
SPS=8
HR2=rrc(0.2,SPS,12)
def sc_sinr(rng,d,a,esn0_db,rs,eq=True,ntrain=64,N=800,ntaps=15):
    k=4; lv=np.arange(-(k-1),k,2)
    s=(rng.choice(lv,N)+1j*rng.choice(lv,N))/np.sqrt(10)
    up=np.zeros(N*SPS,complex); up[::SPS]=s
    tx=np.convolve(up,HR2); fs=rs*SPS
    y=apply_channel(tx,fs,d,a)
    sigma2=1/10**(esn0_db/10)
    y=y+np.sqrt(sigma2/2)*(rng.standard_normal(len(y))+1j*rng.standard_normal(len(y)))
    r=np.convolve(y,HR2); base=len(HR2)-1
    step=SPS//2; best=None
    for off in range(step):
        idx=base+off+np.arange(N)*SPS
        if eq:
            II=np.clip(idx[:,None]+(np.arange(ntaps)[None,:]-ntaps//2)*step,0,len(r)-1); F=r[II]
            A=F[:ntrain]; b=s[:ntrain]
            w=np.linalg.solve(A.conj().T@A+sigma2*np.eye(ntaps),A.conj().T@b)
            cost=np.mean(abs(A@w-b)**2)
            if best is None or cost<best[0]: best=(cost,w,F)
        else:
            z=r[idx]; g=np.vdot(s[:ntrain],z[:ntrain])/np.vdot(s[:ntrain],s[:ntrain])
            cost=np.mean(abs(z[:ntrain]-g*s[:ntrain])**2)
            if best is None or cost<best[0]: best=(cost,g,z)
    if eq:
        _,w,F=best; z=F[ntrain:]@w
    else:
        _,g,z=best; z=z[ntrain:]
    ss=s[ntrain:]; g=np.vdot(ss,z)/np.vdot(ss,ss); e=z-g*ss
    return 10*np.log10(np.mean(abs(g*ss)**2)/np.mean(abs(e)**2))
if __name__=="__main__":
    import sys,time
    prof=sys.argv[1]; R=int(sys.argv[2]); g=int(sys.argv[3])
    RS=[28.3e3,14.15e3,7.08e3]
    rng0=np.random.default_rng(42)
    chans=[draw_channel(rng0,PROFILES[prof]) for _ in range(R)]
    rng=np.random.default_rng(2000+g)
    out=np.zeros((4,R)) # eq@RS0, eq@RS1, eq@RS2, noeq@RS0
    t0=time.time()
    for ri,(d,a) in enumerate(chans):
        for i,rs in enumerate(RS):
            out[i,ri]=sc_sinr(rng,d,a,g+10*np.log10(34e3/rs),rs,eq=True)
        out[3,ri]=sc_sinr(rng,d,a,g+10*np.log10(34e3/RS[0]),RS[0],eq=False)
    np.save(f"p2_{prof}_{g}.npy",out); print(prof,g,round(time.time()-t0,1),flush=True)
