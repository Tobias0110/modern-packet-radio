# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
import numpy as np, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.rcParams.update({"font.size":9,"axes.grid":True,"grid.alpha":0.3,"figure.dpi":200,"axes.spines.top":False,"axes.spines.right":False})
C={"fsk":"#c0392b","eq":"#1f6fb2","ne":"#7fb3e6","of":"#2e8b57"}
# --- Fig: power delay profiles
fig,ax=plt.subplots(1,2,figsize=(6.4,2.3),sharey=True)
for a,(nm,p) in zip(ax,{"ALPINE (σ = 5.7 µs)":[(0,0),(8,-6),(20,-10)],"STRESS (σ = 14.2 µs)":[(0,0),(12,-4),(30,-7),(60,-12)]}.items()):
    a.stem([x[0] for x in p],[x[1] for x in p],bottom=-15,basefmt=" ")
    a.axvline(37,color="gray",ls="--",lw=0.8); a.text(38,-3,"symbol time\n35 µs",fontsize=7,color="gray")
    a.set_title(nm,fontsize=9); a.set_xlabel("delay (µs)"); a.set_xlim(-2,70)
ax[0].set_ylabel("tap power (dB)"); ax[0].set_ylim(-15,2)
plt.tight_layout(); plt.savefig("fig_pdp.png"); plt.close()
# --- Fig: throughput
X=[10,15,20,25,30,35]
D={"ALPINE":{"fsk":[9.3,17.0,21.7,22.8,23.2,23.5],"eq":[10.7,20.3,35.5,55.7,74.6,87.2],"ne":[7.6,17.6,27.4,37.4,44.2,48.4],"of":[6.6,16.6,32.0,56.7,83.8,100.3]},
   "STRESS":{"fsk":[7.3,13.2,17.3,19.1,19.6,19.9],"eq":[10.0,18.7,32.0,51.1,67.9,77.8],"ne":[5.5,11.1,16.9,19.4,21.5,21.6],"of":[6.7,17.0,30.8,56.1,82.9,99.7]}}
lab={"fsk":"2GFSK chip (RS FEC)","eq":"Single-carrier QAM + multipath equalizer","ne":"Single-carrier QAM, no multipath equalization","of":"OFDM (software)"}
for nm,d in D.items():
    fig,a=plt.subplots(figsize=(6.2,3.3))
    for k in ("fsk","ne","eq","of"):
        a.plot(X,d[k],marker="o",ms=3.5,color=C[k],label=lab[k],ls="--" if k=="of" else "-")
    a.set_xlabel("Peak-power SNR in 34 kHz (dB)"); a.set_ylabel("Net throughput (kbps)")
    a.legend(fontsize=7.5,frameon=False); plt.tight_layout(); plt.savefig(f"fig_tp_{nm.lower()}.png"); plt.close()
# --- Fig: pilots
P=[9,18,36,72,144,450]
S={"2m, 36 km/h (5 Hz)":[105.1,93.0,81.0,68.7,57.1,13.4],"2m, 100 km/h (13.4 Hz)":[88.0,76.0,63.9,51.9,40.1,5.2],
   "70cm, 100 km/h (40 Hz)":[68.8,57.0,45.0,32.9,21.1,-1.7],"70cm, 250 km/h (100 Hz)":[53.1,41.0,29.0,17.3,6.6,-2.3]}
fig,a=plt.subplots(figsize=(6.2,3.7))
for k,v in S.items(): a.plot(range(len(P)),np.minimum(v,60),marker="o",ms=3.5,label=k)
a.set_xticks(range(len(P))); a.set_xticklabels(["1/9","1/18","1/36","1/72","1/144","preamble\nonly"])
a.set_xlabel("pilot density (pilots per symbol)"); a.set_ylabel("channel-estimation SIR ceiling (dB)\n(capped at 60)")
a.axhspan(0,24,color="#f4d3d3",alpha=0.5); a.text(0.05,12,"too low for 64-QAM (≈ 22 dB needed)",fontsize=7.5)
a.legend(fontsize=7.5,frameon=False,loc="upper center",bbox_to_anchor=(0.5,-0.30),ncol=2); plt.tight_layout(); plt.savefig("fig_pilots.png"); plt.close()
# --- Fig: FSK vs QAM thresholds (datasheet graphs)
fig,a=plt.subplots(figsize=(5.6,3.0))
a.plot([2,3,4],[14.7,21.5,28.0],marker="s",color=C["fsk"],label="Multi-level FSK (4/8/16-FSK), FI-2.x")
a.plot([2,4,5,6],[10.7,17.3,21.7,24.0],marker="o",color=C["eq"],label="QAM (4/16/32/64-QAM), FI-4.x")
a.set_xlabel("bits per symbol"); a.set_ylabel("SNR for raw BER = 1e-3 (dB)"); a.legend(fontsize=8,frameon=False)
plt.tight_layout(); plt.savefig("fig_fsk_qam.png"); plt.close()
# --- Fig: burst timeline
fig,a=plt.subplots(figsize=(6.4,2.1))
segs=[(0,5,"#9bb7d4"),(7,64,"#1f6fb2"),(73,3,"#9bb7d4")]
for s_,w,c in segs: a.barh(0,w,left=s_,color=c,edgecolor="k",height=0.5)
a.text(39,0,"Data burst (64-QAM-class mode)",ha="center",va="center",fontsize=8,color="white")
a.annotate("Announce\n(base mode)",(2.5,0.25),(2.5,0.85),ha="center",fontsize=7,arrowprops=dict(arrowstyle="-",lw=0.5))
a.annotate("ACK\n(base mode)",(74.5,0.25),(74.5,0.85),ha="center",fontsize=7,arrowprops=dict(arrowstyle="-",lw=0.5))
a.text(6,-0.42,"switch + PA ramp",fontsize=6.5,ha="center"); a.text(72,-0.42,"switch back to base",fontsize=6.5,ha="center")
a.set_xlim(-2,80); a.set_ylim(-0.6,1.5); a.set_yticks([]); a.set_xlabel("time (ms), illustrative for a 1 kB payload at about 125 kbps"); a.grid(False)
plt.tight_layout(); plt.savefig("fig_burst.png"); plt.close()
print("figs ok")
