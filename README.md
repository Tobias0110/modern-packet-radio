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
