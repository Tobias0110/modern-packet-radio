# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""run3.py PROFILE R SNR_DB [--out-prefix part_par] [--jobs N] : per SNR grid point: FSK BER, OFDM effective SNR, first-pass QAM SINR over R channels.
Cells: one channel each (R cells), one seed per channel from modem.parallel.spawn_seeds(1000 + SNR, R), so the result does not depend on --jobs.
The R channels are the fixed set drawn with seed 42 (same for every grid point). Output <prefix>_<PROFILE>_<SNR>.npz (default prefix part_par;
the committed part_<PROFILE>_<SNR>.npz used one random stream for all channels; ana2.py reads either, see its argument)."""
import sys, time, argparse
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modem.parallel import add_jobs_argument, pmap, spawn_seeds
from cmp import *
BAUDS=[4800,9600,19200,28800,36000]

def channel(arg):
    (d,a),g,seed=arg
    rng=np.random.default_rng(seed)
    se=sc_qam_sinr(rng,d,a,g+10*np.log10(34/27),eq=True)
    sn=sc_qam_sinr(rng,d,a,g+10*np.log10(34/27),eq=False)
    of=ofdm_effsnr(d,a,g)
    be=[fsk_ber(rng,d,a,b,g+10*np.log10(34e3/b),nbits=3000) for b in BAUDS]
    return se,sn,of,be

if __name__=="__main__":
    ap=argparse.ArgumentParser(); ap.add_argument("prof"); ap.add_argument("R",type=int); ap.add_argument("g",type=int)
    ap.add_argument("--out-prefix",default="part_par"); add_jobs_argument(ap); a=ap.parse_args()
    prof,R,g=a.prof,a.R,a.g
    rng0=np.random.default_rng(42)
    chans=[draw_channel(rng0,PROFILES[prof]) for _ in range(R)]   # same channels for every grid point
    t0=time.time()
    out=pmap(channel,[(c,g,s) for c,s in zip(chans,spawn_seeds(1000+g,R))],jobs=a.jobs)
    se=np.array([o[0] for o in out]); sn=np.array([o[1] for o in out]); of=np.array([o[2] for o in out]); be=np.array([o[3] for o in out]).T
    np.savez(f"{a.out_prefix}_{prof}_{g}.npz",se=se,sn=sn,of=of,be=be)
    print(prof,g,"done in",round(time.time()-t0,1),flush=True)
