# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
import numpy as np
rng=np.random.default_rng(1)
Rs=27e3; T=1/Rs; sps=8; alpha=0.25; span=12
def rrc(alpha,sps,span):
    n=np.arange(-span*sps//2,span*sps//2+1)/sps
    h=np.zeros_like(n)
    for i,t in enumerate(n):
        if abs(t)<1e-9: h[i]=1-alpha+4*alpha/np.pi
        elif abs(abs(4*alpha*t)-1)<1e-9:
            h[i]=alpha/np.sqrt(2)*((1+2/np.pi)*np.sin(np.pi/(4*alpha))+(1-2/np.pi)*np.cos(np.pi/(4*alpha)))
        else:
            h[i]=(np.sin(np.pi*t*(1-alpha))+4*alpha*t*np.cos(np.pi*t*(1+alpha)))/(np.pi*t*(1-(4*alpha*t)**2))
    return h/np.sqrt(np.sum(h**2))
h=rrc(alpha,sps,span)
def qam(M,n):
    k=int(np.sqrt(M)); lv=np.arange(-(k-1),k,2)
    s=rng.choice(lv,n)+1j*rng.choice(lv,n)
    return s/np.sqrt(np.mean(np.abs(lv)**2)*2)
def run(M,paths,snr_db,N=6000,ntaps=15):
    s=qam(M,N)
    up=np.zeros(N*sps,complex); up[::sps]=s
    tx=np.convolve(up,h)
    L=len(tx); Nf=1<<int(np.ceil(np.log2(L+2000)))
    X=np.fft.fft(tx,Nf); f=np.fft.fftfreq(Nf,1/(Rs*sps))
    H=sum(a*np.exp(-2j*np.pi*f*d) for d,a in paths)
    y=np.fft.ifft(X*H)
    # noise: Es/N0 -> per-sample noise var in oversampled domain
    ps=np.mean(np.abs(tx)**2)
    if snr_db is not None:
        n0=ps*sps/10**(snr_db/10)   # noise var per sample so Es/N0 = snr (Es=sps*ps/ ... approx)
        y=y+np.sqrt(n0/2)*(rng.standard_normal(Nf)+1j*rng.standard_normal(Nf))
    r=np.convolve(y,h)  # matched filter
    best=None
    # delay of tx chain + rx = len(h)-1 ; search timing offset
    base=len(h)-1
    out={}
    # no equalizer: pick best offset
    res=[]
    for off in range(sps):
        idx=base+off+np.arange(N)*sps
        idx=idx[idx<len(r)]
        z=r[idx]; ss=s[:len(z)]
        sl=slice(200,len(z)-200)
        g=np.vdot(ss[sl],z[sl])/np.vdot(ss[sl],ss[sl])
        e=z[sl]-g*ss[sl]
        res.append((10*np.log10(np.mean(np.abs(g*ss[sl])**2)/np.mean(np.abs(e)**2)),off))
    sir_noeq,off=max(res)
    # T/2-spaced... use sps/4 spacing (2 samples/symbol) LS equalizer
    step=sps//2
    idxc=base+off+np.arange(N)*sps
    pad=ntaps//2*step
    ntr=N//2
    def feats(k):
        return np.array([r[idxc[k]+(j-ntaps//2)*step] for j in range(ntaps)])
    ks=np.arange(50,ntr)
    A=np.array([feats(k) for k in ks]); b=s[ks]
    w=np.linalg.lstsq(A,b,rcond=None)[0]
    ke=np.arange(ntr,N-50)
    Ae=np.array([feats(k) for k in ke]); z=Ae@w; ss=s[ke]
    e=z-ss
    sir_eq=10*np.log10(np.mean(np.abs(ss)**2)/np.mean(np.abs(e)**2))
    return sir_noeq,sir_eq
us=1e-6
profiles={
 "flat (reference)":[(0,1.0)],
 "echo 1us @-6dB":[(0,1),(1*us,0.5)],
 "echo 3us @-6dB":[(0,1),(3*us,0.5)],
 "echo 5us @-6dB":[(0,1),(5*us,0.5)],
 "echo 10us @-3dB":[(0,1),(10*us,0.71)],
 "echo 20us @-6dB":[(0,1),(20*us,0.5)],
 "alpine 3-ray 0/8us/20us (0,-6,-10dB)":[(0,1),(8*us,0.5),(20*us,0.316)],
 "equal 2-ray 5us (deep notch)":[(0,1),(5*us,0.95)],
}
for snr in (None,25):
    print("\nSNR(Es/N0) =", "noise-free" if snr is None else f"{snr} dB", " | symbol time %.1f us"%(T*1e6))
    print(f"{'profile':42s} {'SIR no-EQ':>10s} {'SINR EQ(15tap)':>15s}")
    for k,p in profiles.items():
        a,b=run(16,p,snr)
        print(f"{k:42s} {a:10.1f} {b:15.1f}")

print("\n--- in-band notch cases (SNR 25 dB, 16QAM) ---")
extra={
 "echo 30us @-1dB (null ~17 kHz off-centre)":[(0,1),(30*us,0.89)],
 "echo 40us @-1dB (null ~12 kHz off-centre)":[(0,1),(40*us,0.89)],
 "echo 60us @-3dB":[(0,1),(60*us,0.71)],
}
for k,p in extra.items():
    for nt in (15,31):
        a,b=run(16,p,25,ntaps=nt)
        print(f"{k:44s} taps={nt:2d} noEQ {a:6.1f} dB  EQ {b:6.1f} dB")
