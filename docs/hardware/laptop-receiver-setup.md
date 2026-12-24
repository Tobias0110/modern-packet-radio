# Laptop receiver with the HackRF (on-air phases 0-3)

The receive chain for the on-air tests (`docs/onair-test-procedure.md`) runs on a laptop with the HackRF clone (TCXO, about -0.3 ppm,
no ppm correction needed). Tested on the development PC (Ubuntu 24.04, Python 3.12, HackRF firmware API 1.06); the laptop needs the
same packages. Receive only: nothing in these steps can transmit.

## Installation (Ubuntu 24.04 or Debian 12 class system)

    sudo apt install git python3-numpy python3-scipy python3-matplotlib python3-soapysdr soapysdr-tools \
                     soapysdr0.8-module-hackrf hackrf
    git clone <repository> modern-packet-radio && cd modern-packet-radio    # or copy the working tree
    hackrf_info                     # must list the board (a clone may print a board-revision pipe error: harmless)
    SoapySDRUtil --find             # must list "driver = hackrf"
    python3 -m pytest -q            # optional: the test suite needs only NumPy/SciPy (no hardware)

The `hackrf` package installs the udev rule for USB access without root (`/usr/lib/udev/rules.d/60-libhackrf0.rules`; the user must be in the
`plugdev` group, then log out and in again). RTL-SDR on the laptop as well: add `soapysdr0.8-module-rtlsdr rtl-sdr` and blacklist the DVB
driver if `rtl_test` reports it (`/etc/modprobe.d/blacklist-rtl.conf` with `blacklist dvb_usb_rtl28xxu`).
Clock: enable NTP (`timedatectl set-ntp true`; check `timedatectl` shows "System clock synchronized: yes") so recordings can be matched
with the transmit log.

## Recording

    python3 -m analysis.record --device hackrf --freq 144.88e6 --gain-elements LNA=16,VGA=20 --duration 180 --out recordings/site1_run1

- Tuned 75 kHz above `--freq` (DC spike off the channel); 250 kS/s output (the HackRF runs at 1 MS/s and the recorder decimates by 4
  while streaming to disk; memory stays about 130 MB for any duration). 250 kS/s complex float is 2 MB/s, 120 MB per minute.
- Gain: use `--gain-elements LNA=<0-40, 8 dB steps>,VGA=<0-62, 2 dB steps>`; the RF amplifier (AMP, 14 dB) stays off unless `--amp`
  is given (the overall `--gain` would otherwise switch it on above about 40 dB). Short range (phase 1a): LNA=0-8, VGA=10-20. Field: start
  at LNA=24, VGA=20 and raise until the noise floor rises, watching the recorder's report line.
- The report line gives RMS and peak level and the fraction of clipped samples; above 1e-5 the recorder says "lower the gain". The
  HackRF's DC offset dominates the RMS (about -26 dBFS) and is removed by the analysis.

## Analysis on the laptop

    python3 -m analysis.analyze recordings/site1_run1.cf32         # sounder frame v0: SNR, SINR, delay spread, fading, offsets
    python3 -m analysis.rx_v1 recordings/site1_run1.cf32           # frame v1 bursts: header decode rate, PER, SINR per burst
    python3 -m analysis.rx_v1 --device hackrf --freq 144.88e6 --duration 60 --gain-elements LNA=16,VGA=20
                                                                    # record with the HackRF, then decode (one command)

Both read the `.sigmf-meta` next to the recording (sample rate, offset, frame parameters). Results go to `analysis/results/<name>/`.

## Phase 0 check before carrying the laptop anywhere
Conducted: Lime TX -> switch RF3 -> Homemade1 -> at least 50 dB -> HackRF (antenna off), as in task 0009 part 4 (`--path rf3_cal`, owner's
flag). Expected: carrier offset about -130 Hz against the Lime (Lime -1.14 ppm, HackRF -0.2 ppm), every frame decoded. Then repeat the
recording on the laptop.

## RTL-SDR on the laptop
Steps (packages, udev rules, DVB driver blacklist, `rtl_test -t`, `SoapySDRUtil --find`, 20 minute warm-up, first recording, calibration file) are in `analysis/README.md`, section "RTL-SDR on the laptop". The RTL-SDR (no TCXO) needs the frequency correction: the recorder default is `--ppm 30` (HackRF: 0). It is the receiver for the valley and mobile phases (tuner gain 49.6); the laptop run is for the owner.
