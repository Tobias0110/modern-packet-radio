# I2S0 start / stop path of `sun4i-i2s.c` v6.18 (task 0064 item 2a, read 2026-11-12; board kernel 6.18.60-current-sunxi)

Sources read: `sound/soc/sunxi/sun4i-i2s.c`, `sound/soc/soc-pcm.c`, `sound/soc/soc-generic-dmaengine-pcm.c`, `drivers/dma/sun6i-dma.c` (torvalds/linux tag v6.18). Line numbers refer to v6.18.

## Register accesses in order (H3 = `sun8i_h3_i2s_quirks`, l. 1424)
1. **Stream open -> runtime resume** (`sun4i_i2s_runtime_resume`, l. 1296-1336): bus clock on, `regcache_sync` (the whole cached register set is written back), then `CTRL.GL_EN = 1` ("Enable the whole hardware block"), `CTRL.SDO_EN(0) = 1`, then the module clock (`mod_clk`) on. **From here on, as master (`BCLK_OUT`, `LRCK_OUT` set in `set_fmt`, l. 812-826), BCLK and LRCK run continuously**, before any TX or RX enable.
2. `set_fmt` (`sun8i_i2s_set_soc_fmt`, l. 729): I2S mode = `CTRL.MODE = LEFT` with data offset 1 in **both** `TX0CHSEL` (0x34) and `RXCHSEL` (0x54) bits 13:12 (l. 773-778); LRCK polarity `START_LOW` (left = LRCK low).
3. `hw_params` -> `sun8i_i2s_set_chan_cfg` (l. 480): `TX0CHMAP = RXCHMAP = 0x76543210` (slot n <- sample n, l. 487-488), `TX0CHSEL.CHSEL` and `RXCHSEL.CHSEL` = channels-1, `CHCFG` TX/RX slot number = channels-1, `FMT0.LRCK_PERIOD` = slot width (32), `TX0CHSEL.TXEN` slots 0-1. TX and RX configuration is symmetric; **no static asymmetry found**.
4. **Trigger START** (`soc_pcm_trigger`, `soc-pcm.c` default order l. ~1168: link, **component (DMA) first, then DAI**):
   - component: `snd_dmaengine_pcm_trigger` submits the cyclic descriptor and issues it (the DMA channel waits for DRQ);
   - DAI: `sun4i_i2s_start_playback` (l. 989) / `start_capture` (l. 969): **flush the FIFO** (`FCTL.FTX` / `FRX`), **clear `TXCNT` / `RXCNT`**, **set `CTRL.TX_EN` / `RX_EN`**, then **enable the DRQ** (`INT.TX_DRQ_EN` / `RX_DRQ_EN`).
   - For two linked substreams ALSA calls this sequence once per substream, one after the other (playback and capture are separate triggers with their own flush and enable).
5. **Trigger STOP**: DAI first (`TX_EN` / `RX_EN` = 0, DRQ off), then the DMA is terminated. **No FIFO flush on stop**; `GL_EN` stays set until runtime suspend.

## Where the two engines can start at different LRCK phases
- `TX_EN` and `RX_EN` are set **while LRCK is already running** (GL_EN set at open), at an arbitrary point of the frame, and at **different times** for playback and capture (two trigger calls). The manual says only "set TXEN / RXEN, after that GEN" (`h3-manual-notes.md`: 8.6.5.3, p. 527), i.e. the opposite order to the driver, and nothing about the slot at which an engine begins after its enable.
- At `TX_EN` the TX FIFO is **empty** (just flushed) and the DRQ is still off; the DMA fills it only after the DRQ enable (bursts of 8 words, `maxburst = 8`, l. 1590). If the TX engine starts shifting at the next slot with an empty FIFO (underrun output) and takes the first word whenever it arrives, the first word can land in the R slot. Same question for RX: after `RX_EN` mid-frame, is the first word stored the next L or the next slot?
- `CTRL` is not volatile in the regmap (l. 1196-1210); every enable rewrites it from the cache (why the LOOP bit is lost).
- Not found in the driver: any wait for an LRCK edge, any check of `FSTA` before enable, any TX prefill before `TX_EN`.

Candidates to be decided by the experiments (E1-E5): TX engine start, RX engine start, the time between the two triggers, FIFO state at enable.
