#set document(title: "Software-Defined Narrowband Packet Radio Modem for 2 m and 70 cm", author: "Design study")
#set page(paper: "a4", margin: (x: 2.2cm, y: 2.4cm), numbering: "1",
  header: context { if counter(page).get().first() > 1 [ #set text(8pt, fill: gray); Packet radio modem design study #h(1fr) 12 October 2026 ] })
#set text(font: "New Computer Modern", size: 10.5pt, lang: "en")
#set par(justify: true, leading: 0.62em)
#set heading(numbering: "1.1")
#show heading.where(level: 1): it => { v(0.8em); text(15pt, weight: "bold", it); v(0.3em) }
#show heading.where(level: 2): it => { v(0.5em); text(12pt, weight: "bold", it); v(0.15em) }
#show figure.caption: set text(9pt)
#show table: set text(size: 8.8pt)
#let tbl(..args) = block(breakable: false, width: 100%, table(stroke: 0.4pt + luma(120), inset: 4.5pt, fill: (x, y) => if y == 0 { luma(225) } else { none }, ..args))
#let note(body) = block(fill: rgb("#eef3f8"), stroke: (left: 2.5pt + rgb("#1f6fb2")), inset: 9pt, width: 100%, body)
#let warn(body) = block(fill: rgb("#fbf1e4"), stroke: (left: 2.5pt + rgb("#c77d1a")), inset: 9pt, width: 100%, body)

#align(center)[
  #v(2.2cm)
  #text(22pt, weight: "bold")[Software-Defined Narrowband\ Packet Radio Modem]
  #v(0.4em)
  #text(14pt)[for 2 m and 70 cm with AGW interface]
  #v(0.8em)
  #text(12pt)[Design study: market survey, channel analysis, simulation results\ and architecture decisions]
  #v(1.2cm)
  #text(10pt, fill: gray)[Status: 12 October 2026 #sym.dot.c Working document, estimates are marked as such]
]
#v(1.2cm)
#note[
*How to read this document.* It records the complete line of reasoning of the study so far, including dead ends and corrections. Statements fall into three classes: *facts* taken from datasheets or web sources (referenced as [S1], [S2], …), *derived values* that I computed from those facts (the derivation is stated), and *estimates or simulation results* (marked as such, with assumptions listed in the appendix). Anything not verified is labelled "unverified".
]
#pagebreak()
#outline(depth: 2, indent: 1em)
#pagebreak()

= Executive summary

*Goal.* A modern packet radio modem that exceeds the speed of audio-connected TNCs, offers an AGW (AGWPE) interface so existing AX.25 applications keep working, and operates on 2 m (40 kHz bandwidth allowed in Austria) and 70 cm (1 MHz allowed), with up to 25 W RF output. Firmware and over-the-air tests come first, RF power design later.

*Where the study stands.*
- *Chosen modulation family: QAM*, single carrier with root-raised-cosine pulse shaping, pilot symbols always present, and automatic modulation and coding selection (4-QAM up to 64-QAM). FSK and OFDM are dropped for now. OFDM does not fit the 40 kHz limit with any available chip, and in a 34 kHz channel it offers no decisive gain over single-carrier QAM once PA peak power is the limit.
- *Architecture direction: pure software SDR* for the modem (chip modems with fixed function images were studied in detail but set aside for now).
- *Rate adaptation* uses a fixed *base mode* for all broadcast and control traffic and an *announce #sym.arrow.r data #sym.arrow.r ACK* sequence for adaptive unicast bursts. Stations always return to the base mode after each burst. Two simultaneous demodulators were considered and found unnecessary.
- *AX.25/AGW compatibility* is kept by placing rate adaptation in a thin MAC below AX.25. AGW clients see a normal link.

*Key quantitative findings (simulation, estimates).*
- In a 34 kHz channel, QAM reaches roughly *55--75 kbps net* at 25--30 dB peak-power SNR in an alpine multipath channel (σ = 5.7 µs), against about *23 kbps* for a 2GFSK chip modem. Below ≈ 12 dB peak SNR the two are comparable.
- Symbol times on 2 m (≈ 35 µs) are long compared with alpine echoes, so ISI there is manageable with a short trained equalizer. On 70 cm at several hundred kbaud, uncoded FSK fails in a large fraction of alpine channels.
- Pilot symbols (or equivalent tracking) are required by every *coherent* mode when a station moves. A preamble-only reference gives a channel-estimation SINR ceiling of only 5 dB at 100 km/h on 2 m for a 16 ms packet; one pilot per 72 symbols gives about 52 dB.
- The CMX7364 datasheet provides measured QAM thresholds, peak-to-mean ratios (5.2--7.3 dB) and pilot overhead (≈ 11%) that were used to calibrate the final simulations.

*Open points.* Multipath performance of any specific equalizer implementation, the SDR hardware choice, PA linearization, and regulatory details (occupied bandwidth measurement, identification) are still open (section 10).

= Project goals and constraints

#tbl(columns: (auto, 1fr),
  [*Item*], [*Requirement / constraint*],
  [Interface], [AGW-compatible TCP interface like Direwolf (AGWPE protocol), so applications written for AX.25 packet radio work unchanged.],
  [Bands], [2 m and 70 cm amateur bands. In Austria (as stated by the project owner): 40 kHz maximum bandwidth on 2 m, 1 MHz on 70 cm.],
  [Power], [Up to 25 W RF output. Both constant-envelope and linear (QAM/OFDM) operation have to be considered.],
  [Platform], [Initially evaluation boards plus an ESP32 for firmware development; RF power amplifier and frequency converter design only after firmware runs and first over-the-air tests are done.],
  [Speed], [As high as possible within the allowed bandwidth, with robustness to multipath (alpine valleys as worst case).],
  [Regulatory], [No encryption of payload (do not use hardware AES for obscuring content) and station identification as required by the licence conditions.],
)

= Market survey and candidate technologies

== TI CC1407P

The CC1407P is a very new TI sub-GHz transceiver. The datasheet [S1] is marked advance information (September 2026), so specifications can still change. Facts used in this study:
- *Modulations:* SUN OFDM, OFDM-LR, SUN FSK, O-QPSK, 2/4-(G)FSK, (G)MSK, OOK. Maximum data rates 1 Mbps (2FSK), 1.2 Mbps (4FSK), 2.4 Mbps (OFDM).
- *TX power:* up to +22 dBm for FSK/O-QPSK, but only up to +16 dBm for SUN OFDM.
- *Frequency coverage:* divider 12 covers 391--479 MHz (70 cm is covered), divider 40 covers 118--144 MHz and divider 32 covers 147--179 MHz. *The 2 m amateur band (144--146 MHz) falls in the gap* and would need a converter.
- *Host interface:* one SPI port up to 12 MHz, 8 GPIOs, RF front-end control outputs. TI's TRX host driver is designed to be portable [S2], so an ESP32 port is plausible.
- *OFDM Option 2:* 570 kHz RX bandwidth, 50--1200 kbps, sensitivity -111 dBm (50 kbps) to -97 dBm (1200 kbps). OFDM-LR modes reach -120 dBm at 8.3 kbps and -129 dBm at 0.7 kbps.
- *Caveats:* all RX/TX characterisation is at 782--957 MHz, so no 430 MHz performance is published. Evaluation BoosterPacks (BP-CC1407P-8-FE ETSI, -9-FE FCC/ARIB) are limited prototype quantities and were out of stock on TI.com [S3]; they are matched for 868/915 MHz.

== Renesas R9A06G062GNP (datasheet supplied by the project owner)

The datasheet was read completely to check for narrower OFDM modes. *It has none.* It supports IEEE 802.15.4g-type OFDM Options 1--4 with channel widths of 1200, 800, 400 and 200 kHz (Option 4: 12.5--300 kbps). The NEWMODE registers only switch quickly between these four options. It is specified for 863--928 MHz only (so both 2 m and 70 cm would need conversion), TX power is +11 dBm in OFDM and +15 dBm in FSK, and it includes hardware MAC support (CSMA-CA, auto-ACK, antenna diversity). Option 4 sensitivities: MCS0 -119, MCS1 -118, MCS2 -112, MCS3 -111, MCS4 -109, MCS5 -106, MCS6 -103 dBm.

*Derived values* (from rate arithmetic with a 120 µs OFDM symbol, i.e. 96 µs useful plus 24 µs cyclic prefix, which is inferred and not stated verbatim): tone spacing 10.4 kHz and occupied bandwidth ≈ 1083 kHz (Option 1, 104 tones), 542 kHz (Option 2), 271 kHz (Option 3) and ≈ *146 kHz (Option 4, 14 tones)*. The narrowest OFDM mode therefore occupies about 3.7 times the 2 m limit. The CC1407P offers the same four options (plus OFDM-LR), so neither chip can run OFDM within 40 kHz.

== Silicon Labs Si4463

The Si446x family covers 142--175 MHz (so *2 m directly, no converter*) and 420--525 MHz [S4], with up to +20 dBm, up to 1 Mbps and 4GFSK/GFSK/GMSK/OOK. No OFDM. It is a mature, inexpensive part and is the basis of NPR70.

== Existing projects

#tbl(columns: (auto, 1fr),
  [*Project*], [*Findings*],
  [NPR70 (F4HDK) [S5]], [Closest relative: Si4463 plus STM32, boosted by a 20 W DMR amplifier; up to ≈ 500 kbps on 70 cm; open design. Carries bidirectional IP, not AX.25. Reports (hearsay from the project owner, unverified) mention poor throughput at long distance despite good signal strength. A plausible explanation is multipath ISI at ≈ 2 µs symbols (section 4).],
  [LoRa KISS TNCs [S6]], [esp32_loraprs and MeshTNC show the ESP32-plus-transceiver-plus-KISS architecture works, but at LoRa rates and without AGW.],
  [tncd [S7]], [Bridges AGWPE clients to KISS TNCs and implements the AX.25 connected-mode state machine that a KISS TNC lacks. Shows what an AGW-speaking firmware has to implement itself.],
  [Direwolf], [Reference software TNC with AGW server and AX.25 link layer (from general knowledge, not re-verified here).],
  [VARA / VARA FM [S8--S12]], [Proprietary OFDM-style audio modem. See below.],
)

No product was found that combines AGW, modern modulation and a 25 W stage. M17/MMDVM-style projects and WiFi-based HAMNET/AREDN were not surveyed.

== VARA and VARA FM

VARA is closed source, so only secondary information is available [S8--S12]. It uses up to 52 QAM subcarriers with several layers of FEC; VARA HF has about 17 adaptive speed levels with a fixed symbol rate per carrier. VARA FM Narrow has 11 speed levels up to about 12.75 kbps (normal mic/speaker audio path); VARA FM Wide has 13 levels up to about 25.2 kbps and needs the radio's 9600-baud data port with its flatter response. A user reported reaching the top Wide level over an 18 km line-of-sight link, and the top speeds need high SNR. VARA FM is not CSMA and effectively holds the channel until a session ends; version 4.01 added up to two digipeaters.

*Lessons.* (1) About 1 bit/s/Hz net in a 25 kHz FM channel is the benchmark to beat; the achievable gain over 9600-baud FSK (≈ 0.4 bit/s/Hz) is real, but a software modem with a direct I/Q path is not a leap beyond VARA's efficiency. (2) A ladder of 11--13 speed levels is proven practice. (3) Running OFDM through an FM audio path forces the audio peaks below the deviation limit, reducing average deviation and SNR by the peak-to-average ratio (8--12 dB before peak reduction). This is a physical argument; VARA's internal handling is not documented. (4) A CSMA-capable modem is an advantage on shared packet channels.

== G3-PLC and PRIME power-line modems

G3-PLC CENELEC-B occupies 98.4375--121.875 kHz with 16 carriers at 1.5625 kHz spacing, which would fit 2 m [S13]. G3 uses differential modulation (the previous symbol's carrier phase is the reference), DBPSK/DQPSK with Reed-Solomon coding; CENELEC-A (36 carriers) reaches up to 33.4 kbps [S14]. Scaling by carrier count gives *≈ 15 kbps* for CENELEC-B (about 0.6 bit/s/Hz), no better than 2GFSK. PRIME has higher efficiency: 97 subcarriers with 2240 µs symbols and 192 µs cyclic prefix [S15] in 42--89 kHz [S16]; by my arithmetic about 128 kbps uncoded D8PSK or 64 kbps coded in ≈ 47 kHz, which exceeds the 40 kHz limit. Programmable chips exist (Microchip PL360/PL460, host loads firmware [S17]), but whether the PHY numerology can be changed is unclear.

*Practical obstacles (estimates):* the PLC output is a real baseband signal around 110 kHz, so a two-step single-sideband up-conversion with a crystal filter would be needed, and differential detection across time needs the carrier frequency within about 60 Hz (≈ 0.4 ppm at 145 MHz) because there is no carrier recovery on a power line. Conclusion: no speed gain over FSK, hence rejected except possibly as an ultra-robust slow mode.

== CML CMX7364 (datasheet supplied by the project owner)

The CMX7364 (datasheet D/7364 January 2025, provisional) is a half-duplex modem with three function images: FI-1 (GMSK/GFSK up to 40 kbps), FI-2 (2/4/8/16-FSK, up to 20 ksym/s in 50 kHz) and FI-4 (4/16/32/64-QAM up to 40 ksym/s in 50 kHz, "typically 96 kbps in 25 kHz, 192 kbps in 50 kHz" in raw mode). It uses I/Q analog interfaces to zero-IF radios; the reference design pairs it with the CMX992 receiver and the CMX998 Cartesian-feedback-loop transmitter. The CMX998 covers 30 MHz--1 GHz [S18] and the CMX992 evaluation kit 100 MHz--1 GHz [S19], so *both amateur bands are covered without a frequency converter*. Relevant features: adaptive coded modulation with over-the-air commands, quick modulation change for the next burst, synchronised EVM/RSSI reporting, 12 predefined FEC block types (15--416 bytes), carrier sense, a PA-ramp RAMDAC and an SPI-like host interface. Measured data from the datasheet are summarised in section 6.4. Because the function images (FSK vs QAM) are loaded at initialisation, a chip-based design is effectively limited to one modulation family. The datasheet gives no delay-spread specification for QAM.

= Multipath and ISI background

== Origin

Reflections from hills, buildings and mountain faces create delayed copies of the signal. Each echo's delay is its extra path length divided by the speed of light: *300 m extra path adds 1 µs*. Echoes from discrete large reflectors cause intersymbol interference (ISI). The ground reflection on a long link arrives only nanoseconds late and causes deep but flat fades, not ISI. A link can therefore show strong RSSI and a high error rate at the same time, because RSSI measures total power while ISI depends on how the echoes align with the symbol timing.

== Delay spread versus symbol time

Rule of thumb for receivers without equalizer: keep the RMS delay spread σ below about 10% of the symbol time, i.e. maximum baud rate ≈ 1/(10σ). Typical order-of-magnitude values: rural flat < 0.2 µs, suburban 0.3--1 µs, urban 1--3 µs, hilly 3--7 µs, alpine valleys 10 µs or more.

#tbl(columns: (auto, auto, 1fr),
  [*σ*], [*Max baud, no equalizer*], [*Comment*],
  [0.2 µs], [≈ 500 kbaud], [NPR70-like rates only work on clean line-of-sight links],
  [1 µs], [≈ 100 kbaud], [],
  [3 µs], [≈ 33 kbaud], [2m at ≈ 30 kbaud is at the limit],
  [10 µs], [≈ 10 kbaud], [alpine valleys: DMR (4.8 kbaud, 208 µs symbols) is comfortable],
)

DMR's range comes from its low rate and strong FEC, not from special multipath handling. The coherence bandwidth is roughly 1/(5σ): ≈ 200 kHz for σ = 1 µs and ≈ 40 kHz for σ = 5 µs. A 40 kHz channel therefore sees mostly flat fading in typical terrain, whereas a 500 kHz--1 MHz channel is frequency selective.

*Range.* The link budget is rarely the limit: with 44 dBm TX, 10 dBi antennas at both ends and sensitivity around -108 dBm, 100 km of free-space loss at 145 MHz (≈ 116 dB) leaves large margin. Terrain and the radio horizon (≈ 4.1(√h₁ + √h₂) km, heights in metres) dominate: about 45 km for two 30 m stations, 100 km or more from elevated alpine sites.

== Countermeasures for FSK

+ Low baud rate relative to the delay spread (DMR/9k6 approach).
+ Directional antennas, height, polarisation, antenna diversity.
+ Equalization (below), needing access to demodulator I/Q samples. Chip FSK modems demodulate internally and expose none.
+ FEC with interleaving, short frames, ARQ for fades (does not fix systematic ISI floors).
+ Rate adaptation driven by measured packet error rate, not RSSI.
+ Spread spectrum (e.g. CC1407P OFDM-LR/DSSS) as robust but slow fallback.

== Viterbi (MLSE) equalizer and training

With echoes spanning L symbols, the received sample is r[k] = Σ hᵢ·s[k−i] + noise. The receiver estimates the channel h from a known training sequence, builds a trellis whose states are the last L symbols (2#super[L] states for binary symbols), scores hypothesised sequences by squared error against the expected samples and runs the Viterbi algorithm. The equalizer does not cancel echoes but recombines their energy, so a resolvable multipath channel can perform better than a flat one.

GSM (from general knowledge) uses GMSK at 270 kbaud (3.7 µs symbols) with 26 training bits in the middle of a 148-bit burst, estimating about five taps, which covers echoes of about 16 µs. Training also provides timing synchronisation. Trellis cost grows exponentially: at 2 µs symbols a 10 µs echo needs 32 states, 20 µs needs 1024, 30 µs needs 32768, and 4-ary modulations are worse. Practical systems then use decision-feedback or frequency-domain equalization. *Mobile stations:* coherence time ≈ 0.423/f#sub[D]: ≈ 31 ms on 2 m and ≈ 10 ms on 70 cm at 100 km/h, so packets longer than that need mid-packet training or continuous tracking.

== Why OFDM is used on wide channels

OFDM splits a wide channel into many slow subcarriers; with a cyclic prefix longer than the echoes, ISI disappears. DVB-T and FreeDV do this. Costs: high peak-to-average ratio (linear PA with back-off), sensitivity to frequency offset (TCXO needed), synchronisation effort, and roughly 10--25% overhead for prefix and pilots. On a narrow 2 m channel the symbols of a single carrier are already long, so the multipath advantage of OFDM largely vanishes.

= Mode analysis per band

This section records the mode estimates made before the final decision for QAM. They remain useful as reference for the FSK and OFDM alternatives that were evaluated.

== 2 m with FSK (Si4463-class chip)

Occupied bandwidth of 2GFSK (h ≈ 0.5, BT ≈ 0.5) is about 1.0--1.2 times the baud rate (99% power); a stricter mask-based judgement allows only 19--25 kbaud in 40 kHz. All sensitivity values below are estimates (thermal noise, 7 dB noise figure, required Eb/N0) with an uncertainty of about ±3 dB, and the later datasheet comparison suggests they are somewhat pessimistic. Net rates assume about 65% efficiency after preamble, header, CRC, CSMA and ACK.

#tbl(columns: (1.5fr, auto, auto, auto, auto, 1.3fr),
  [*Mode*], [*Raw*], [*Est. net*], [*Occupied BW*], [*Sensitivity (est.)*], [*Use*],
  [2GFSK 36 kbaud], [36 kbps], [≈ 23 kbps], [≈ 40 kHz], [≈ -105 dBm], [quiet fixed sites],
  [2GFSK 28.8 kbaud], [28.8 kbps], [≈ 19 kbps], [≈ 33 kHz], [≈ -106 dBm], [best general fast mode],
  [2GFSK 19.2 kbaud], [19.2 kbps], [≈ 12 kbps], [≈ 22 kHz], [≈ -108 dBm], [moderate multipath],
  [2GFSK 9.6 kbaud], [9.6 kbps], [≈ 6 kbps], [≈ 12 kHz], [≈ -111 dBm], [rough terrain],
  [2GFSK 4.8 kbaud + FEC 1/2], [4.8 kbps], [≈ 2.2 kbps], [≈ 7 kHz], [≈ -115 dBm], [universal fallback],
)
The Si4463 has no hardware FEC as far as known, so FEC would run on the host (FX.25-style Reed-Solomon or a convolutional code). 4GFSK could reach about 40 kbps but with lower link margin. FSK with an MLSE equalizer on 2 m (GMSK, about 1.3 bit/s/Hz) would give about 50 kbps but needs an SDR front end, and the equalizer would have little to correct at these symbol lengths.

== 2 m with OFDM: what could be gained

No chip fits (section 3.2). For a hypothetical software OFDM with the Option-4 numerology squeezed into 34 kHz (rates scaled by 0.233, sensitivity improved by 6.3 dB from the narrower noise bandwidth, derived from the Renesas Option-4 sensitivities):

#tbl(columns: (auto, auto, auto, auto),
  [*MCS*], [*Raw rate*], [*Option-4 sensitivity*], [*Scaled to 34 kHz*],
  [0 BPSK 1/2, 4× rep.], [≈ 2.9 kbps], [-119 dBm], [≈ -125 dBm],
  [2 QPSK 1/2, 2× rep.], [≈ 11.7 kbps], [-112 dBm], [≈ -118 dBm],
  [3 QPSK 1/2], [≈ 23 kbps], [-111 dBm], [≈ -117 dBm],
  [4 QPSK 3/4], [≈ 35 kbps], [-109 dBm], [≈ -115 dBm],
  [5 16-QAM 1/2], [≈ 47 kbps], [-106 dBm], [≈ -112 dBm],
  [6 16-QAM 3/4], [≈ 70 kbps], [-103 dBm], [≈ -109 dBm],
)
Against FSK in the same 40 kHz this is about 2 times the peak rate (70 vs 29--36 kbps raw), with soft-decision coding built in. The gain comes from spectral efficiency (about 2 bit/s/Hz versus 0.8) and coding, not from multipath robustness. The linear PA needed for OFDM (peak-to-average ratio 8--10 dB) turns a 25 W PEP amplifier into a few watts of average power, which eats part of the advantage: at equal link budget the realistic advantage is 1.5--2 times. Single-carrier QAM reaches the same spectral efficiency at lower peak-to-average ratio, which is why it was preferred (section 7).

== 70 cm

With 1 MHz, OFDM Option 1 (≈ 1085 kHz) does not fit; Option 2 (≈ 542 kHz occupied, 570 kHz RX bandwidth) does. Net values assume 65% efficiency; derived sensitivities add 3 dB to the datasheet's Option 3 table and agree with both Option 2 endpoints.

#tbl(columns: (auto, auto, auto, auto),
  [*Mode*], [*Raw*], [*Est. net*], [*Sensitivity*],
  [OFDM Opt. 2 MCS6], [1200 kbps], [≈ 780 kbps], [-97 dBm (datasheet)],
  [OFDM Opt. 2 MCS5], [800 kbps], [≈ 520 kbps], [≈ -102 dBm],
  [OFDM Opt. 2 MCS4], [600 kbps], [≈ 390 kbps], [≈ -104 dBm],
  [OFDM Opt. 2 MCS3], [400 kbps], [≈ 260 kbps], [≈ -107 dBm],
  [OFDM Opt. 2 MCS2], [200 kbps], [≈ 130 kbps], [≈ -108 dBm],
  [OFDM Opt. 2 MCS1], [100 kbps], [≈ 65 kbps], [≈ -111 dBm],
  [OFDM Opt. 2 MCS0], [50 kbps], [≈ 32 kbps], [-111 dBm (datasheet)],
  [Si4463 2GFSK ≈ 600 kbaud], [600 kbps], [≈ 390 kbps], [≈ -92 dBm (est.), poor multipath tolerance],
  [CC1407P 2GFSK 300 kbps], [300 kbps], [≈ 195 kbps], [-104 dBm (datasheet, 339 kHz RX BW)],
  [FSK + MLSE, SDR ≈ 1 Mbaud], [≈ 1.0--1.3 Mbps], [≈ 0.7--0.9 Mbps], [≈ -92 dBm (est.); trellis 16 to 1000+ states],
)
An equalizer-based FSK design could match OFDM's peak rate in benign terrain only; in alpine valleys echoes of 20 symbols or more make the trellis impractical. For 70 cm OFDM Option 2 therefore remains the natural candidate when high speed on that band is wanted later; it is outside the current QAM-only scope.

== Universal (alpine-capable) modes

#tbl(columns: (auto, 1.6fr, auto, auto, 1.4fr),
  [*Band*], [*Mode*], [*Raw*], [*Est. net*], [*Why it survives*],
  [2 m], [2GFSK 4.8 kbaud + FEC + interleaving], [4.8 kbps], [≈ 2.2 kbps], [208 µs symbols, far longer than echoes],
  [2 m], [2GFSK 9.6 kbaud], [9.6 kbps], [≈ 6 kbps], [104 µs symbols],
  [70 cm], [OFDM Option 2 MCS1], [100 kbps], [≈ 65 kbps], [24 µs cyclic prefix (inferred)],
  [70 cm], [OFDM-LR Option 2 (DSSS)], [0.7--8.3 kbps], [≈ 2--5 kbps], [spreading plus FEC, -120 to -129 dBm],
)

= Simulation study

== Method and scenarios

All numbers in this section come from Monte Carlo simulations written in Python (NumPy). Two channel scenarios represent alpine valleys:

#tbl(columns: (auto, 1.6fr, auto),
  [*Scenario*], [*Taps (delay at relative power)*], [*RMS delay spread*],
  [ALPINE (reference)], [0 µs at 0 dB, 8 µs at -6 dB, 20 µs at -10 dB], [5.7 µs],
  [STRESS], [0 µs at 0 dB, 12 µs at -4 dB, 30 µs at -7 dB, 60 µs at -12 dB], [14.2 µs],
)
#figure(image("fig_pdp.png", width: 88%), caption: [Power delay profiles of the two alpine scenarios compared with the symbol time of the 2 m QAM link (≈ 35 µs).])

Each tap is an independent Rayleigh fading coefficient (block fading, constant during a packet); fractional delays are applied exactly in the frequency domain. 100 channel realizations are drawn per scenario and the same realizations are used for every candidate. Throughput is the *net rate* under *ideal per-packet rate adaptation* (the best mode that works for each realization), with a common 25% MAC overhead. The x-axis is the *peak-power SNR* in a 34 kHz reference bandwidth, because the 25 W limit applies to peak power; each modulation therefore operates at an average power reduced by its own peak-to-average ratio (PAPR): 0 dB for FSK, mode-dependent for QAM, 8.5 dB for OFDM. Full parameters are in appendix A.

== First pass: single-carrier QAM through multipath

Test: 16-QAM, 27 ksym/s, RRC roll-off 0.25, 25 dB Es/N0, 15-tap fractionally spaced linear equalizer trained by least squares on a long (3000-symbol) training sequence. Measured SINR at the decision point (dB):

#tbl(columns: (2fr, auto, auto),
  [*Channel*], [*No equalizer*], [*With equalizer*],
  [Flat (reference)], [25], [25],
  [Echo 1 µs at -6 dB], [28], [28],
  [Echo 5 µs at -6 dB], [22], [28],
  [Echo 10 µs at -3 dB], [26], [29],
  [Echo 20 µs at -6 dB], [18], [27],
  [Alpine 3-ray (0/8/20 µs; 0/-6/-10 dB)], [22], [29],
  [Echo 30 µs at -1 dB (null inside the band)], [10], [26],
  [Echo 40 µs at -1 dB], [4], [19--20],
  [Echo 60 µs at -3 dB], [2.5], [15 (15 taps), 19 (31 taps)],
)
Noise-free, the no-equalizer SIR is about 35 dB for a 1 µs echo, 28 dB at 3 µs, 23 dB at 5 µs and 18 dB at 20 µs. Approximate SINR needed at 1e-3 error rate: 10 dB (QPSK), 17 dB (16-QAM), 23 dB (64-QAM) uncoded; about 4 dB less with rate-3/4 coding. *Conclusions:* without equalizer, QPSK survives 20 µs echoes, 16-QAM has 1--5 dB margin and 64-QAM fails beyond ≈ 5 µs echoes. With a short trained equalizer all profiles up to 20 µs come out at 25--29 dB, i.e. no loss relative to flat. Near-equal echoes of 30 µs or more (9 km extra path) put a spectral null in the band and require decision-feedback/MLSE, more taps, or a lower constellation. The echo is only about half a symbol at 35 µs symbol time, so the equalizer needs to span just 1--2 symbols.

== Architecture comparison, first version

Before the datasheet data were available, the comparison used assumed thresholds and PAPR values (FSK 0 dB, QAM 4.5 dB, OFDM 8 dB). Results at 20 / 30 dB peak SNR in ALPINE: FSK 21.7 / 23.2 kbps, QAM without equalizer 30.9 / 42.8, QAM with equalizer 40.6 / 78.6, OFDM 33.0 / 77.5; in STRESS at 30 dB: 19.6, 22.1, 70.0 and 77.4 kbps. The qualitative conclusions were the same as in the calibrated version below, which supersedes these numbers.

== Calibration with CMX7364 datasheet data and final comparison <sec-calib>

The CMX7364 FI-4 datasheet provides real measurements for QAM at 18 ksym/s, α = 0.2, AWGN, with equalizer on. Thresholds were read from the graphs (±1 dB; the graph readings appear about 1 dB optimistic against the datasheet's text, e.g. 4-QAM block type 6: text ≈ 7 dB, graph 5.8 dB, so the simulation adds a 1 dB margin):

#tbl(columns: (1.4fr, auto, auto, auto),
  [*Mode (datasheet block types)*], [*Code rate*], [*SNR for 20% PER, 182-byte packets*], [*PAPR (α = 0.2)*],
  [4-QAM, strong code], [≈ 0.52], [≈ 3.5 dB], [5.2 dB],
  [4-QAM], [0.75], [≈ 8.8 dB], [5.2 dB],
  [16-QAM, strong code], [≈ 0.52], [≈ 11.0 dB], [6.8 dB],
  [16-QAM], [0.75], [≈ 13.3 dB], [6.8 dB],
  [32-QAM], [0.80], [≈ 15.7 dB], [7.3 dB],
  [64-QAM], [0.83], [≈ 21.2 dB], [7.3 dB],
)
Further datasheet facts: PAPR at α = 0.35 is 3.8 / 5.8 / 6.4 / 6.3 dB for 4/16/32/64-QAM; about 11% of symbols are used internally for channel estimation (32 kbps raw versus 36 kbps over-air in 4-QAM at 18 ksym/s); raw 64-QAM carries 96 kbps in a 25 kHz channel (18 ksym/s). In the simulation the QAM link runs at 28.3 ksym/s (α = 0.2, 34 kHz occupied), with fallback symbol rates of 14.15 and 7.08 ksym/s, 8/9 pilot efficiency, a 15-tap equalizer trained on 64 symbols, and the thresholds above. OFDM is modelled as 27 tones (1.25 kHz spacing, 50 µs prefix) with the same mode ladder plus repetition modes. FSK uses 4.8--36 kbaud 2GFSK with Reed-Solomon hard-decision coding.

*Net throughput in kbps (ALPINE channel):*
#tbl(columns: (auto, auto, auto, auto, auto, 1.8fr),
  [*Peak SNR*], [*FSK*], [*QAM + EQ*], [*QAM no EQ*], [*OFDM*], [*Outage fraction (FSK / QAM+EQ / QAM no EQ / OFDM)*],
  [10 dB], [9.3], [10.7], [7.6], [6.6], [0.10 / 0.16 / 0.63 / 0.36],
  [15 dB], [17.0], [20.3], [17.6], [16.6], [0.04 / 0.05 / 0.26 / 0.04],
  [20 dB], [21.7], [35.5], [27.4], [32.0], [0.02 / 0.02 / 0.12 / 0.00],
  [25 dB], [22.8], [55.7], [37.4], [56.7], [0.00 / 0.00 / 0.11 / 0.00],
  [30 dB], [23.2], [74.6], [44.2], [83.8], [0.00 / 0.00 / 0.09 / 0.00],
  [35 dB], [23.5], [87.2], [48.4], [100.3], [0.00 / 0.00 / 0.09 / 0.00],
)
#figure(image("fig_tp_alpine.png", width: 76%), caption: [ALPINE channel: net throughput versus peak-power SNR in 34 kHz.])

*STRESS channel:*
#tbl(columns: (auto, auto, auto, auto, auto, 1.8fr),
  [*Peak SNR*], [*FSK*], [*QAM + EQ*], [*QAM no EQ*], [*OFDM*], [*Outage fraction (FSK / QAM+EQ / QAM no EQ / OFDM)*],
  [10 dB], [7.3], [10.0], [5.5], [6.7], [0.17 / 0.18 / 0.73 / 0.32],
  [15 dB], [13.2], [18.7], [11.1], [17.0], [0.07 / 0.09 / 0.48 / 0.05],
  [20 dB], [17.3], [32.0], [16.9], [30.8], [0.02 / 0.01 / 0.33 / 0.00],
  [25 dB], [19.1], [51.1], [19.4], [56.1], [0.01 / 0.00 / 0.32 / 0.00],
  [30 dB], [19.6], [67.9], [21.5], [82.9], [0.01 / 0.00 / 0.31 / 0.00],
  [35 dB], [19.9], [77.8], [21.6], [99.7], [0.00 / 0.00 / 0.31 / 0.00],
)
#figure(image("fig_tp_stress.png", width: 76%), caption: [STRESS channel: net throughput versus peak-power SNR in 34 kHz.])

*Interpretation.*
- FSK is almost insensitive to ISI on 2 m (it saturates at its top mode, about 23 kbps, and loses only about 15% in STRESS); its limit is the ceiling, not ISI.
- Single-carrier QAM without multipath equalization loses about half of its potential at high SNR in ALPINE and collapses to FSK-like rates in STRESS; with a short trained equalizer it recovers almost everything.
- OFDM is immune to ISI but pays 8.5 dB PAPR at peak-limited power: QAM with equalizer is as good or better below about 25 dB peak SNR and OFDM leads above 25--30 dB. The gap in PAPR between real QAM (6.8--7.3 dB) and OFDM is only about 1.5 dB.
- At 10 dB peak SNR constant-envelope FSK is competitive (9.3 against 10.7 kbps), because QAM loses 5--7 dB to PAPR. At equal *average* power OFDM would lead; the PA decides.
- Weak signals: much of FSK's deficit comes from coding (hard-decision Reed-Solomon assumed for a chip, soft-decision coding for the software modems).
- *If the equalizer of a given implementation does not handle multipath*, throughput in STRESS drops to FSK-like levels with about 30% of channels unusable. Verifying this is the key open item for any chip-based QAM modem.

== Mobility: pilots and Doppler <sec-pilots>

Flat Rayleigh fading with Doppler (sum of 32 sinusoids), 450-symbol packet (≈ 16 ms), linear interpolation between noise-free pilots; metric: ceiling SIR = E|h|² / E|h − ĥ|². Entries are dB.

#tbl(columns: (1.6fr, auto, auto, auto, auto, auto, auto),
  [*Scenario (Doppler)*], [*1/9*], [*1/18*], [*1/36*], [*1/72*], [*1/144*], [*preamble only*],
  [2 m, 36 km/h (5 Hz)], [105], [93], [81], [69], [57], [13],
  [2 m, 100 km/h (13.4 Hz)], [88], [76], [64], [52], [40], [5],
  [70 cm, 100 km/h (40 Hz)], [69], [57], [45], [33], [21], [-2],
  [70 cm, 250 km/h (100 Hz)], [53], [41], [29], [17], [7], [-2],
)
#figure(image("fig_pilots.png", width: 82%), caption: [Channel-estimation SIR ceiling versus pilot density. 64-QAM needs about 22 dB; training only at the start of a packet is insufficient for any moving station.])
Without tracking, the phase of a 13 Hz Doppler channel turns by about 77° during a 16 ms packet, far more than 16-QAM or 64-QAM tolerate. One pilot per 72 symbols (about 1.4% overhead) is sufficient at 100 km/h on 2 m; the CMX7364 uses 1 in 9 (about 11%). Fixed stations need almost no pilots, because moving scatterers give only 0.1--1 Hz. The simulation is simplified (flat fading, noise-free pilots).

== 70 cm slice: wide-channel ISI

Uncoded 2GFSK (h = 0.5, BT = 0.5, discriminator receiver) at 30 dB Eb/N0, 100 Rayleigh realizations; "usable" means BER below 1e-2.

#tbl(columns: (auto, auto, auto, auto, auto),
  [*Scenario*], [*Baud rate*], [*Symbol time*], [*Median BER*], [*Usable channels*],
  [ALPINE], [50 kbaud], [20 µs], [0], [92%],
  [ALPINE], [100 kbaud], [10 µs], [0], [71%],
  [ALPINE], [200 kbaud], [5 µs], [1.7e-4], [57%],
  [ALPINE], [300 kbaud], [3.3 µs], [0], [59%],
  [ALPINE], [600 kbaud], [1.7 µs], [3.4e-4], [59%],
  [STRESS], [50 kbaud], [20 µs], [3.4e-4], [55%],
  [STRESS], [100--600 kbaud], [1.7--10 µs], [0.13--0.16], [30--34%],
)
OFDM with Option-2-like timing (96 µs useful, 24 µs prefix, assumed) has no ISI at all in ALPINE; in STRESS the taps at 30 and 60 µs exceed the prefix and limit the SIR to 14.1 dB (20.5 dB with a 48 µs prefix). This confirms the NPR70 concern: FSK at hundreds of kbaud breaks in a large part of alpine channels, whereas OFDM (or a long-symbol design) holds up. Note that the FSK numbers are uncoded raw error rates.

== Limitations of the simulations

- Coded performance uses assumed or datasheet-derived SINR thresholds rather than simulated codes; real implementations shift curves by a few dB.
- Ideal rate adaptation per packet; no feedback delay or measurement error.
- Static (block-fading) channels in the throughput comparison; Doppler was only studied separately and in flat fading.
- Perfect synchronisation for the software modems (no timing/carrier recovery), frequency-domain OFDM modelling without clipping or carrier offset, and long-training effects partly neglected; a trained equalizer with only 64 symbols costs roughly 1 dB.
- The FSK receiver is a simple discriminator; better chip demodulators may do somewhat better.
- SNR is defined at transmit power, so echo-rich channels receive up to about 2 dB more energy in some profiles.

= Decision: single-carrier QAM with pilots

== Why QAM rather than FSK

The CMX7364 datasheet allows a like-for-like comparison of the two modulation families under identical conditions (SNR needed for a raw BER of 1e-3, read from the graphs, about ±1 dB):

#tbl(columns: (auto, auto, auto),
  [*Bits per symbol*], [*Multi-level FSK*], [*QAM*],
  [2], [4-FSK: ≈ 14.7 dB], [4-QAM: ≈ 10.7 dB],
  [4], [16-FSK: ≈ 28 dB], [16-QAM: ≈ 17.3 dB],
)
#figure(image("fig_fsk_qam.png", width: 66%), caption: [Raw SNR requirement for 1e-3 BER versus bits per symbol (CMX7364 datasheet graphs; 8-FSK ≈ 21.5 dB, 32-QAM ≈ 21.7 dB, 64-QAM ≈ 24 dB).])
In addition, the FSK function image carries only about half as many symbols per Hz (20 ksym/s in 50 kHz versus 40 ksym/s for QAM). Even after QAM's 5--7 dB peak-to-mean penalty, QAM wins at peak-limited power except at the very lowest rates, where 4-FSK and 4-QAM are about equal. The remaining advantages of FSK are a constant-envelope PA (efficient, no linearization loop) and tolerance of frequency offset. Together with the simulations in section 6 (QAM about 2.4 times faster than a 2GFSK chip modem from about 20 dB peak SNR upward), this led to the decision to implement QAM only for now. An FSK mode can be added later in a software modem if a constant-envelope option is wanted.

== Why not OFDM for now

- No available chip runs OFDM in 40 kHz (narrowest mode ≈ 146 kHz occupied).
- A software OFDM in 34 kHz would reach about the same spectral efficiency as single-carrier QAM, but with 1.5 dB higher PAPR and 10--25% overhead for prefix and pilots.
- Multipath benefit of OFDM is small on 2 m because single-carrier symbols are already long (35 µs) and a short equalizer suffices. It becomes decisive only for wide channels (70 cm, hundreds of kbaud), which are outside the current scope.
- The decision is explicitly "for now": OFDM on 70 cm (CC1407P Option 2) remains a candidate for a later high-speed 70 cm mode.

== Pilots in every coherent mode

Pilots (or other tracking) are needed by *every coherent mode*, not only OFDM, because the receiver compares each symbol against an absolute phase and amplitude reference that drifts with Doppler.

#tbl(columns: (1.5fr, 1fr, 2.4fr),
  [*Mode*], [*Pilots needed?*], [*Reason*],
  [FSK (non-coherent discriminator)], [No], [Measures frequency, not absolute phase; 13--40 Hz Doppler is negligible against kHz deviations.],
  [Differential PSK/QAM (π/4-DQPSK, G3-PLC, PRIME)], [No], [Reference is the previous symbol; phase change per symbol is only 0.17° (2 m) to 0.5° (70 cm) at 100 km/h. Costs about 2--3 dB sensitivity and efficiency at high order.],
  [Coherent QPSK / 16-QAM], [Yes (or decision-directed tracking)], [Needs a continuously updated reference.],
  [Coherent 32/64-QAM], [Yes], [Tolerance is tight; decision-directed loops lose lock in fades.],
  [Coherent OFDM], [Yes], [Pilot tones estimate the channel in every symbol.],
)
Decision-directed tracking can replace pilots for low orders, but Rayleigh fades cause amplitude nulls and phase jumps where decisions fail, so a sparse pilot grid is the robust choice. *Design rule adopted:* pilots are always included, at a fixed spacing, to keep the system simple (section 8). A software modem can use a density as low as 1 per 72 symbols for 2 m mobile use (1.4% overhead), versus 1 in 9 in the CMX7364.

== Consequence for the power amplifier

Real peak-to-mean ratios (α = 0.2): 5.2 dB for 4-QAM, 6.8 dB for 16-QAM and 7.3 dB for 32/64-QAM; α = 0.35 lowers them by about 1 dB but widens the occupied bandwidth by 12.5%. With 25 W PEP the average output is therefore about 4.6--5 W in the higher modes (derived: 25 W minus 7--7.3 dB). A linear PA with linearization (Cartesian feedback loop, predistortion, or additional back-off) is needed to meet the 40 kHz mask. An earlier assumption of 4.5 dB PAPR for QAM was too optimistic and was corrected.

= Adaptive modulation protocol and AX.25/AGW integration

== Problem

Classic packet radio and AX.25 do not support automatic modulation changes. All stations on a channel must be able to hear beacons, UI frames and connection requests, while a pair of stations with a good link should be able to use a faster mode.

== The two-demodulator proposal and its assessment

*Proposal (project owner).* Every station runs two demodulators: one on a fixed, never-changing mode for link control and all connectionless traffic, one on a negotiated high-speed mode. Two stations negotiate a faster mode and use the second demodulator for that traffic while the first keeps monitoring for control traffic.

*Assessment.* The goal is right (fixed base mode plus faster unicast mode). Simultaneous decoding is rarely useful because all stations share one half-duplex RF channel: a third-party transmission during a high-speed burst collides with it anyway, so the first demodulator has little to hear. The real requirement is that the receiver must know the format of the next burst. That can be solved with an announcement and a single demodulator. Two demodulators remain sensible in a software modem (they are just code) and in a two-frequency design (separate control and data channels) where simultaneity is real.

== Announce, data, ACK

+ All stations idle in the *base mode* (a robust QAM mode with fixed parameters), used for beacons, UI frames, connection requests, announcements and ACKs, and for any unknown peer.
+ The sender transmits a short *announce burst* in base mode naming the destination, the mode of the next burst and its length.
+ The receiver reconfigures once and receives the *data burst* in the chosen mode (several AX.25 frames can be aggregated).
+ After the burst, or after a timeout, every station returns to base mode. The receiver sends the *ACK* in base mode, including measured link quality (EVM/SNR).
+ The sender selects the mode of the next burst from the reported quality and the observed packet error rate. No negotiated session state exists, so a missed announcement cannot leave a station stuck in a wrong mode.

Carrier sense is an energy measurement and works regardless of modulation, so listen-before-talk is unaffected. The CMX7364 supports exactly this scheme in hardware (over-the-air commands, quick modulation change of the next burst, quality reporting), which confirms that a single demodulator suffices; a software modem implements the same sequence in code.

#figure(image("fig_burst.png", width: 90%), caption: [Announce / data / ACK sequence (illustrative timing for a 1 kB payload in a 64-QAM-class mode).])

== Overhead (estimate)

Assuming small guard times (not specified in the datasheet portions read): an announce burst of about 16 bytes in 4-QAM at 28 ksym/s lasts about 5 ms; a 1 kB data burst in 64-QAM at about 125 kbps lasts about 64 ms; announcement, ACK and turnarounds add 10--15 ms, giving roughly 75--85% efficiency. Aggregating several frames per burst amortises the fixed cost.

== Mode selection

The mode ladder consists of about 12 steps (4-QAM through 64-QAM, code rates from about 0.5 to 0.83, symbol rates of 28.3, 14.2 and 7.1 ksym/s), matching the 11--13 levels of VARA FM. Selection is driven by measured packet error rate, supported by error-magnitude/SNR reports, not by RSSI, because RSSI does not reveal ISI. The initial thresholds are those of section 6.4 plus 1 dB margin; own thresholds from simulation of the actual codes will replace them.

== AX.25 and AGW integration

Rate adaptation lives in a thin MAC layer below AX.25, so AGW clients see a normal link. UI, beacons and unknown peers always use the base mode; unicast traffic between known neighbours adapts per burst. AX.25 timers (T1) and the window size have to account for the longer announce-data-ACK exchange. Several frames per burst are aggregated (window up to 7 with modulo-8 sequence numbers, or larger with modulo-128; the I-frame length N1 is 256 bytes by default).

*AGW protocol* (from memory of the AGWPE API, to be verified against its documentation): a 36-byte header (port and reserved bytes, data kind and reserved byte, 10-byte call from, 10-byte call to, 4-byte data length, 4-byte user field) followed by the data. Frame kinds include version (R), port info (G), port capabilities (g), register/unregister callsign (X/x), UNPROTO send (M, V), raw AX.25 (K, k), monitoring (m, T), connect (C, v, c), data (D), disconnect (d), outstanding frames (Y, y) and heard stations (H). The tncd package [S7] confirms G, g, y, K and k.

*Firmware layers:* (1) radio/modem driver, (2) rate-adaptive MAC with CSMA and the announce-data-ACK logic, (3) AX.25 data link including connected mode (LAPB: SABM/UA/I/RR/REJ, T1/T3, N2, windowing; Direwolf's link layer, Graywolf and tncd are references), (4) AGW TCP server (default port 8000, multiple clients) and optionally KISS over TCP/USB.

*Effort estimate* (rough, one experienced embedded developer, for a chip-based radio): driver port and bring-up 1--3 weeks; raw link with RSSI/CCA and MAC basics 2--3 weeks; AGW server with UI, monitor and port info about 1 week; AX.25 connected mode with tests 2--4 weeks; interoperability tests with real clients 1--2 weeks. An APRS/UI-only MVP takes about 4--6 weeks, a full MVP with connected mode about 8--12 weeks. The software modem DSP for the SDR direction is additional and has not been estimated.

= Direction: pure software SDR modem

The project now moves away from chip modems to a modem implemented entirely in software on an SDR radio. Motivation: both bands can use the same I/Q hardware, several modulations or demodulators can coexist without function-image limits, the equalizer and pilot structure can be tuned freely (pilot density 1.4% instead of 11%), and the thresholds can be measured and tuned in our own simulations.

== Requirements derived from the study

#tbl(columns: (auto, 1.8fr),
  [*Item*], [*Derived requirement*],
  [Channel], [34 kHz occupied (symbol rate 28.3 ksym/s, α = 0.2) inside the 40 kHz limit on 2 m; fallback symbol rates 14.15 and 7.08 ksym/s.],
  [I/Q sampling], [At least 2 samples per symbol for a T/2 equalizer (≈ 57 ksps complex); about 4 per symbol (≈ 113 ksps) is a comfortable minimum, 192 ksps typical codec rates leave margin for front-end filtering.],
  [DSP load], [A 15-tap, 2-samples-per-symbol equalizer needs about 0.85 million complex multiply-accumulates per second (derived); pilot-aided tracking, FEC decoding and framing add to this. A modest embedded processor can carry the equalizer; the FEC decoder dominates at the highest rates.],
  [TX linearity], [Peak-to-mean 5.2--7.3 dB; out-of-band emissions have to stay within the 40 kHz allowance, so the PA needs linearization or sufficient back-off (average ≈ 5 W from 25 W PEP).],
  [Frequency accuracy], [1 ppm is 145 Hz at 145 MHz and 435 Hz at 435 MHz. With a preamble and pilots such offsets are estimable (about 0.5--1.5% of the symbol rate), but a TCXO-class reference is still advisable.],
  [Front-end impairments], [I/Q imbalance, DC offset, LO leakage, AGC range and TX/RX switching and PA ramp timing have to be handled in software (functions the CMX7364 provided automatically).],
  [Receiver], [Burst detection by sync word, timing and carrier recovery, pilot-aided channel estimation with a short trained equalizer (decision-feedback or MLSE if STRESS-like echoes of 30 µs or more must be handled), soft-decision FEC.],
  [Protocol], [Fixed base mode, announce-data-ACK bursts, CSMA based on energy detection, rate controller (section 8).],
)

== Candidate platform categories (not yet researched)

- *A. Commercial SDR transceiver plus host computer.* Maximum flexibility; the AGW server and AX.25 layer would then also run on the host, and the ESP32 would be dropped or reduced to a controller.
- *B. Embedded:* a discrete I/Q RF chain (for example CMX992/CMX994 receive and CMX998 transmit, both covering 2 m and 70 cm) with an audio-class stereo codec and a microcontroller such as the ESP32-S3. Lowest cost; the PA linearization loop is already part of this ecosystem.
- *C. FPGA/SoC based SDR.* Highest performance and latency control; highest effort.

None of these has been evaluated yet. Selection criteria to apply: frequency coverage of 144--146 and 430--440 MHz, I/Q rate of at least 192 ksps, TX linearity and noise, LO phase noise, reference clock input, TX/RX switching latency, GPIO for PA control, availability and price.

== Software work packages

+ Pulse shaping (RRC) and framing: sync word, header, pilot structure.
+ Receiver: burst detection, timing and carrier recovery, pilot-aided estimation, short equalizer.
+ FEC: choice of codes and measured thresholds (replacing the assumed ones), interleaver.
+ Rate controller: error-magnitude to mode mapping with hysteresis and probing.
+ MAC: CSMA, announce-data-ACK, aggregation.
+ AX.25 link layer and AGW server.
+ Test tooling: channel emulator based on the ALPINE/STRESS profiles, and recordings at real sites.

= Open points and next steps

+ Select the SDR platform class after research (section 9.2 criteria).
+ Define the base mode and the full ladder (symbol rates, constellations, codes) and measure thresholds with the real codes in simulation.
+ Extend the simulation to a full receiver (synchronisation, time-varying channel, realistic pilot grid, short training) and include the CMX-like rate controller.
+ Specify the frame format, including announce frame fields and pilot structure.
+ Measure delay spread at actual alpine sites with an SDR recording to confirm that ALPINE/STRESS represent the real worst case.
+ Concept for PA linearization at 25 W (Cartesian feedback, predistortion or back-off).
+ Check the regulatory details: how occupied bandwidth is measured in Austria, identification, no encryption.
+ Implement the AGW server and AX.25 link layer, first against a simulated radio.

#pagebreak()
#heading(numbering: none)[Appendix A: Simulation parameters]

#tbl(columns: (auto, 1.8fr),
  [*Item*], [*Setting*],
  [Channels], [ALPINE and STRESS (section 6.1); independent Rayleigh taps, block fading; 100 realizations; identical for all candidates; applied by frequency-domain multiplication (exact fractional delay).],
  [SNR definition], [Peak-power SNR in a 34 kHz reference bandwidth (N#sub[0] × 34 kHz); average power = peak power minus PAPR: FSK 0 dB, QAM per mode (5.2 / 6.8 / 7.3 / 7.3 dB), OFDM 8.5 dB.],
  [QAM], [RRC α = 0.2, 28.3 ksym/s (also 14.15, 7.08 ksym/s), 8 samples/symbol; fractionally spaced (2 samples/symbol) 15-tap regularised least-squares equalizer trained on 64 pilot symbols; best of 4 timing phases; SINR measured on 736 data symbols; Es/N0 = SNR + 10 log(34 kHz / symbol rate). Mode ladder: 4-QAM 0.52/0.75, 16-QAM 0.52/0.75, 32-QAM 0.80, 64-QAM 0.83 with thresholds of section 6.4 plus 1 dB margin. Net = symbol rate × bits × code rate × 8/9 × 0.75.],
  [OFDM], [Frequency domain: 27 tones at 1.25 kHz, useful symbol 800 µs, prefix 50 µs, 10% pilots (data symbol rate 28.6 k); effective SNR from the capacity-based mapping of per-tone SNR; same ladder plus ×2 and ×4 repetition; no synchronisation or clipping losses; net × 0.75.],
  [FSK], [2GFSK h = 0.5, Gaussian BT = 0.5, receive filter 4th-order Butterworth with half-bandwidth 0.75 × baud, discriminator, integrate-and-dump, best-of-timing; 4.8, 9.6, 19.2, 28.8, 36 kbaud; RS(255,223) (rate 0.875) accepted for BER ≤ 4e-3, RS(255,191) (rate 0.749) for BER ≤ 1e-2; 3000 bits per realization; Eb/N0 = SNR + 10 log(34 kHz / baud); net × 0.75.],
  [Rate selection], [Per realization the mode with the highest net rate that meets its threshold; outage = no mode works.],
  [Doppler], [Jakes model with 32 sinusoids, symbol rate 28.3 ksym/s, packets of 450 symbols, linear interpolation of noise-free pilots, 400 trials per point.],
  [70 cm slice], [2GFSK as above at 50--600 kbaud, 3000 bits, Eb/N0 30 dB, 100 realizations; OFDM ISI from the standard cyclic-prefix formulas (signal loss (τ − T#sub[cp])/T#sub[u], interference 2x − x² with x = (τ − T#sub[cp])/T#sub[u]).],
)

#heading(numbering: none)[Appendix B: Corrections and refinements during the study]

#tbl(columns: (1.2fr, 1.8fr),
  [*Earlier statement*], [*Correction / refinement*],
  [Single-carrier QAM PAPR "3--5 dB" (later 4.5 dB in simulations)], [CMX7364 datasheet: 5.2--7.3 dB at α = 0.2 (3.8--6.4 dB at α = 0.35). Simulations recalibrated.],
  [Renesas chip might offer narrower OFDM modes], [Datasheet read in full: only Options 1--4, narrowest 200 kHz channel; 863--928 MHz only.],
  [OFDM multipath advantage "irrelevant on 2 m"], [Refined: true for typical echoes, but near-equal echoes of 30 µs or more put a spectral null in a 34 kHz band; there coding/interleaving across tones (OFDM) or a decision-feedback/MLSE equalizer (single carrier) is needed.],
  [Assumed QAM thresholds], [Datasheet-measured thresholds are 2--3 dB lower for 16-QAM 3/4 and 64-QAM 5/6; the lower modes agreed within about 1 dB.],
  [2GFSK sensitivities (-105 to -115 dBm)], [Likely about 3 dB pessimistic according to later comparison with datasheet data.],
  [A prefabricated chip cannot do adaptive modulation with one demodulator], [The CMX7364 provides over-the-air commands, quick next-burst modulation change and quality reporting. Two demodulators are not required; limitation: FSK and QAM are separate function images.],
  [QAM advantage over OFDM from PA argument], [With real PAPR the difference is only about 1.5 dB; QAM leads below about 25 dB peak SNR, OFDM above 25--30 dB in the simulation.],
)

#heading(numbering: none)[Appendix C: Sources]

#set text(size: 9pt)
#let src(label, body) = [*#label* #body \ ]
#src("S1")[TI CC1407P datasheet SWRS301 (advance information, September 2026): #link("https://www.ti.com/lit/ds/symlink/cc1407p.pdf")[ti.com/lit/ds/symlink/cc1407p.pdf]; product page #link("https://www.ti.com/product/CC1407P")[ti.com/product/CC1407P]]
#src("S2")[TI SimpleLink TRX plugin (host driver): #link("https://www.ti.com/tool/download/SIMPLELINK-TRX-PLUGIN")[ti.com/tool/download/SIMPLELINK-TRX-PLUGIN]]
#src("S3")[BP-CC1407P-X-FE BoosterPack: #link("https://www.ti.com/tool/BP-CC1407P-X-FE")[ti.com/tool/BP-CC1407P-X-FE]]
#src("S4")[Silicon Labs Si4463 listings: #link("https://www.lcsc.com/product-detail/C430223.html")[lcsc.com Si4463-C2A-GM]; #link("https://cdn.components.ru/media/PDF/799306.pdf")[datasheet copy]]
#src("S5")[NPR70 / New Packet Radio: #link("https://hackaday.io/project/164092-npr-new-packet-radio")[hackaday.io project]; #link("https://www.hackster.io/news/utilize-a-ham-radio-for-long-distance-data-networking-a452bb91be38.amp")[hackster.io article]; #link("https://oldmaker.wiznet.io/2022/08/01/npr-70-v05-modem-by-f4hdk-new-packet-radio-over-70cm-band-amateur-radio-packet-radio-factory-assembled/")[wiznet.io]]
#src("S6")[LoRa KISS TNCs: #link("https://wiki.oarc.uk/packet:lora")[wiki.oarc.uk/packet:lora]; #link("https://github.com/datapartyjs/MeshTNC")[github.com/datapartyjs/MeshTNC]]
#src("S7")[tncd (AGWPE to KISS bridge): #link("https://build.opensuse.org/project/show/home:KU0HN:tncd")[build.opensuse.org home:KU0HN:tncd]]
#src("S8")[VARA APRS article: #link("https://hamradio.my/vara-modem-for-aprs-what-it-is-and-why-it-matters/")[hamradio.my]; VARA HF overview #link("https://hamradio.my/varac-hf-digital-chat-emcomm/")[hamradio.my]]
#src("S9")[SEAPAC 2025 VARA FM setup presentation: #link("https://seapac.org/workshop-presentations_files/2025/SEAPAC%202025%20VARA%20FM%20SETUP%20(3).pdf")[seapac.org]]
#src("S10")[SignaLink support (9600-baud port for VARA FM Wide): #link("https://tigertronics.com/sl_suprt.htm")[tigertronics.com]]
#src("S11")[Digirig forum, VARA FM Wide bandwidth: #link("https://forum.digirig.net/t/vara-fm-wide-bandwidth/853")[forum.digirig.net]]
#src("S12")[Winlink: #link("https://winlink.org/node/1467")[VARA FM 4.01 release]; #link("https://winlink.org/sites/default/files/RMSE_FORMS/rms_packet_dual_mode_single_radio_setup_0_0.pdf")[RMS packet dual-mode setup]]
#src("S13")[Trialog (G3-PLC bands): #link("https://www.trialog.com/?p=3017")[trialog.com]]
#src("S14")[G3-PLC CENELEC-A, differential modulation: patent US 10135492 #link("https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10135492")[uspto.gov]]
#src("S15")[PRIME numerology: patent US 10686914 #link("https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10686914")[uspto.gov]]
#src("S16")[PRIME CENELEC-A band: patent US 9979418 #link("https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/9979418")[uspto.gov]]
#src("S17")[Microchip PL460 programmable PLC modem: #link("https://www.mouser.se/new/microchip/microchip-pl460-plc-modems")[mouser.se]; #link("https://www.microchip.com/en-us/products/smart-energy-metering/power-line-communications")[microchip.com PLC]]
#src("S18")[CMX998 Cartesian feedback loop transmitter: #link("https://www.mouser.fr/cml-microcircuits-cmx998")[mouser.fr CMX998]]
#src("S19")[CMX991/992 evaluation kit: #link("https://electronicsdatasheets.com/download/1861.pdf")[electronicsdatasheets.com]]
#src("S20")[Renesas R9A06G062GNP datasheet R02DS0024EJ0100 (27 June 2024), supplied by the project owner.]
#src("S21")[CML CMX7364 datasheet D/7364\_FI-1.x/FI-2.x/FI-4.x/3 (January 2025, provisional), supplied by the project owner.]

#set text(size: 10.5pt)
#heading(numbering: none)[Appendix D: Simulation code]

The simulations were run in Python 3 with NumPy. The files delivered in the accompanying archive (folder `simulation/`, together with the intermediate result data and the figure script) are: `cmp.py` (channel model, RRC single-carrier simulation, OFDM effective-SNR model, 2GFSK simulation), `cmp2.py` (QAM re-run with α = 0.2 and three symbol rates), `run3.py` (FSK/OFDM/first QAM Monte Carlo per grid point), `ana2.py` (datasheet-calibrated throughput analysis), `dop.py` (Doppler and pilot study), `uhf.py` (70 cm slice) and `sc_isi.py` (first-pass ISI test).
