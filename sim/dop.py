# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
import numpy as np
rng=np.random.default_rng(5)
Rs=28.3e3; N=450; T=1/Rs
def jakes(fd,n,M=32):
    t=np.arange(n)*T
    th=rng.uniform(0,2*np.pi,M); ph=rng.uniform(0,2*np.pi,M)
    return np.sum(np.exp(1j*(2*np.pi*fd*np.cos(th)[:,None]*t[None,:]+ph[:,None])),axis=0)/np.sqrt(M)
def sir_db(fd,P,trials=400):
    num=0;den=0
    for _ in range(trials):
        h=jakes(fd,N+P)
        pil=np.arange(0,N+P,P) if P<N else np.array([0])
        est=np.interp(np.arange(N),pil,h[pil].real)+1j*np.interp(np.arange(N),pil,h[pil].imag)
        if P>=N: est=np.full(N,h[0])
        num+=np.mean(abs(h[:N])**2); den+=np.mean(abs(h[:N]-est)**2)
    return 10*np.log10(num/den)
print("Channel-estimation SIR ceiling (dB), 450-symbol packet (~16 ms), flat Rayleigh, linear interpolation, noise-free pilots")
print("fd(Hz)  scenario                      P=9(1/9)  18   36   72  144  preamble-only")
for fd,lab in ((5,"2m, 36 km/h"),(13.4,"2m, 100 km/h"),(40,"70cm, 100 km/h"),(100,"70cm, 250 km/h")):
    row=[sir_db(fd,P) for P in (9,18,36,72,144,450)]
    print(f"{fd:5.1f}   {lab:28s}"+"".join(f"{v:7.1f}" for v in row))
