# Regulation (Austria), as supplied by the project owner

Files: `FNV-Bandplan-oevsv-2023-03-22.pdf` (**kept locally, not tracked since 2026-11-20**: a third-party document, see `THIRD_PARTY.md`; OeVSV overview of the frequency ranges of the amateur service, status 22.03.2023, "no guarantee" according to the document;
details are in Annex 4 of the Frequenznutzungsverordnung (FNV)) and `2m-bandplan-oe.png` (2 m band plan).
The authoritative text is the FNV Annex 4 and the Amateurfunkverordnung; this summary was not checked against the originals.

## Points relevant for this project
- 2 m: 144-146 MHz; permitted bandwidth 40 kHz (the project owner's reading of the table; the overview states that bandwidth values apply to all modes except television).
- 70 cm: 430-439.1 MHz and 439.1-440 MHz; permitted bandwidth 1 MHz (project owner's reading). 433.05-434.79 MHz is ISM; 439.930 MHz paging relay exception noted in the table.
- Licence classes 3 and 4: only unmodified commercial transmitting equipment is allowed (note in the overview). The project owner holds **licence class 1 with power class B (200 W)** (callsign OE3TEC),
  so the equipment restriction of classes 3/4 does not apply (as far as the overview shows; not checked against the original FNV).
- Power limits depend on the licence class; footnote 5 mentions up to 1 kW on 2 m / 70 cm only for EME and meteor scatter with Yagis of at least 15 dBd.
- Identification (project owner): the callsign must be contained in the transmitted data, unencrypted. No periodic ID schedule beyond that is required (as stated by the project owner).
  Other digital modes (for example LoRa/MeshCom, classic packet) do the same. No encryption of payload.

## 2 m band plan (graphic)
CW 144.000-144.100 | USB voice 144.100-144.400 | beacons 144.400-144.491 | DATA 144.491-144.975 | voice 144.975-145.794 | satellite 145.794-146.000 MHz.
Test frequency: 144.925 MHz (inside the data segment; occupied 34 kHz = 144.908-144.942 MHz, the 40 kHz allowance 144.905-144.945 MHz).
Listen on the frequency before every test (listen-before-talk) and keep transmit power minimal.
