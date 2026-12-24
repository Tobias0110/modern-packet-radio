# Simulations behind the design study

Python 3 + NumPy (+ matplotlib for plots). Run inside this folder (scripts read/write files in the current directory).

| File | Purpose |
|---|---|
| `cmp.py` | channel model (ALPINE/STRESS, Rayleigh taps, frequency-domain application), RRC single-carrier simulation, OFDM effective-SNR model, 2GFSK simulation |
| `cmp2.py` | QAM re-run with alpha = 0.2 at 28.3 / 14.15 / 7.08 ksym/s (output `p2_<profile>_<snr>.npy`) |
| `run3.py` | per SNR grid point: FSK BER, OFDM effective SNR, first-pass QAM SINR (output `part_<profile>_<snr>.npz`) |
| `ana2.py` | datasheet-calibrated throughput comparison (reads `part_*.npz`, `p2_*.npy`) |
| `dop.py` | Doppler / pilot-density study |
| `uhf.py` | 70 cm slice (FSK ISI floor, OFDM cyclic-prefix limit) |
| `sc_isi.py` | first-pass single-carrier ISI test |
| `fec_bcc.py` | K=7 convolutional code (133,171) with puncturing, soft-decision Viterbi (vectorised), Gray QPSK/16-QAM/64-QAM, exact max-log demapper, AWGN link |
| `fec_sweep.py` | PER versus Es/N0 for the 12 coded modes (`python3 fec_sweep.py 2000` or `160`), writes `fec_K<K>.csv` and `fec_K<K>_thresholds.json` |
| `fec_plot.py` | plot of the PER curves (`fec_per_K2000.png`) |
| `ana3.py` | coded mode ladder (dominated modes removed) and net throughput on ALPINE/STRESS with the coded ladder |

Reproduce everything: `bash run_all.sh` (about 10-15 minutes on one core, a quarter of that on four). `part_*.npz` and `p2_*.npy` are committed results of the
serial run; since task 0018 the scripts split their Monte-Carlo loops into cells with one seed each (`modem.parallel`, `--jobs`, default all cores,
`MODEM_JOBS` overrides) and write new files with a `_par` / `part_par` prefix, so the committed results stay untouched (same within the
Monte-Carlo error; `fading_abstraction.py` is byte-identical).
Assumptions are listed in appendix A of the design study. Known limitations: block fading, ideal synchronisation, assumed or datasheet-derived coding thresholds.
