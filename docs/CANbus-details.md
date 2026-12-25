# CAN bus details for the pack communication module

What a pack's module needs to know about that pack's two CAN buses, their connector pins, and safe transmitting. The module is a Seeed XIAO ESP32-C6 with two SN65HVD230 CAN transceivers, one per bus, powered from the pack's switched 12 V output. One module serves one pack.

## 0. References

- Frame layouts: [`../CANBUS_PROTOCOL.md`](../CANBUS_PROTOCOL.md).
- Pinouts: [`../analysis/hardware_connectors.md`](../analysis/hardware_connectors.md).
- The module, the links between modules and to the inverter, security: [`SPEC-inverter-bridge.md`](SPEC-inverter-bridge.md).

Tags: [C] confirmed in firmware, [I] inferred, [?] unknown.

## 1. Two buses

As labeled on the pack's BMS 20-pin connector.

| Bus | Pin(s) | IDs | Carries | Module role |
|---|---|---|---|---|
| CAN1, vehicle | 15 CAN11H, 16 CAN11L | 11-bit | keep-alive and control (host to pack); current, limits, status, voltages, SOC, cell and temperature extremes, faults | transmit and receive |
| CAN2, maintenance | 4 CANH, 5 CANL | 29-bit J1939-style, source address `0xF3` | per-cell voltages, temperatures, input and output state, status words; `0x0CFF00F3` maintenance commands | listen only; transmit only in maintenance mode, if that is built (section 5) |

- Classic CAN, 500 kbit/s, confirmed on a live pack: the Raspberry Pi bench tool (`bridge/`, bitrate 500000) exchanges frames with it.
- The pack broadcasts all data unrequested [C].
- Only CAN1 `0x105` has a timeout [C].
- CAN1 frames carry no source address, so one pack per bus [I].
- The ESP32-C6 has two classic-CAN (TWAI) controllers, one for each bus of the pack. Both buses are received continuously. Pin allocation: [`SPEC-inverter-bridge.md`](SPEC-inverter-bridge.md) section 3.2.
- Both transceivers share the module's ground, which is the pack's signal ground, pin 6 or 14. The vehicle harness has no signal ground on this connector, so the module's ground wire is required. No isolation is needed on the CAN side.
- Measure CANH to CANL at the pack with everything off before deciding termination. The pack may already terminate [?], and the SN65HVD230 boards normally carry their own 120 Ω resistor [I]. A bus needs two.

## 2. Keep-alive and contactors (CAN1)

- The host sends `0x105` every 100 ms. The pack closes its own contactors after precharge and voltage checks [C].
- About 1 s without `0x105` drops the three auxiliary outputs and opens the contactors [C]. This is the fail-safe: a crashed or rebooting module opens its pack's contactors. Never send `0x105` from an interrupt or timer that outlives a hung main loop.
- `0x105` D1 bit 2 stretches the timeout to about 20 minutes [C]. Leave it clear.
- About 5 minutes without `0x105` puts the pack to sleep [C/I].

## 3. Hardware inputs and outputs seen on CAN

No CAN command reads, overrides or emulates inputs RB11 to RB14 [C]. The physical enable input stays required.

| Signal | Pins | On CAN | Notes |
|---|---|---|---|
| Inputs RB11 to RB14 | four of 1 ESTP, 7 CEN, 12 EN12V, 13 DEN [?] | CAN2 `0x0CF096F3` B6 high nibble: bit 7 RB13, bit 6 RB11, bit 5 RB12, bit 4 RB14; set = pin low [C]. CAN1 `0x113` B2 bits 0-1: RB13, RB14 [C] | RB12 is the master enable: active low, gates contactor closing, release forces sleep [C]. Owner: grounding the enable pin wakes and runs the pack. RB11 selects which fault word records imbalance [C]. RB13 and RB14 are only reported [C] |
| Auxiliary outputs RA3, RA4, RD3 | three of 8 ALOUT, 10 FATOUT, 19 FUOUT [?] | set by `0x105` D0 bit 6 (RA3), bit 4 (RA4), bit 2 (RD3); echoed in `0x113` and `0x0CF096F3` B7 bits 1-3 [C] | Club Car's diagnostic screen calls them MCU, VCM and DC-DC power [I]. Leave unwired; keep the bits 0 |
| Board-on outputs RC13, RC0, RD12 | 3 12VOUT [I] | `0x0CF096F3` B7 bit 4 [C] | off while the pack sleeps; cleared by maintenance commands `0xDC`, `0xDE` [C] |

Input mapping test:

1. Pack awake, nothing connected: meter pins 1, 7, 12, 13 against pack ground. Near 5 V or 12 V is a pull-up; assert by grounding. Near 0 V: assert with 12 V through about 1 kΩ.
2. Assert one pin at a time; note which `0x0CF096F3` B6 bit changes. The pin whose release sleeps the pack is RB12.

## 4. Powering the module from 12VOUT

The module loses power whenever its pack sleeps and cannot wake it. Therefore:

- Never send `0x515` with D0 bits 5:4 non-zero; the pack sleeps 500 ms later [C].
- Send `0x105` whenever the module runs (section 2).
- Refuse maintenance commands `0xDC` and `0xDE`; they switch the board-on outputs off [C].
- A maintained switch from the enable pin to pack ground turns pack and module on and off. Switching off cuts module power instantly: keep no persistent writes pending, or add a hold-up capacitor with power-loss detection.
- Confirm 12VOUT stays on with the contactors open. The module's draw is insignificant against it (owner).

### Wake failures

Releasing the enable input arms wake sources before sleep, so closing the switch wakes the pack. Two cases skip arming [C, untested on hardware]:

1. The board boots (battery reconnected, board reset) with the enable input released. Only a reset ends that sleep.
2. State of charge is at or below 4.9 % at sleep. Only a reset wakes it. This is a protection.

Recover with a reset. Pin 17 (RESET) is probably the microcontroller reset, active low [I]. Measure it first; expect 3.3 to 5 V with the pack awake. If confirmed, fit a momentary push button from pin 17 to ground. Never apply 12 V. A reset shows on CAN1 as the `0x111` B7 rolling counter restarting at 0 [C].

## 5. Transmitting on the maintenance bus (CAN2)

The module has a CAN controller on CAN2, so transmitting is possible. Whether to build it, and which commands to allow, is the owner's decision; the options and the proposal are in [`SPEC-inverter-bridge.md`](SPEC-inverter-bridge.md) section 12. This section holds the bus-level facts and the wiring.

What transmitting risks:

- Any `0x0CFF00F3` frame, even an unknown command, enters service mode and drops the contactors until command `0x00` or a fault reset [C]. Under inverter load, that is a hard disconnect.
- Lasting changes: `0xC7` erases the event log; `0xD3` switches all protection thresholds to another variant; `0xEC` with a wrong gain corrupts current readings and the protections using them; `0xC6` changes stored identity [C].

Wiring (the owner has chosen to fit the switch):

1. A maintained maintenance switch sits in series between the microcontroller's CAN2 transmit pin and the transceiver's input. A pull-up on the transceiver side holds the input at its idle level when the switch is off. Off means no electrical path to the bus, through boot, crashes and normal operation.
2. No sense wire is needed. Outside maintenance mode the firmware holds the transmit pin as an input with its weak pull-down on: high means the switch is on, low means off ([`SPEC-inverter-bridge.md`](SPEC-inverter-bridge.md) section 3.2).
3. The SN65HVD230's own mode pin could silence the driver, but these boards tie it to ground through a resistor [I], so using it means modifying the board. The series switch needs no modification.

Firmware rules, in brief (full list in the spec): the controller stays in listen-only mode outside maintenance mode; maintenance mode refuses entry while the contactors are closed or current flows (CAN1 `0x112`); exit always sends command `0x00`, then returns to listen-only; the module refuses to let the pack run while the switch is on; at least 50 ms between commands [C].

## 6. CAN1 transmit allowlist

The firmware sends only frames on a fixed list: standard 11-bit frames, DLC 8, no remote frames, `0x105` only. Never `0x515` (section 4). Keep `0x614`, the password-free bootloader entry, refused.

The check is made on the exact bytes handed to the CAN driver, in one function that every transmit passes through, as `bridge/src/vanguard_bridge/txgate.py` does in the bench tool.

## 7. Open items

- Pin mapping and active levels for RB11 to RB14 (section 3).
- Auxiliary output mapping: set one `0x105` D0 bit at a time and meter pins 8, 10, 19; use a 12 V test lamp or 1 kΩ pull-up if open-drain.
- Pin 11 (12V): function unknown; not the contactor supply (owner). Meter it asleep and awake; check continuity to the board's `5v`, `12vout` and contactor 12 V pins.
- RESET pin level (section 4).
- Termination on each bus (section 1).
- Whether each pack's signal ground is continuous with its negative terminal, and on which side of the current shunt (spec section 3.3).
