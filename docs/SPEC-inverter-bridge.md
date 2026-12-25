# Pack communication module: spec

Status: draft v0.5. Written for an agent picking this up cold.

v0.5 replaces the single ESP32-P4 bridge of v0.4 with one small module per battery pack. Each module is a Seeed XIAO ESP32-C6 with two CAN transceivers and two RS485 transceivers. Sections 11 (security), 12 (pack configuration writes) and 10 (monitoring and inverter control) state a proposal and the choices still open; section 16 collects every decision the owner has to make.

Pack protocol facts live in [`../CANBUS_PROTOCOL.md`](../CANBUS_PROTOCOL.md), bus and wiring rules in [`CANbus-details.md`](CANbus-details.md), pinouts in [`../analysis/hardware_connectors.md`](../analysis/hardware_connectors.md). The Python decoder and simulator in [`../app/`](../app/README.md) are the reference for frame decoding, and the Raspberry Pi service in [`../bridge/`](../bridge/README.md) stays a bench tool. Neither is part of the installed system. Do not copy the content of those documents here; link to it.

Tags match the protocol document: **[C]** confirmed, **[I]** inferred, **[?]** unknown. Untagged statements come from the owner or a cited document. Do not promote an inference to a fact without evidence.

## 1. Purpose

Make a bank of Vanguard lithium packs (Club Car fleet packs, Fi3.8, model 80090401) look like one ordinary lithium BMS to a hybrid inverter, control when each pack's contactors close, and show every cell-group voltage of every pack on a web page over Wi-Fi.

- One module per pack. The design target is two packs; nothing in it stops at two.
- Inputs: each pack's two CAN buses, read by that pack's own module.
- Between modules: one shared RS485 link.
- To the inverter: one RS485 port on one module, speaking a Pylontech-style BMS protocol. A second inverter link for monitoring and settings is proposed in section 10.
- Web page: bank status, per-pack status, all cell-group voltages and temperatures, the connect decision for each pack.
- Safety function: a pre-connect voltage check, so no pack's contactors close into a bus it is not matched to (section 6).

A module does not carry power. It reads, reports, and permits or withholds contactor closing for its own pack.

Out of scope: busbars, charger control, inverter selection, changes to the pack firmware. Each pack needs its own fuse or breaker between its terminal and the bus, because the other pack can feed a fault; no module provides it, and two packs are not connected together without it. Operation with one pack missing is acceptable. The die-cast vehicle module on top of each pack is scrap and is removed; the pack's own 20-pin connector is the interface.

## 2. BMS findings

- Each pack has two CAN buses, both classic CAN at 500 kbit/s [C].
  * CAN1 (pins 15, 16; 11-bit IDs): keep-alive and control from the host; current, limits, status, pack and output voltage, SOC, highest and lowest cell, temperature extremes, faults.
  * CAN2 (pins 4, 5; 29-bit IDs): the 14 cell-group voltages, 14 temperatures, status words, and a maintenance command channel.
- Two packs cannot share a bus. Both send identical IDs on CAN1 and on CAN2 (source address `0xF3`) [I]. One module per pack gives every bus its own controller.
- The pack closes its own contactors. The host sends `0x105` at least once per second, with D1 bit 4 set, to permit it. Without bit 4 the pack stays awake with contactors open. Stopping `0x105` opens them within about 1 s, and the pack sleeps after about 5 minutes [C].
- The pack's own precharge does not protect a parallel connection. It closes the second contactor once the output side reaches 70 % of pack voltage [C], which a bus already held up by another pack always satisfies. The check in section 6 is the only protection against closing two mismatched packs together.
- A hardware enable input must be held asserted before the pack wakes or closes [C/I]. Which connector pin it is has not been mapped (`CANbus-details.md` section 3).
- Pack data is broadcast. Nothing is requested. Voltage is available with contactors open [C].
- Any frame sent to the CAN2 maintenance ID `0x0CFF00F3` opens the contactors [C]. Some of those commands rewrite stored pack configuration (`CANBUS_PROTOCOL.md` section 7).
- Charge and discharge are separate modes, selected by `0x105` D0 bits 0-1. Changing the bits while running leaves the contactors closed: neither path resets the contactor sequence (state byte `0x1622`). To charge, firmware `FUN_rom_00654c` calls `00565a`, then `00594c`. To discharge, `FUN_rom_006616` calls `005690`, then `005b2c`. A failed fault or temperature check at the change still opens them, as does entering discharge mode with a cell below the low limit (`005b2c` calls `005218`, 2500 mV in variant 0). Balancing runs only in charge mode. [C] Not bench tested.

## 3. The module

### 3.1 Parts

| Part | Quantity | Notes |
|---|---|---|
| Seeed XIAO ESP32-C6 | 1 | Wi-Fi built in, two classic-CAN (TWAI) controllers, two full UARTs, 11 edge pins, USB-C |
| SN65HVD230 CAN transceiver board (AITRIP) | 2 | 3.3 V, not isolated. Pins: 3V3, GND, CTX (from the microcontroller's transmit pin), CRX (to its receive pin), CANH, CANL. The product photo shows R2 marked 121, a 120 Ω termination resistor fitted permanently, and R1 marked 103, 10 kΩ, read as the slope-control resistor on the chip's mode pin [I]; see 3.3 |
| RS485 converter board, hardware automatic flow control, unbranded (8-pin transceiver, 14-pin logic chip, two resettable fuses, protection diodes, TXD and RXD lights) | 2 | not isolated [I]. Direction switches itself, so no direction pin. Header: VCC, TXD, RXD, GND. Bus pads: A+, B-, and a third marked 接大地 ("connect to earth"), which stays empty (3.3). Runs at 3.3 V: the owner has used these boards on a Raspberry Pi Pico, a 3.3 V microcontroller, and they work well. Power it from 3.3 V so its output matches the microcontroller, whose pins are not 5 V tolerant. Measured by the owner: 26 kΩ from A to B, so no termination resistor is fitted; the earth pad is not connected to header GND. The labels name the board's own pins: RXD is the board's input and goes to the microcontroller's transmit pin, TXD goes to its receive pin (owner, from the vendor's wiring note; confirm at first power-up, where the board's output idles high) |
| Step-down converter, input up to 40 V, output 5 V at 3 A (owned) | 1 | four terminals: IN+, IN-, OUT+, OUT-. Fed from the pack's switched 12 V output. Feeds the XIAO's 5V pin through a series Schottky diode, which Seeed requires for an external supply on that pin. All four transceiver boards run from the XIAO's 3V3 pin (700 mA available). [I] IN- and OUT- are common; confirm with a meter |
| Inline fuse, 1 A | 1 | recommended, in the 12 V feed at the pack connector |
| Maintenance switch, maintained, simple on-off (owned) | 1 | in series with the CAN2 transmit line (section 12), with a 10 kΩ pull-up on the transceiver side |
| Push button, momentary | 1 | proves a person is standing at this pack (section 11) |

Every module is the same hardware and runs the same firmware. Its role comes from stored configuration (section 4). Firmware is C on ESP-IDF; pin the ESP-IDF version in the firmware README.

### 3.2 Pin allocation

Both CAN controllers and both UARTs route to any pin. The proposal below uses the edge pins only. GPIO numbers are from Seeed's wiki pin map (https://wiki.seeedstudio.com/xiao_esp32c6_getting_started/). Record the final map in the firmware README. On the board itself GPIO15 is the user LED, GPIO9 the boot button, and GPIO3 and GPIO14 the antenna switch; GPIO3 must be driven low for the radio to work.

| Function | Peripheral | XIAO pins |
|---|---|---|
| Pack CAN1 | CAN controller 0, transmit and receive | D8 (GPIO19) TX, D9 (GPIO20) RX |
| Pack CAN2 | CAN controller 1, listen-only unless in maintenance mode | D10 (GPIO18) TX, D3 (GPIO21) RX |
| Interpack RS485 | UART 1 | D4 (GPIO22) TX, D5 (GPIO23) RX |
| Inverter RS485 | UART 0 | D6 (GPIO16) TX, D7 (GPIO17) RX |
| Spare | | D0 (GPIO0) |
| Presence button | input | D1 (GPIO1) |
| Spare | | D2 (GPIO2) |

The firmware console uses the USB port, which leaves both UARTs free.

The maintenance switch needs no sense pin. Outside maintenance mode the firmware holds D10 as an input with its weak pull-down on. With the switch on, the 10 kΩ pull-up wins and D10 reads high; with it off, D10 reads low. The transceiver's input stays at its idle level in both cases, so the test never disturbs the bus. D10 is handed to the CAN controller only on entry to maintenance mode.

Wiring, net by net. Every pin of every part appears once; pins not listed are named in the last row.

| Net | From | To |
|---|---|---|
| Pack 12 V | pack pin 3 (12VOUT) | fuse, in |
| Fused 12 V | fuse, out | converter IN+ |
| Pack ground | pack pin 6 (GND) | converter IN- |
| 5 V before diode | converter OUT+ | diode anode |
| 5 V | diode cathode | XIAO 5V |
| Module ground | converter OUT- | XIAO GND; CAN1 board GND; CAN2 board GND; interpack RS485 board GND; inverter RS485 board GND; presence button, second terminal |
| 3.3 V | XIAO 3V3 | CAN1 board 3V3; CAN2 board 3V3; interpack RS485 board VCC; inverter RS485 board VCC; pull-up resistor, first lead |
| CAN1 transmit | XIAO D8 | CAN1 board CTX |
| CAN1 receive | CAN1 board CRX | XIAO D9 |
| CAN1 high | CAN1 board CANH | pack pin 15 (CAN11H) |
| CAN1 low | CAN1 board CANL | pack pin 16 (CAN11L) |
| CAN2 transmit, microcontroller side | XIAO D10 | maintenance switch, first terminal |
| CAN2 transmit, transceiver side | maintenance switch, second terminal | CAN2 board CTX; pull-up resistor, second lead |
| CAN2 receive | CAN2 board CRX | XIAO D3 |
| CAN2 high | CAN2 board CANH | pack pin 4 (CANH) |
| CAN2 low | CAN2 board CANL | pack pin 5 (CANL) |
| Interpack transmit | XIAO D4 | interpack RS485 board RXD (the board's input) |
| Interpack receive | interpack RS485 board TXD | XIAO D5 |
| Interpack A | interpack RS485 board A+ | A of the other modules; 120 Ω resistor, first lead |
| Interpack B | interpack RS485 board B- | B of the other modules; 120 Ω resistor, second lead |
| Inverter transmit | XIAO D6 | inverter RS485 board RXD (the board's input) |
| Inverter receive | inverter RS485 board TXD | XIAO D7 |
| Inverter A | inverter RS485 board A+ | inverter RS485-2/CAN socket (RJ45), pin 1 (RS485-A); 120 Ω resistor, first lead |
| Inverter B | inverter RS485 board B- | inverter RS485-2/CAN socket (RJ45), pin 2 (RS485-B); 120 Ω resistor, second lead |
| Presence button | XIAO D1 (internal pull-up on) | presence button, first terminal |
| Left empty | | XIAO D0 and D2; both RS485 boards' earth pads; pack pin 14 (second GND) and every other pack pin except the enable input |

On a follower, the inverter RS485 board's A+ and B- are left empty and its 120 Ω resistor is not fitted. The interpack 120 Ω resistor is fitted only on the two modules at the ends of the run. The enable input and its switch are missing from the table because the pin is not mapped (`CANbus-details.md` section 3). The inverter socket's pins are from the inverter manual (`drive/Anenji inverter/3-6kw-6-5kw-Uesr-Manual.pdf`, a supplemental file, not committed), sections 3.6 and 7.3. Its pins 4 and 5 (CAN), 7 (5 V) and 8 (GND) stay empty.

### 3.3 Wiring rules

- Ground. The module's ground is its own pack's signal ground (pin 6 or 14). Both CAN transceivers sit on that one ground, so the CAN side needs no isolation. The cross-pack ground problem that v0.4 solved with isolated CAN transceivers no longer exists on CAN.
- RS485 crosses between packs and to the inverter, and these transceivers are not isolated. Wire the interpack link as the A and B pair only, with no ground conductor between modules; leave the RS485 boards' earth pads empty. The packs' negatives already join at the DC bus, and RS485 tolerates a ground difference of −7 V to +12 V, far more than the drop along a battery cable. A ground conductor between modules would give bus current a second path through signal wiring, and if a pack's signal ground sits on the cell side of its current shunt it would bypass the shunt [I].
- Measure before trusting that rule: whether each pack's signal ground is continuous with its negative terminal, and on which side of the shunt. The contactors are in the positive lead (owner), so the negative side is never switched. If signal ground turns out to float from the negative terminal, the modules have no common reference and the link needs one; decide then between a ground conductor and isolated RS485 boards.
- Inverter port: the manual does not say whether the RS485-2/CAN socket is isolated from battery negative [?]. Its pin 8 is GND and pin 7 is 5 V; connect neither. Same rule as the interpack link, same fallback.
- A grounded computer on a module's USB port ties that pack's signal ground to mains earth. With packs on an inverter, use a laptop on battery or a USB isolator.
- CAN termination. Each bus is a short point-to-point run from pack to module. Measure CANH to CANL at the pack with everything off. The transceiver board's 120 Ω is always present. If the pack already terminates [?], the bus is complete; if not, a second 120 Ω goes at the pack end.
- RS485 termination. The converter boards carry none (26 kΩ measured from A to B), so fit a 120 Ω resistor across A and B at each of the two ends of the interpack run and nowhere else. On the inverter run, fit one at the module end; the manual does not say whether the inverter's port terminates its end [?]; measure pin 1 to pin 2 with the inverter off.
- Enable input: one maintained manual switch per pack, from the enable pin to that pack's ground. The module does not drive it. The switch is the hard off for that pack, and it is what wakes the pack so the module gets power.
- CAN1 transmit allowlist: `CANbus-details.md` section 6.

### 3.4 Power

Each module is powered only by its own pack's switched 12 V output (pin 3). A pack's 12 V output is off while it sleeps [C], so a sleeping pack's module is off and holds nothing closed. In normal service neither pack sleeps: each module's keep-alive holds its pack awake (owner). The module's draw is insignificant against the 12 V output (owner). Power disappears the instant the enable switch opens, so the firmware keeps no storage write pending longer than it must.

### 3.5 What this design changes against v0.4

1. **Every bus is watched continuously.** v0.4 shared one CAN controller between two packs' CAN2 buses by turns. Each module now has a controller on each of its pack's buses, so cell data never pauses and one-off frames are not missed.
2. **A crash opens one pack.** A module that resets stops `0x105` to its own pack only. The other packs keep running.
3. **CAN2 transmit is physically possible.** v0.4 left the CAN2 transmit line unconnected, which ruled out reading the event log, clearing a latched fault, or changing pack configuration. This design can do all three. Whether it should, and behind what, is section 12.
4. **Coordination now crosses a wire.** The voltage check compares packs that sit on different modules. The interpack link carries that comparison, and the rules for a silent link are in section 6.
5. **The inverter depends on one module.** Only the module wired to the inverter's BMS port can answer it. If that pack sleeps, the inverter loses its battery data even though another pack is healthy (section 4 gives the option that removes this).
6. **The decoder exists twice.** The Python decoder is the reference and the firmware reimplements it in C. Shared test vectors keep them in agreement (section 14).

## 4. Topology and roles

```
 pack A ── CAN1, CAN2 ── module A ── RS485 #2 ── inverter BMS port
                             │
                       RS485 #1 (interpack link, A and B pair)
                             │
 pack B ── CAN1, CAN2 ── module B ── RS485 #2 ── unused
```

- **Primary**: the module whose second RS485 port goes to the inverter's BMS port. It polls the other modules, aggregates the bank (8.1), answers the inverter (section 9), and decides which pack closes first onto a dead bus (section 6).
- **Follower**: every other module. It answers the primary's polls and controls its own pack.
- Each module has a link address, 1 for the primary and 2 upward for followers, and the count of packs in the bank. Both are set on the setup page.
- Every module joins Wi-Fi and serves its own page. The primary's page shows the whole bank.

The second RS485 port on a follower is unused (owner's decision). Two consequences follow. The modules hold no Modbus conversation with the inverter, so inverter monitoring and settings (section 10) need another device, and the DC bus reading from register 0x101 is not available to section 6. The inverter depends on the primary's pack being awake (3.5, item 5). The port stays on the board, so either can be revisited without new hardware.

## 5. Keep-alive and contactor control

One control task per module, the only code that transmits on the pack's CAN1.

- Whenever the module runs it sends `0x105` every 100 ms. This keeps the pack awake and the module powered.
- Idle: D1 = `0x01` (no enable; request the gated frames `0x510`, `0x512`, `0x513`, `0x51D`). Run: D1 = `0x11`. Only the connect check (section 6) may select Run.
- D0 bits 2, 4, 6 (auxiliary outputs) and D1 bit 2 (20-minute timeout) are always 0.
- The frame is built and sent from the control task's own loop, after that loop has checked fresh pack data. Never from a timer or interrupt that could outlive a hung task. A hardware watchdog resets the chip if the loop stalls.
- After any reset the module starts its pack in Idle and runs the connect check again.
- Never sent: `0x515` (sleep) and `0x614` (bootloader entry).
- Run is refused while the maintenance switch is on (section 12).
- [?] Mode bits (D0 bits 0-1) for a bank that both charges and discharges. All closed packs use the same mode; the primary decides it and sends it on the interpack link. Candidate rule: discharge mode by default, charge mode while bank current shows charging for longer than a configured time, so balancing gets to run. Settle on the bench, including a mode change under load and which protections apply in each mode.

## 6. Pre-connect voltage check

No pack is switched to Run until its module knows the state of the DC bus and the pack is within `dv_close` of it. The web page's Start button goes through the same check. The decision is always made by the pack's own module from its own pack data; nothing received over a wire or over Wi-Fi can force Run.

Each module classifies the bus:

- **Live**: a peer reports closed contactors in data newer than the stale limit. Bus voltage is that peer's pack voltage (`0x112` B4-B5).
- **Dead**: every configured peer reports open contactors in fresh data.
- **Unknown**: any configured peer's data is stale.

Rules:

- Live: Run if the pack is within `dv_close` of the bus. Otherwise stay in Idle; the closed packs carry the load until charge or discharge brings this pack within tolerance, then it joins.
- Dead: Run only while holding the first-close grant. The primary gives the grant to one module at a time and it expires after a few seconds. The first pack onto a dead bus precharges the inverter's input itself. Which pack gets the grant: the higher voltage when the inverter is about to discharge, the lower when it is about to charge. Owner confirms.
- Unknown: no new close. A pack that is already closed stays closed, because the packs were matched when it closed and opening under load is the worse outcome.
- A bank configured as one pack has no peers; its bus counts as dead and it needs no grant.
- A pack that opens on a fault goes to Idle and rejoins only after it passes the check again.
- Stale CAN1 data from the module's own pack (default 3 s) blocks any new close.
- `dv_close`: config. Placeholder 1.0 V. Set it from measured wiring resistance and the contactor and fuse ratings; inrush is roughly the voltage difference divided by the loop resistance. [I]
- Log each decision with the voltages used.

A peer whose pack is switched off looks the same on the link as a broken link: silence. Under the rules above the remaining pack then cannot start from open until a person tells its module the other pack is off (an Operate action, section 11), or uses the manual override (Override level). Two bench results would make the check local and remove that step:

- [?] Whether output-side voltage (`0x112` B6-B7) reads the bus while the pack is open. If it does, each module measures the bus itself: near zero is dead, anything else is live at that voltage, and the interpack link becomes a cross-check and the carrier of the first-close grant only. This is the most valuable open bench test in the design.
- [?] Accuracy of two packs' voltage readings against one meter. The difference between two packs' own readings carries both errors; `dv_close` must allow for it.

The inverter's own DC bus reading (register 0x101, section 10) is a third source when the monitoring link is fitted.

## 7. Interpack link

RS485, half duplex, one pair shared by all modules. The primary is the only device that starts an exchange; followers answer. Proposal: 115200 baud, Modbus-RTU framing (address, function, data, CRC-16), so one framing codec serves this link and the inverter monitoring link. The register-level layout is written with the firmware in `docs/interpack-link.md` and carries a version number.

- Each poll returns the follower's status: pack voltage, output-side voltage, current, SOC, limits, contactor state, faults, mode, and the age of its CAN1 and CAN2 data. Target: every follower polled at least every 200 ms.
- Cell-group voltages and temperatures are fetched at a slower rate for the bank page.
- The primary broadcasts bank state: which packs are closed, bus voltage, the charge or discharge mode, and the first-close grant.
- Requests the primary may pass on from its page: Start (a request; the follower still runs its own check) and Stop (always honoured).
- Never carried: manual override, maintenance commands, configuration, firmware. Those happen only on the affected pack's own module.
- The link is a wire inside the installation and is not authenticated. The line above is what makes that acceptable: the worst a false frame can do is stop a pack or withhold a close.
- A follower that hears no poll for the stale limit treats every peer as stale (section 6) and shows it on its page.

## 8. Firmware architecture

Modules, each testable on a development computer without the board where marked (host):

- `can1`: driver for controller 0, the transmit allowlist, the control task (section 5).
- `can2`: driver for controller 1, listen-only in normal operation; the maintenance path if it is built (section 12).
- `decode` (host): frames to signals, ported from `vanguard.decoder`. Fields a pack does not report are marked absent, not zero.
- `link` (host for framing): the interpack link, primary and follower sides (section 7).
- `bank` (host): aggregation (8.1) and the connect check (section 6).
- `safety` (host): stale-data and fault handling (8.2).
- `pylon` (host for framing): the Pylontech RS485 responder (section 9).
- `modbus` (host for framing): Modbus-RTU master for the inverter's monitoring port (section 10), read-only by default.
- `web`: HTTP server, JSON status, static page, sessions (sections 11 and 13).
- `mqtt`: optional publisher to a broker on the local network (section 10).
- `config`: stored in the chip's non-volatile storage, schema versioned.

### 8.1 Aggregation (packs in parallel on one DC bus), done by the primary

Current sign and limit direction are unverified [I].

- Voltage: mean of closed packs. Current: sum. SOC: capacity-weighted mean using per-pack capacity from config.
- Charge voltage limit: minimum across closed packs. Per-cell target is in `0x51D` B4-B5 and the limits in `0x512`; pack maximum is 14 times the cell value, about 58.8 V [C].
- Charge and discharge current limits: the lowest per-pack limit (`0x111`) times the number of closed packs, times a configurable margin. Parallel packs do not share current equally, so a plain sum of limits would let the weaker pack be overdriven.
- Cell and temperature extremes: across closed packs, from CAN1. Alarms: OR.
- Only packs with closed contactors and fresh data count. A pack held open appears on the page but is not reported to the inverter.

### 8.2 Safety

- Stale CAN1 data on a module (default 3 s): that pack's limits go to zero, a protect flag is raised, and the pack goes to Idle.
- Any pack fault: zero limits for that pack. If no valid closed pack remains, the primary reports zero bank limits.
- A follower whose link data is stale drops out of the aggregate. The primary reports from the packs it can still see and raises an alarm. A closed pack it cannot see keeps sharing the current, so the limit the inverter obeys is the lower, safer one. That pack's own BMS still protects it.
- Startup: report zero limits until at least one pack is closed and valid.
- A crash must produce silence on RS485, not stale values. The Pylontech responder answers only from data refreshed within the stale limit. [?] Whether the inverter then stops is doubtful. The manual's fault table lists fault 49, BMS communication error, as not affecting the output, and its settings menu shows no stop-on-communication-loss option. The register table has E214 BmsErrStopEnable, default off, which no module can write because none is on the monitoring port. Test on the bench what the inverter does when the primary goes silent. If it carries on, the protection left is each pack's own BMS, and the inverter's own voltage limits must be set inside the packs' limits.
- Loss of CAN2 data changes the page only. No control decision uses CAN2 data.

## 9. Inverter BMS port

Pylontech over RS485. The primary answers the inverter's polls.

1. Obtain the official Pylontech RS485 protocol document. Record the version in `docs/protocols.md`. Do not reconstruct frames from memory.
2. Present one aggregated virtual pack.
3. The reported battery type is 14S ternary lithium; the inverter setting is E004 = 13. [I] reading of the owner's note that the BMS reports its type; confirm.
4. Inverter settings for this link, from the front panel per the manual: [11] battery type N14 (ternary lithium, 14 series; default constant-voltage charge 57.6 V, adjustable), [23] RS485-2/CAN communication = RS485, [24] BMS protocol = PLN (Pylontech), [32] RS485 ID. The Modbus equivalents in the register table (E004, E215, E21B, E214) are unverified on this inverter. [?] The table gives E21B a range of 0 to 30 and a default of 7 without naming the protocols; read it after setting [24] to PLN.
5. The BMS port is the socket marked RS485-2/CAN. The manual notes it cannot be used for monitoring while BMS communication is enabled.

Acceptance: the target inverter shows battery voltage, SOC, and charge and discharge limits from the primary, and obeys a limit change.

## 10. Monitoring and inverter control

### 10.1 The model: what SolarAssistant does

SolarAssistant is a commercial program on a small computer that sits beside an inverter. It is wired to the inverter's serial port and to the battery's BMS. It shows live power flow and history on a local web page, publishes every value to MQTT so Home Assistant can use it, lets the owner change inverter settings from the page or over MQTT, and runs rules that change those settings by time of day or state of charge.

The modules already hold the battery half of that picture, in more detail than a generic BMS link gives. The inverter half needs a second conversation with the inverter, as Modbus master on its monitoring port. This section proposes how far to go.

| SolarAssistant function | Proposal here |
|---|---|
| Live battery values | Native. Every module has them. |
| Live inverter values (solar, grid, load, state, faults) | Read over Modbus by the module wired to the monitoring port, shared on the interpack link, shown on the bank page. |
| History and charts | Not stored on the module, which has 4 MB of flash and loses power when its pack sleeps. Publish to an MQTT broker on the local network with Home Assistant discovery, and let that system keep history. The page keeps a short in-memory trend. |
| Energy totals | Read from the inverter's own counters (F000 onward). |
| Change inverter settings | A fixed list of registers with range limits, at Operate level (10.4, section 11). |
| Rules by time and state of charge | Start with the rules in Home Assistant, acting through MQTT. Move a rule into the module only if it must keep working when Home Assistant is down. |
| Remote access through a vendor cloud | None. The modules make no connection outside the local network. |

Only one Modbus master can use a port. If the owner would rather run SolarAssistant itself on the inverter's monitoring port, the modules leave that port alone and publish battery data to the same MQTT broker.

### 10.2 Which port

The inverter needs a BMS conversation (the module answers) and a monitoring conversation (the module asks). These are different protocols and cannot share a pair. The inverter has two sockets: RS485-2/CAN for the BMS, and RS485-1 for the vendor's monitoring protocol (pin 1 RS485-A, pin 2 RS485-B, pin 7 5 V, pin 8 GND). The primary's inverter port carries the BMS protocol, and the follower's second port is unused (section 4), so no module talks to the inverter's monitoring port. Sections 10.3 to 10.5 describe that link for whichever device takes it: SolarAssistant, Home Assistant with a serial adapter, or a module at a later date. The modules publish battery data over MQTT either way.

### 10.3 The Modbus monitoring protocol (SRNE table V2.00)

Source: [`docs/MODBUS Monitoring Protocol Register Address Table-V2.00.pdf`](MODBUS%20Monitoring%20Protocol%20Register%20Address%20Table-V2.00.pdf), 15 pages, revision V2.00 of 2024-05-08. The header carries only "Solar Co.,Ltd" with the vendor name removed, so the same table probably ships under other brands. [I] Registers marked invalid in the table (grey) differ per model.

What it is: the inverter's own monitoring and settings interface, with the inverter as the Modbus slave. It does not carry BMS data in. Registers 0x112 to 0x11B are read-only, so pack data reaches the inverter only through section 9's BMS protocol.

Frame format (Modbus-RTU):

- 9600 baud, 8 data bits, no parity, 1 stop bit. One master, several slaves. The slave address is set in E200 (1 to 254, default 1). Address 0 is broadcast and 0xFF is a universal address that the inverter answers from its real address when connected one to one.
- Function codes 03 (read registers), 06 (write one register) and 10 hex (write several). At most 32 registers per request; more returns error 0x0A. Anything else is invalid.
- Frame: address, function, data, CRC16. The CRC is standard Modbus CRC-16 (initial 0xFFFF, polynomial 0xA001) sent low byte first. Use a tested library, not a copy of the PDF's C.
- Read request data: start address (2 bytes), register count (2 bytes). Response: byte count, then registers high byte first.
- Error response: function code plus 0x80, then an error code: 01 illegal command, 02 illegal address, 03 illegal value, 04 operation failure, 05 password error, 06 data frame error, 07 read-only parameter, 08 cannot be changed, 09 password protection, 0A length error, 0B permission denied.
- A 32-bit value spans two registers, low word at the lower address.
- The inverter can hold a four-digit user password (set in E202, entered through E203; 0x211 PriorityFlag shows whether one has been entered). If one is set, the module needs it, stored with its other secrets.

Units, as a multiplier on the real value: voltage 10, current 10, power 1, temperature 10 (signed), frequency 100, power factor 1000 (signed). Current may be signed or unsigned per register.

Battery set-voltage registers use a 12 V-equivalent scale: divide the real voltage by 4 for a 48 V system, then multiply by 10. The PDF's example: 57.6 V is 14.4, register value 144. So 58.8 V is 147.

Registers to read:

| Address | Name | Notes |
|---|---|---|
| 0x100, 0x101, 0x102, 0x103 | BatSoc, BatVolt, ChargeCurr, DeviceBatTemper | the inverter's own battery measurements. 0x101 is the DC bus voltage used in section 6. 0x102: above 0 is discharging, below 0 is charging, the opposite of the pack's sign (`CANBUS_PROTOCOL.md`) [C] |
| 0x109, 0x10A, 0x10E, 0x111 | Pv1ChargePower, PvTotalPower, ChargePower, Pv2ChargePower | solar and charging power, W |
| 0x112 to 0x11B | BatBmsVolt, BatBmsCurr, BatBmsTemp, BatBmsChgLimitVolt, BatBmsChgLimitCurr, BatBmsDchgLimitCurr, BmsAlarmH/L, BmsProtectH/L | what the BMS sent, read back to prove section 9 works. Scales 0.1 V, 0.1 A, 0.1 degC. Alarm and protect bit meanings are not defined in the PDF. [?] Sign of 0x113 is not stated |
| 0x200 to 0x207 | fault codes | for the status page |
| 0x210 | MachineState | 0 power-on delay, 1 standby, 2 initialization, 3 soft start, 4 AC operation, 5 inverter, 6 inverter to AC, 7 AC to inverter, 8 battery activation, 9 manual shutdown, 10 fault |
| 0x21B, 0x21E, 0x224 | LoadActivePowerA, LineChgCurr, Ibuck1 | load power; battery-side charging current from AC and from solar |
| F000 onward, F04D to F051 | daily and total energy counters | read-only statistics |

### 10.4 Levels of inverter control

1. **Limits through the BMS protocol** (section 9). Continuous, fast, and the inverter stops if they stop arriving. This is the safety path and is not a settings write.
2. **Operator settings**, written over Modbus from the page or MQTT, each on the allowlist with its own range limit:

| Address | Name | Values |
|---|---|---|
| E204 | OutputPriority | 0 solar, 1 line, 2 battery before line (SBU) |
| E20F | ChgSourcePriority | 0 solar first, 1 AC first, 2 both, 3 solar only |
| E20A, E205, E001 | MaxChgCurr, IbattLineChgLimit, PvChgCurrSet | total, AC and solar charge current, 0.1 A |
| E021 | BatDischgMaxCurSet | maximum battery discharge current |
| E00F, E01D, E01E, E01F, E020 | discharge cutoff SOC, stop-charge SOC, low SOC alarm, SBU switch SOCs | valid under BMS communication |
| E026 to E04D | timed charge and discharge windows, with their own SOC and voltage stops | hours times 256 plus minutes |
| E21D | MaxLinePower | peak clipping power of the grid; 50 means 500 W |

3. **Commissioning settings**, written once and then checked at every start: E004 battery type, E003 rated voltage, E214, E215, E21B (section 9), and the voltage thresholds E005 to E00E against the pack's own limits (`CANBUS_PROTOCOL.md` section 6.3).

The installed inverter is an Anenji SPI4836M80-300P (owner), one of the four models the manual covers. Its battery cable table lists 85 A rated battery discharge current, 80 A maximum charging current and a 100 A two-pole breaker. Earlier drafts named an SPH6548P, which was wrong. [?] Whether the register table applies to this inverter at all is unverified. [?] Whether it implements the timed windows, peak clipping, E42A BattForGridPowerEn or E42C ZeroExportPower is unknown; verify each before designing around it.

### 10.5 Write policy

- The default is read-only. Writing is a config switch, and every write goes through a fixed allowlist of register addresses with a range per register, as the CAN1 side does for frames.
- The allowlist excludes, at least: the control area (0xDF00 power on/off, 0xDF01 reset, 0xDF02 restore factory setting, 0xDF06 firmware upgrade command), the debug and factory areas (0xDF20 onward, 0xE100 to 0xE145), the online-upgrade entry at 0x0438 to 0x0439, the password registers E202 and E203 except to enter the stored password, and the grid-connection area (0xE400 onward), since a wrong value there can disconnect or damage the installation.
- Settings registers are probably kept in the inverter's non-volatile memory, which wears with each write [I]. Write only when the value changes, read back after writing, and cap writes per register per day. A rule that would change a setting every few seconds belongs in level 1, not here.
- Every write is logged with the old value, the new value and who asked.

## 11. Security

A module can open contactors under load, skip the voltage check, change inverter behaviour and, if section 12 is built, rewrite a pack's protection settings. It sits on a home Wi-Fi network with whatever else is on that network. This section states the threats, a proposal, and the choices left to the owner.

### 11.1 What an intruder could do, worst first

1. Rewrite pack configuration so its protections no longer fit the cells (section 12).
2. Load altered firmware, which removes every software rule in this document.
3. Use the manual override to close two mismatched packs together.
4. Change inverter settings: charge current, voltage thresholds, grid behaviour.
5. Stop packs, which drops the inverter's loads.
6. Read data: state of charge, usage patterns, the Wi-Fi password stored in the chip.

The pack's own BMS still enforces its cell limits against 3, 4 and 5. Against 1 and 2 nothing stands behind the module, so those get the strongest gates.

### 11.2 Proposed access levels

| Level | Allows | Needs |
|---|---|---|
| View | all live data, logs | nothing on the local network, or a login (owner's choice) |
| Operate | Start, Stop, declare a pack switched off, inverter operator settings, network and MQTT settings, `dv_close` and other tuning | login |
| Override | manual override of the voltage check, pack maintenance commands | login, on that pack's own module, plus the presence button pressed within the last minute; maintenance also needs the maintenance switch on |
| Firmware | install a new firmware image | login, the presence button, and an image signed with the owner's key |

The rule behind the table: an action that can reduce safety never happens without a person standing at that pack. It cannot arrive over the interpack link, over MQTT, or from another module's page.

### 11.3 Proposed measures

- No default password. The first setup page makes the owner set one. It is stored as a salted, slow hash. Repeated wrong attempts are delayed.
- Sessions use a random token; every request that changes anything carries a second token so another web page open in the same browser cannot issue it. No cross-origin access.
- Setup access point. WLED's open access point lets anyone in radio range configure a fresh device. Proposal: the access point starts only on a device with no stored network or after the presence button is held at power-on, uses a per-device password printed on the module, and shuts down after ten minutes.
- No outbound connections beyond what is configured: the MQTT broker and a time server, both on the local network. No vendor cloud, no update check.
- MQTT is publish-only by default. Accepting commands is a separate switch, covers Operate actions only, and uses the broker's own username and password.
- Firmware images are signed and the running firmware verifies the signature before accepting an update over the network. USB flashing stays possible for anyone holding the module, who could equally flip the pack's switches.
- The USB console prints logs and accepts no commands.
- Pack side: the CAN1 allowlist (`CANbus-details.md` section 6). The password-free bootloader entry `0x614` stays refused; reflashing a BMS is bench work with a programmer.
- Every Operate, Override and Firmware action is written to a log in flash with the time and the session.

### 11.4 Choices for the owner

- **Is View open?** Open is convenient for a wall display. Closed keeps usage patterns from other devices on the network.
- **Plain HTTP or HTTPS?** On plain HTTP the password and session cross the Wi-Fi network readable by any device that can capture its traffic. HTTPS on a device with no public name means a self-signed certificate and a browser warning on first visit. Proposal: HTTPS, with the certificate fingerprint shown on the USB console.
- **Secure boot and flash encryption?** The ESP32-C6 can refuse unsigned firmware at boot and encrypt its flash, which protects the stored Wi-Fi password and login hash from someone who takes the module. Both are burned into the chip permanently and make development slower. Proposal: develop without them, decide before the modules go into service.
- **Where do the modules sit on the network?** A separate network segment for them and the broker limits who can reach them at all, and costs nothing in the modules.
- **Is the presence button enough for Override, or should the override be a physical switch too?**

## 12. Pack configuration writes

The CAN2 maintenance channel is the only way to read a pack's event log, clear a latched permanent fault, or change stored settings. v0.4 made it physically impossible. This design can allow it, and the question is open: the owner decides how much, command by command.

### 12.1 What the channel does

Full list: `CANBUS_PROTOCOL.md` section 7. Any frame on `0x0CFF00F3`, even an unknown command, puts the pack in service mode and opens its contactors until command `0x00`.

| Group | Commands | Why someone would want it | What can go wrong |
|---|---|---|---|
| Read | `0xC9` log index, `0xCB` dump log record | see why a pack faulted | nothing stored changes |
| Until next reset | `0xC3` balance start, stop and floor | tune balancing for second-life cells | lost at reset; a bad floor bleeds cells low |
| Stored, bounded by the pack | `0xC4` cell charge-voltage limit (pack clamps to 3000 to 4245 mV), `0xC5` precharge threshold, `0xCF` clear the permanent-fault word | charge to a lower voltage for longer cell life; recover a pack that latched a fault | a higher limit shortens life; clearing a fault hides its cause |
| Stored, no safe bound | `0xEC` current-sensor gain (no range check; zero causes a divide fault), `0xD3` protection variant (every threshold changes at once), `0xC6` stored identity, `0xC7` erase the event log | calibrate current against a clamp meter; correct a pack set to the wrong variant | wrong gain corrupts current readings and the protections that use them; a wrong variant lets the pack run outside its cells' limits; an erased log cannot be recovered |
| Power | `0xDC`, `0xDE` | none here | switches off the 12 V output that powers the module |

### 12.2 The three positions

- **A. No transmit path.** Leave the CAN2 transmit line unconnected, as v0.4 did. Nothing can ever be written; the event log stays unreadable; a latched fault means bench work with the Raspberry Pi tool.
- **B. Hardware switch plus firmware rules.** Chosen by the owner: the switch is fitted. Details below.
- **C. Firmware rules only.** Transmit line always connected, protection by login alone. Not proposed: a firmware fault or a stolen password then reaches the pack's stored settings.

### 12.3 Position B

Gates, all required:

1. The maintenance switch. It sits in series with the CAN2 transmit line, and the transceiver's input is pulled to its idle level on the transceiver side. With the switch off there is no electrical path from the microcontroller to the bus. The firmware reads the switch position through the transmit pin itself (3.2).
2. Override-level access on that pack's own module (section 11.2).
3. The pack is in Idle, its contactors are open and its current reads zero on CAN1.
4. The command is on the allowed list and its value is inside the module's own range for it.

Behaviour:

- Outside maintenance mode the CAN2 controller is in listen-only mode whatever the switch says.
- Before any stored value is changed, the module records the pack's current configuration frames (`0x0CFF3EF3`, `0x18FF31F3`) in its log. After the write it waits for the pack to broadcast the new value and shows old and new side by side.
- Leaving maintenance mode always sends `0x00`, then returns the controller to listen-only.
- Run is refused while the switch is on, and the page says so. Normal operation therefore always has the transmit line physically open.
- At least 50 ms between commands [C].

Per-command proposal, each one the owner's call:

| Command | Proposal |
|---|---|
| `0xC9`, `0xCB` read log | allow |
| `0xC3` balance parameters | allow, inside ranges set in config |
| `0xC4` charge-voltage limit | allow, inside a window narrower than the pack's own clamp, set in config |
| `0xCF` clear permanent fault | allow, with the fault word shown and a typed confirmation |
| `0xC5` precharge threshold | owner decides; no present use |
| `0xEC` current gain | allow within a few percent of 10000; zero refused |
| `0xD3` variant | owner decides. If allowed: a build option that is off by default, with the full old and new threshold tables shown |
| `0xC6` identity, `0xC7` erase log | owner decides; no present use |
| `0xDC`, `0xDE` | refuse |

Whatever is chosen, build the read commands first. They need the same gates and prove the path before anything can be changed.

## 13. Web page

Served by every module over Wi-Fi.

- Bank (primary): voltage, current, SOC, the limits reported to the inverter, alarms; inverter state and power flow when the monitoring link is fitted.
- Per pack: voltage, current, SOC, contactor state, faults, the connect decision and its reason, the bus state as this module sees it, CAN1 data age.
- Cell view: 14 cell-group voltages per pack as bars with the highest and lowest marked, spread in mV, 14 temperatures, and the age of that pack's CAN2 data.
- Link health: CAN1, CAN2, the interpack link per peer, the inverter links, with the last frame sent to the inverter.
- Controls by access level (section 11.2): Start and Stop per pack, declare a pack switched off, inverter settings, config (link address, pack count, per-pack capacity, `dv_close`, margin, stale limit, network, MQTT), and on the pack's own module the override and maintenance pages.
- Network setup follows the WLED pattern with the changes in 11.3. With no network stored, the module runs its own access point and serves a setup page. Once a network is stored it joins that network and the access point stays off. Advertise a local name per module.

## 14. Test plan

1. Host unit tests for `decode`, `bank`, `safety`, and the `link`, `pylon` and `modbus` framing. Decoder test vectors are generated from the Python reference (`vanguard.decoder`, `vanguard.simulator`) and checked in, so both implementations are held to the same answers.
2. Loopback: Pylontech output decoded by an independent script that follows the protocol document. Modbus master against a fake slave that checks CRC and the error codes in 10.3. Two modules on a bench talking over the interpack link with simulated packs, including a cut wire and a module reset in every bus state.
3. Bench with one real pack, its power terminals disconnected from the bus. Check the keep-alive timing, Idle after reset, contactor closing in Run and opening when `0x105` stops, complete cell sets on CAN2, and that the CAN2 transmit line is dead with the maintenance switch off. Measure output-side voltage with the pack open and a supply on its terminals (section 6).
4. Ground measurements from 3.3, on both packs, before any RS485 wire joins two modules.
5. Bench against the real inverter, no battery connected, with pack values injected through a firmware test mode. Confirm inverter registers 0x112 to 0x11B show the primary's values and limit changes are obeyed. Confirm the inverter stops when the primary goes silent.
6. One real pack on the inverter, fused. Then two, each fused, with `dv_close` set from measurement. Switch each pack off in turn under light load and confirm the other carries on.
7. Security checks: every control refused without its level; the override and maintenance pages refused from another module and without the presence button; an unsigned firmware image refused.

## 15. Phases

1. Pack protocol from firmware: done. CAN at 500 kbit/s confirmed on a live pack; the remaining checks are in `CANBUS_PROTOCOL.md` section 10.
2. Python decoder and simulator: built. They supply the test vectors.
3. Build one module. `can1`, `can2`, `decode`, Wi-Fi setup, login, and a read-only page showing one pack and all its cells.
4. Control task and the single-pack connect path. Bench with one pack.
5. Second module, interpack link, the full connect check, aggregation, safety. Bench with two packs.
6. Pylontech RS485 and the bench against the inverter. Real packs, one then two.
7. Modbus monitoring link and MQTT. Inverter settings writes after that.
8. Maintenance mode, read commands first.
9. Charge-mode switching for balancing.

## 16. Decisions for the owner

Hardware and pack:

1. Which connector pin is the enable input, and its active level (`CANbus-details.md` section 3).
2. Is each pack's signal ground tied to its negative terminal, and on which side of the shunt (3.3).
3. Does output-side voltage read the bus with the pack open (section 6).
4. Which pack closes first when both are eligible (section 6), and the `dv_close` value after measurement.
5. Usable capacity per pack for SOC weighting. The nameplate says 67.5 Ah, the firmware tables say 73 Ah or more, and the Club Car diagnostic screen says 54 Ah (`CANBUS_PROTOCOL.md` appendix C).

Inverter:

6. Decided by the manual: the BMS port (RS485-2/CAN) and the monitoring port (RS485-1) are separate sockets. Still open: what the inverter does when BMS communication stops (8.2).
7. Decided: the follower's second RS485 port is unused (section 4).
8. Inverter monitoring by the modules, or by SolarAssistant on that port with the modules publishing battery data only (10.1).
9. Where rules by time and state of charge live: Home Assistant through MQTT, or the module (10.1).
10. Which inverter settings go on the write allowlist (10.4), and whether peak clipping (E21D) works on this inverter.

Security and configuration:

11. The five choices in 11.4: open View, HTTPS, secure boot and flash encryption, network placement, and whether override needs a physical switch.
12. Pack configuration writes: position B is chosen (12.2). Still open: the per-command table (12.3).
