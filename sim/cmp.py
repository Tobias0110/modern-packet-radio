# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
import numpy as np, time, json, sys
us=1e-6
PROFILES={
 "ALPINE":[(0,0),(8,-6),(20,-10)],            # delay us, power dB
 "STRESS":[(0,0),(12,-4),(30,-7),(60,-12)],
}
def rms_ds(p):
    d=np.array([x[0] for x in p],float); w=10**(np.array([x[1] for x in p])/10); w/=w.sum()
    m=(w*d).sum(); return np.sqrt((w*d*d).sum()-m*m)

def draw_channel(rng,prof):
    d=np.array([x[0] for x in prof])*us; w=10**(np.array([x[1] for x in prof])/10); w/=w.sum()
    a=np.sqrt(w/2)*(rng.standard_normal(len(w))+1j*rng.standard_normal(len(w)))
    return d,a
def apply_channel(x,fs,d,a):
    Nf=1<<int(np.ceil(np.log2(len(x)+int(100e-6*fs)+16)))
    X=np.fft.fft(x,Nf); f=np.fft.fftfreq(Nf,1/fs)
    H=sum(ai*np.exp(-2j*np.pi*f*di) for di,ai in zip(d,a))
    return np.fft.ifft(X*H)[:Nf]

# ---------------- RRC single carrier -----------------
def rrc(alpha,sps,span):
    n=np.arange(-span*sps//2,span*sps//2+1)/sps; h=np.zeros_like(n)
    for i,t in enumerate(n):
        if abs(t)<1e-9: h[i]=1-alpha+4*alpha/np.pi
        elif abs(abs(4*alpha*t)-1)<1e-9:
            h[i]=alpha/np.sqrt(2)*((1+2/np.pi)*np.sin(np.pi/(4*alpha))+(1-2/np.pi)*np.cos(np.pi/(4*alpha)))
        else: h[i]=(np.sin(np.pi*t*(1-alpha))+4*alpha*t*np.cos(np.pi*t*(1+alpha)))/(np.pi*t*(1-(4*alpha*t)**2))
    return h/np.sqrt(np.sum(h**2))
SPS=8; RS_Q=27e3; HR=rrc(0.25,SPS,12)
def sc_qam_sinr(rng,d,a,esn0_db,eq=True,ntrain=64,N=800,ntaps=15):
    k=4; lv=np.arange(-(k-1),k,2)
    s=(rng.choice(lv,N)+1j*rng.choice(lv,N))/np.sqrt(10)   # 16QAM test symbols (SINR is const-independent)
    up=np.zeros(N*SPS,complex); up[::SPS]=s
    tx=np.convolve(up,HR); fs=RS_Q*SPS
    y=apply_channel(tx,fs,d,a)
    es_n0=10**(esn0_db/10); sigma2=1/es_n0
    y=y+np.sqrt(sigma2/2)*(rng.standard_normal(len(y))+1j*rng.standard_normal(len(y)))
    r=np.convolve(y,HR); base=len(HR)-1
    best=None
    step=SPS//2
    for off in range(step):
        idx=base+off+np.arange(N)*SPS
        if eq:
            II=idx[:,None]+(np.arange(ntaps)[None,:]-ntaps//2)*step
            II=np.clip(II,0,len(r)-1); F=r[II]
            A=F[:ntrain]; b=s[:ntrain]
            lam=sigma2*1.0
            w=np.linalg.solve(A.conj().T@A+lam*np.eye(ntaps),A.conj().T@b)
            e=A@w-b; cost=np.mean(abs(e)**2)
            if best is None or cost<best[0]: best=(cost,w,F)
        else:
            z=r[idx]; g=np.vdot(s[:ntrain],z[:ntrain])/np.vdot(s[:ntrain],s[:ntrain])
            cost=np.mean(abs(z[:ntrain]-g*s[:ntrain])**2)
            if best is None or cost<best[0]: best=(cost,g,z)
    if eq:
        _,w,F=best; z=F[ntrain:]@w; ss=s[ntrain:]
        # remove residual complex gain bias
        g=np.vdot(ss,z)/np.vdot(ss,ss); e=z-g*ss
    else:
        _,g,z=best; z=z[ntrain:]; ss=s[ntrain:]; e=z-g*ss
    return 10*np.log10(np.mean(abs(g*ss)**2)/np.mean(abs(e)**2))

# ---------------- OFDM (software, 34 kHz) ---------------
def ofdm_effsnr(d,a,snr_avg_db,ntones=27,df=1250.0,fc_off=0.0):
    k=np.arange(ntones)-ntones//2
    f=k*df
    H=sum(ai*np.exp(-2j*np.pi*f*di) for di,ai in zip(d,a))
    snr=10**(snr_avg_db/10)*abs(H)**2
    # capacity-based effective SNR
    return 10*np.log10(2**np.mean(np.log2(1+snr))-1)

# ---------------- 2GFSK --------------------------------
def gauss_taps(bt,sps,span=4):
    t=np.arange(-span*sps//2,span*sps//2+1)/sps
    a=np.sqrt(np.log(2)/2)/bt
    g=np.exp(-(t*a*np.pi)**2*0+ -(t**2)*(2*np.pi**2*bt**2)/np.log(2))
    return g/g.sum()
def butter_lp_fft(x,fs,fc,order=4):
    Nf=len(x); f=np.fft.fftfreq(Nf,1/fs)
    H=1/np.sqrt(1+(f/fc)**order*0+(f/fc)**(2*order))
    return np.fft.ifft(np.fft.fft(x)*H)
def fsk_ber(rng,d,a,baud,ebn0_db,nbits=4000,sps=16,h_idx=0.5,bt=0.5,rxbw_mult=0.75):
    bits=rng.integers(0,2,nbits); nrz=2*bits-1.0
    up=np.repeat(nrz,sps)
    g=gauss_taps(bt,sps)
    fr=np.convolve(up,g,mode='same')
    dev=h_idx*baud/2   # peak deviation = h*baud/2
    ph=2*np.pi*dev*np.cumsum(fr)/(baud*sps)
    tx=np.exp(1j*ph); fs=baud*sps
    y=apply_channel(tx,fs,d,a)
    sigma2=sps/10**(ebn0_db/10)
    y=y+np.sqrt(sigma2/2)*(rng.standard_normal(len(y))+1j*rng.standard_normal(len(y)))
    y=butter_lp_fft(y,fs,rxbw_mult*baud)
    fi=np.angle(y[1:]*np.conj(y[:-1]))
    fi=np.concatenate([[0],fi])
    # integrate over middle half of symbol; choose best offset by correlation with known first 64 bits
    best=None
    for off in range(sps):
        idxs=off+np.arange(nbits)*sps
        m=np.array([fi[max(i-sps//4,0):i+sps//4+1].mean() if i+sps//4+1<len(fi) else 0 for i in idxs]) if False else None
        # vectorised box average
        cs=np.cumsum(np.concatenate([[0],fi]))
        lo=np.clip(idxs-sps//4,0,len(fi)); hi=np.clip(idxs+sps//4+1,0,len(fi))
        m=(cs[hi]-cs[lo])/np.maximum(hi-lo,1)
        c=abs(np.sum(m[:64]*nrz[:64]))
        if best is None or c>best[0]: best=(c,m)
    m=best[1]; sgn=np.sign(np.sum(m[:64]*nrz[:64])) or 1.0
    dec=(sgn*m>0).astype(int)
    lag=0
    return np.mean(dec[64:-8]!=bits[64:-8])
if __name__=="__main__":
    for k,v in PROFILES.items(): print(k,"rms delay spread %.1f us"%rms_ds(v))
    rng=np.random.default_rng(0)
    # sanity: AWGN FSK BER at Eb/N0=12 dB, flat
    d,a=np.array([0.0]),np.array([1+0j])
    for eb in (8,12,16):
        print("FSK 9.6k flat Eb/N0",eb,"BER",np.mean([fsk_ber(rng,d,a,9600,eb) for _ in range(5)]))
    t=time.time(); fsk_ber(rng,d,a,28800,20); print("fsk time",time.time()-t)
    t=time.time(); print(sc_qam_sinr(rng,d,a,25)); print("sc time",time.time()-t)
