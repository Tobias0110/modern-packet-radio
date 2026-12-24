# Station identification in the OE3TEC packet modem (frame v1)

Public specification, version 1.1, 2026-12-16 (1.0: 2026-10-18; see the change log at the end). Station: OE3TEC (Austria), amateur radio service only.

## Summary
Every transmission of this digital mode, data burst or acknowledgement, starts with a **preamble and a header block that contain the sender's callsign as plain ASCII text**. The header is always sent in the same way, at the same low symbol rate, whatever the payload mode is. It is **never encrypted, never scrambled and uses no secret key**: anyone can receive it with a software-defined radio and decode the callsign with the information below. The user data that follow are not encrypted either; a public whitening sequence is used only for spectral reasons.

## 1. Burst structure
```
| preamble 64 symbols | header block 196 symbols | (training and payload, not needed to read the callsign) |
```
Preamble and header are transmitted at **7075 symbols per second** (226 400 / 32) with a root-raised-cosine pulse, roll-off 0.2, span 16 symbols, unit energy. The carrier frequency offset of the receiver has to be estimated from the preamble. The preamble and header take 260 symbols, 36.7 ms.

**Preamble:** Frank code, s[k] = exp(j 2 pi floor(k/8) (k mod 8) / 8), k = 0 ... 63 (constant amplitude, complex baseband).

## 2. Header block (196 symbols)
- **Pilots (14):** at block positions 0, 16, 32, ..., 192 and 195. Pilot i = q[i] (1 + j)/sqrt(2), with q[i] = +1 if bit i of the PRBS-9 sequence is 0 and -1 if it is 1. PRBS-9: x^9 + x^5 + 1, Fibonacci register of 9 bits, initial state all ones, output bit = state bit 8 XOR state bit 4, then state = ((state << 1) | output) and 0x1FF. The first bits are 0000011110111110.
- **Data symbols (182):** all other positions, in order. QPSK, Gray: a pair of coded bits (b1, b2) gives I = (2 b1 - 1)/sqrt(2) and Q = (2 b2 - 1)/sqrt(2) (bit 0 = negative, bit 1 = positive).
- **Coding:** the 22 header bytes (176 bits, byte 0 first, most significant bit first) are followed by 6 zero tail bits (182 bits). They are encoded with the rate-1/2 convolutional code of constraint length 7, generators 133 and 171 (octal) applied to the register [newest bit ... 6 bits ago] with the leftmost generator bit on the newest bit; for each input bit the output of generator 133 comes first, then generator 171. The encoder starts in the zero state. This gives 364 coded bits.
- **Interleaving:** the transmitted bit k is coded bit p[k], where p is the permutation defined by: state = (0x6D6F646D + n) mod 2^32 with n = 364 (state = 1 if it would be 0); discard 8 outputs of xorshift32; p = [0, 1, ..., n-1]; for i = n-1 down to 1: state = xorshift32(state), j = state mod (i+1), swap p[i] and p[j]. xorshift32: x ^= x << 13; x ^= x >> 17; x ^= x << 5 (all modulo 2^32).
- The 364 interleaved bits are mapped pairwise to the 182 QPSK symbols.

## 3. Header fields (22 bytes, big endian)
| Byte | Field | Content |
|---|---|---|
| 0 | type / version | high nibble: 0 data burst, 1 acknowledgement; low nibble: version, 1 |
| **1 - 8** | **source callsign (base)** | **ASCII, upper case letters and digits, padded on the right with spaces (0x20); plain text; the base callsign without the SSID** |
| 9 - 10 | destination | CRC-16/CCITT-FALSE over the canonical address text (section 3.1) of the destination station, without padding; 0xFFFF = broadcast (a hash of 0xFFFF is sent as 0xFFFE) |
| 11 - 12 | sequence | sequence number of this burst (in an acknowledgement: of the acknowledged data burst) |
| 13 | payload mode | bits 0-3: modulation and code rate index (15 = no payload); bits 4-5: payload symbol rate index (0: 28 300, 1: 14 150, 2: 7 075 symbols/s) |
| 14 - 15 | payload length | bytes on the air including the 4 CRC-32 bytes of every codeword; 0 if there is no payload |
| 16 - 17 | acknowledged | in an acknowledgement: bit i = 1 if codeword i of the acknowledged burst was received correctly; 0 in data bursts |
| 18 | SINR report | round((SINR in dB + 10) x 4) limited to 0 ... 254 (-10 ... +53.5 dB); 255 = no report |
| 19 | src_ssid | SSID code of the sender, 6 bits (bits 0-5), bits 6-7 zero; table in section 3.2; 0 = no SSID; a code above 41 makes the header invalid |
| 20 - 21 | CRC-16/CCITT-FALSE | over bytes 0 to 19 (polynomial 0x1021, initial value 0xFFFF, no reflection, no final XOR) |

Example: OE3TEC is sent as the bytes 4F 45 33 54 45 43 20 20.

### 3.1 The address: canonical text and destination hash
Each SSID is an individual station on the air. The **canonical address text** of a station is its callsign in upper case (letters and digits, 3-7 characters) followed by "-" and the SSID, except when the SSID is 0 or absent: then the base callsign alone ("-0" is the same as no SSID; a numeric SSID has no leading zero). Examples: `OE3TEC`, `OE3TEC-1`, `OE3TEC-B`, `OE3TEC-15`. The **destination hash (bytes 9-10) is the CRC-16/CCITT-FALSE of the ASCII bytes of this text**, without padding. The source field (bytes 1-8) carries only the base callsign (the legal identification); the sender's full address is the source field plus the SSID of byte 19, written in the same canonical form. A station without an SSID sends byte 19 = 0 and the hash of its base callsign.

**Acknowledgement:** the source field and byte 19 are the base callsign and SSID code of the local station that was addressed by the data burst (the one whose hash matched); the destination is the hash of the canonical address of the data burst's sender (its source field plus byte 19); the sequence field is that of the acknowledged burst.

### 3.2 SSID codes (byte 19)
| Code | SSID | Canonical suffix |
|---|---|---|
| 0 | none | (none) |
| 1 - 15 | numeric 1 ... 15 | "-1" ... "-15" |
| 16 - 41 | letter A ... Z | "-A" ... "-Z" (code = 16 + position of the letter, A = 16) |
| 42 - 63 | invalid | bits 0-5 can hold them; the receiver treats a header with such a code as invalid |
| 64 - 255 | invalid | bits 6-7 are not zero |

A receiver that finds a code above 41 in an otherwise valid header (CRC ok) must not treat the burst as addressed to it and must not acknowledge it.

**Retired item kind 3:** the reference software once prefixed messages inside the payload with a two-byte SSID item (item kind 3). That item is removed: the SSID is only in byte 19 and in the hash. The number 3 is retired and never reused.

## 4. Reading the callsign (receiver outline)
Detect the preamble by correlation, estimate the carrier frequency offset and the timing, apply the matched RRC filter at 7075 symbols/s, estimate the channel from the pilots, demodulate the 182 QPSK symbols to soft bits, undo the interleaver, decode with a Viterbi decoder, check the CRC-16 over bytes 0-19 and read bytes 1-8 as ASCII.

## 5. Payload (information only)
After a short training sequence the payload follows in the mode named in byte 13. It is not encrypted. The user bytes are split into codewords of at most 500 bytes; each codeword is followed by a CRC-32 (IEEE 802.3) over its own user bytes. The concatenation of all codewords with their CRCs is XORed with the public PRBS-15 whitening sequence (x^15 + x^14 + 1, initial state all ones, read from bit offset (4099 x sequence + 1) mod 32767, where sequence is header bytes 11-12); the whitening only flattens the spectrum and hides nothing. Each codeword is then coded, punctured (rates 2/3, 3/4, 5/6 where used), interleaved and mapped (QPSK, 16-QAM or 64-QAM, Gray) in the way described above for the header; the payload length in the header counts all bytes on the air. The payload normally carries AX.25 frames in the clear, which contain the callsigns of sender and receiver again.

## 6. Test vector
Data burst, source OE3TEC, destination broadcast, sequence 1, payload mode byte 0x20, payload length 24, no report. Header bytes:
`01 4F 45 33 54 45 43 20 20 FF FF 00 01 20 00 18 00 00 FF 00 6D B3` (CRC-16 = 0x6DB3).
First 32 coded bits: `00000000000000110100101110011101`. First entries of the permutation p for n = 364: 292, 117, 286, 49, 293, 16, 94, 50. First 32 interleaved bits: `00001011010010110100010010000001`. First six QPSK data symbols times sqrt(2): (-1,-1), (-1,-1), (1,-1), (1,1), (-1,1), (-1,-1).

## 6.1 Test vectors with an SSID
Data burst, source OE3TEC-B, destination OE3TEC-1, sequence 1, payload mode byte 0x20, payload length 24, no report. The source field is the base `OE3TEC`, byte 19 = 0x11 (code 17 = "B"), the destination hash is CRC-16 of the text "OE3TEC-1" = 0x07D3. Header bytes:
`01 4F 45 33 54 45 43 20 20 07 D3 00 01 20 00 18 00 00 FF 11 21 66` (CRC-16 = 0x2166).

Acknowledgement of that burst by OE3TEC-1 for codewords 0 and 2 received correctly, 1 not, SINR report 88 (12.0 dB): source `OE3TEC`, byte 19 = 0x01 (code 1), destination = CRC-16 of the text "OE3TEC-B" = 0x4927, payload mode byte 0x0F (no payload), sequence 1, acknowledged bitmap 0x0005. Header bytes:
`11 4F 45 33 54 45 43 20 20 49 27 00 01 0F 00 00 00 05 58 01 54 5A` (CRC-16 = 0x545A).

Destination hashes (CRC-16 of the canonical text): OE3TEC = 0x2C99, OE3TEC-1 = 0x07D3, OE3TEC-B = 0x4927, OE3TEC-15 = 0xC511, OE3TEC-Z = 0xDA1E; "OE3TEC-0" is the same address as OE3TEC (0x2C99). The example of section 6 (no SSID) is the same bytes as in version 1.0.

## 7. Versions and contact
This is version 1 of the header (the version nibble of byte 0 stays 1 in specification version 1.1). Any change of the header or the coding will use a new version number in byte 0 and will be published here before use; older versions stay available. Reference implementation, test software and the source of this document: https://github.com/Tobias0110/modern-packet-radio (the examples of sections 6 and 6.1 are reproduced by `tools/public_vector.py` and checked by an automatic test). Questions: OE3TEC.

Version history: 1.0, 2026-10-18, first publication; 1.1, 2026-12-16, SSID in the address.

### Change log 1.0 -> 1.1
Byte 19, which version 1.0 listed as a reserved flags byte (always 0), is now `src_ssid`, the SSID code of the sender (6 bits, codes 0-41, section 3.2), and the destination hash is no longer the hash of the base callsign but of the canonical full address, so that OE3TEC-1 and OE3TEC-2 are different stations that can be addressed and acknowledged separately (one callsign with several modems, or at several locations). The source field still carries the base callsign alone, which stays the legal identification. A station without an SSID sends exactly the bytes of version 1.0 (byte 19 = 0, the hash of its base callsign), so the example of section 6 is unchanged and 1.0 bursts without SSID are read the same way by 1.1 receivers; a 1.1 receiver treats a byte 19 above 41 as an invalid header. The acknowledgement now names the addressed local station as its source and the sender's full address as its destination. Item kind 3 (an SSID prefix inside payload messages) is retired and never reused (section 3.2). Header length, CRC, coding and the burst structure are unchanged.
