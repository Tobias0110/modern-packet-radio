# Modern packet radio: a software-defined narrowband modem for 2 m and 70 cm

> [!IMPORTANT]
> **Development of this project has stopped.**
>
> While we were working on this modem, the M17 team released [FART (Fast Amateur Radio Transport)](https://github.com/M17-Project/FART) ([announcement](https://m17project.org/2026/12/13/fart-an-ip-network-for-radio-amateurs-on-70-cm-is-open-source/)). We do not want to add yet another competing standard for high-speed data on the VHF and UHF bands. In our view the FART team has built a better project in a shorter time, and future effort should go into their project.
>
> We may continue our hardware development in the future and build a radio that makes these new high-speed data modems usable on 6 m, 2 m and 70 cm.
>
> This repository stays online as a reference. Please do not build new systems on its protocol.

## What this is

A packet radio modem for amateur radio, implemented entirely in software. It was meant to be much faster than classic 1200/9600 baud packet and than modems that go through the audio path of an FM radio, while fitting into a 40 kHz channel on the 2 m band.

The repository contains the complete modem (a Python reference implementation and a C++ port), the interfaces for application programs, channel simulations, bench measurements and results from on-air field tests.

| | |
|---|---|
| Modulation | single-carrier QPSK / 16-QAM / 64-QAM, root-raised-cosine pulse, roll-off 0.2 |
| Bandwidth | about 34 kHz at 28.3 ksym/s; slower fallback rates of 14.15 and 7.08 ksym/s |
| Error correction | convolutional code with rates 1/2 to 5/6, CRC per codeword, selective repeat |
| Link | burst transmission with acknowledgements and automatic rate adaptation; the sender's callsign is sent in clear in every burst |
| Receiver | equalizer, pilot tracking, clock and frequency offset correction, impulse noise blanker, channel filter |
| Application interfaces | native TCP message interface, KISS over TCP (AX.25), ARDOP-style interface (for example for Pat / Winlink) |
| Hardware used | LimeSDR Mini v2, HackRF One, RTL-SDR; SX1255 transceiver board on a Raspberry Pi 4 as the target platform |

## How far it got

- **On air (2026, 2 m):** with 100 µW transmit power, a stationary line-of-sight link decoded 64-QAM 5/6 (37.4 kbit/s with short 250-byte bursts). Moving-car tests decoded bursts at highway speed. These were one-way tests; a complete two-way link was never operated on air.
- **Two-modem loop in simulation:** 84 kbit/s for a 100 kB transfer and 89 kbit/s for 1 MB at 30 dB SNR, including turn-around times and acknowledgements. The table with fading channels is in [`docs/goodput-figures-status.md`](docs/goodput-figures-status.md).
- **C++ port:** transmitter, receiver and the time-critical part of the link layer run on a Raspberry Pi 4 with the SX1255 board, tested over cables.
- **Not finished:** the two-way on-air link, listen-before-talk in the C++ layer, the final radio hardware and its power amplifier.

## Try it

No radio is needed: the modem has an emulated radio with a simulated partner station.

```sh
pip install numpy scipy matplotlib pytest
python3 -m tnc.server --backend radio --native-port 8002
```

[`docs/native-client-guide.md`](docs/native-client-guide.md) shows how to send messages through it. Run the tests with `python3 -m pytest` (the full suite takes up to an hour; about a dozen tests need the exact library versions or local calibration files of our setup and fail elsewhere).

**Transmitting:** the tools do a dry run by default and only transmit with an explicit `--transmit` flag. You need an amateur radio licence, and you are responsible for the rules of your country. The callsign OE3TEC appears in many examples and defaults: replace it with your own.

## What to look at if you want to learn from this project

Some parts took a lot of time and are useful outside this modem.

### Measurements

Not everyone has a laboratory spectrum analyzer at home. We used a Rohde & Schwarz FSU26 and wrote down the setup, the numbers and the mistakes.

| Topic | What we found | Where |
|---|---|---|
| SX1255 transmitter | The chip has no register to correct its LO leakage. Uncorrected, we measured -2.8 dBm on the output of our amplified board at the lowest gain, only 2.5 dB below a full-scale tone. A constant offset in the I/Q stream fixes it. The document compares the calibration through the chip's own RF loopback with a reference on the analyzer. | [`sx1255-tx-calibration.md`](docs/hardware/sx1255-tx-calibration.md) |
| SX1255 receiver next to its transmitter | The enabled TX driver raises the noise of the chip's own receiver by about 16 dB, even when nothing is sent. With the driver off the effect is gone. | [report](analysis/results/lo_into_rx_0091/report.md) |
| SX1255 board on a Raspberry Pi 4 | Bring-up in small, safe steps: I2S stream, levels, delays and output power (up to +17 dBm). | [bring-up report](analysis/results/hat_bringup_0084/report.md), [power and FSU checks](analysis/results/update78_0090/report.md), [I2S notes](docs/hardware/pi-i2s-notes.md) |
| Adjacent channels | On the LimeSDR the synthesizer's phase noise limits the neighbour channel, not the waveform. | [`tx-spectrum.md`](docs/hardware/tx-spectrum.md) |
| LimeSDR DC offset | Three different effects look like the same spike in the spectrum. How to tell them apart and what to do about each. | [`lime-dc-offset.md`](docs/hardware/lime-dc-offset.md) |
| Harmonics and filters | A transmitter with a square-wave mixer needs an output filter: 3rd LO harmonic at -10.7 dBc. Filter curves and spurious emissions measured up to 4 GHz. | [`tx-output-filter.md`](docs/hardware/tx-output-filter.md), [`bench/results/`](bench/results) |
| Power amplifier with QAM | Compression, distortion and usable power of a class A amplifier (ENI 406L) with 4/16/64-QAM. | [`pa-eni406l.md`](docs/hardware/pa-eni406l.md) |
| Strong neighbours | A packet repeater overloaded the 8-bit RTL-SDR during a field test. What that means for the ADC and the gain control. | [`frontend-dynamic-range.md`](docs/hardware/frontend-dynamic-range.md) |
| Automating the analyzer | SCPI commands and measurement scripts for the FSU. | [`bench/README.md`](bench/README.md), [`fsu-scpi-notes.md`](bench/fsu-scpi-notes.md) |

### Field tests and the receiver

- **The mobile channel on 2 m:** in our drive tests it was Rician (K about 6 dB) up to 60 km/h and close to Rayleigh above 90 km/h ([results of 2026-11-07](docs/field-results-20261107.md)).
- **Ignition noise:** the car's own ignition destroyed bursts that had plenty of signal. An impulse blanker that also marks the damaged symbols as unknown for the decoder recovered 78 bursts at one site and lost one; blanking alone was not enough ([ADR 0022](docs/decisions/0022-impulse-blanker-with-erasures.md)).
- **Honest goodput numbers:** we once counted the header twice in our own model. [`goodput-figures-status.md`](docs/goodput-figures-status.md) lists every corrected figure and the one definition we use now.

### Code: the C++ rules by Matthias

AI agents wrote the C++ port, and Matthias set the rules and reviewed the result. His two guides do not depend on this modem and can be used for other real-time C++ modules that are called from Python:

- The [**C++ style guide**](docs/cpp-port/cpp-style-guide.md): a small, readable subset of C++17. No memory allocation on the processing path, a clear split between errors, outcomes and programming errors, typed pointers and integers, and simple containers instead of template tricks. Every rule that is not a plain convention comes with its reason.
- The [**porting guide**](docs/cpp-port/porting-guide.md): how to move a Python prototype to C++. The Python code stays the executable specification, test vectors decide whether the port is right, and there is a clear cut between what Python decides and what C++ carries out in time.
- The [test framework](docs/cpp-port/testing-framework-reference-impl/README.md) that goes with them, and the review packages (`docs/cpp-port/review-package-*.md`), in which every deviation from the rules had to be listed.

## How this differs from FART

If you want to get on the air, use [FART](https://github.com/M17-Project/FART). The two projects solve a similar problem but started from different places. The FART column was taken from its README, guides and source code on 2026-12-24 (commit `9f94fd0`) and may be out of date.

| | This project | FART |
|---|---|---|
| State | stopped; the two-way link was tested over cables and in simulation only | active, with releases, installers and a 162 km field test |
| Purpose | message and file transfer for applications; interfaces for native clients, KISS and ARDOP | an IP network: each station is a Linux network interface, so `ping` and `ssh` just work |
| Network | links between pairs of stations, listen-before-talk | several stations on one channel, peer mode and hotspot mode |
| Band | 2 m first, 70 cm planned | 70 cm |
| Bandwidth | about 34 kHz, with slower rates of about 17 and 8.5 kHz | 25, 110 and 350 kHz classes |
| Modulation | QPSK to 64-QAM | GMSK and QPSK to 256-QAM |
| Error correction | convolutional code (K = 7) with Viterbi decoder | 5G LDPC code, plus HARQ: a damaged burst is combined with its repetition |
| Long transfers | one burst of up to 8000 bytes, checked in blocks of about 500 bytes; only lost blocks are repeated | up to 16 frames and 250 ms per burst with a block acknowledgement |
| Mixed rates | the header is always sent at the slowest rate, so every station can read it, whatever the payload uses | stations hear each other within one group of profiles |
| Identification | callsign in clear in the header of every burst | callsign in HELLO frames at start-up and every 10 s |
| Goodput | up to 89 kbit/s in 34 kHz (**simulated**, 64-QAM, 1 MB file) | 60 kbit/s with 64-QAM and 88 kbit/s with 256-QAM in the 25 kHz class, up to 400 kbit/s in 110 kHz (**measured** over a cable) |
| Implementation | Python reference plus a C++ port | C11 |

**What to take from which project:** the goodput figures come from different methods, so do not compare them to the last digit; per hertz the two are in the same range. FART is ahead in the things that make a usable network: channel access for many stations, stronger error correction, IP and easy installation. What this repository adds is mostly around the modem: laboratory measurements of the SX1255 and other hardware, drive tests on 2 m, the handling of ignition noise, channel simulations, and the C++ rules. Both projects use the SX1255 transceiver on a Raspberry Pi, so the measurements may help there too. Our board is a different one with a small amplifier, so its power levels do not apply directly to the M17 HAT.

## Where to find things

| Folder | Content |
|---|---|
| [`docs/`](docs/INDEX.md) | design study, specifications, decision records (`docs/decisions/`), hardware notes, test results |
| `modem/`, `sounder/` | modem core in Python: coding, frame format, transmitter, receiver |
| `tnc/` | link layer and application interfaces |
| `cpp/` | C++ port ([`cpp/README.md`](cpp/README.md)) |
| `sim/` | channel models and simulations |
| `analysis/`, `bench/` | evaluation of recordings, laboratory measurements and their results |
| `apps/filexfer/` | file transfer demo |
| `image/`, `tools/` | system configuration of the test boards, helper scripts |
| `tasks/`, `ROADMAP.md`, `CLAUDE.md` | the working documents of the development |

Good starting points: the [design study](docs/design-study/packet_modem_design_study.pdf), the frame format in [`docs/frame-v1.md`](docs/frame-v1.md), the link layer in [`docs/tnc-design.md`](docs/tnc-design.md) and the comparison with VARA FM in [`docs/competition-vara-fm.md`](docs/competition-vara-fm.md).

## About this repository

- Most of the code and documentation was written with the help of AI (Claude), directed and reviewed by the authors.
- This is a cleaned snapshot without the development history. The positions, distances and place names of the field tests were removed for privacy, together with some plots, so a few documents mention files that are not here and a few analysis scripts cannot be re-run. The test sites are called Site A to Site G.

## Licence

Software: GNU GPL v3 or later ([`LICENSE`](LICENSE)), copyright Tobias Ecker and Matthias Preymann. Third-party code and its notices: [`THIRD_PARTY.md`](THIRD_PARTY.md). Details: [`docs/licensing.md`](docs/licensing.md).
