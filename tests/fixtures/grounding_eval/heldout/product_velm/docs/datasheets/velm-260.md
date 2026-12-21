# Velm 260 - data sheet

Humidity controller for walk-in cases, vault rooms and groups of connected cases. Halvern Works, document HD-260,
revision 3, July 2025.

## At a glance

| Property | Value |
|---|---|
| Order number | HV-260-00 |
| Case volume | up to 5.5 m³, or up to six connected cases with the same total |
| Set range | 25 to 75 % RH |
| Control accuracy | ±1.5 % RH after settling |
| Air flow | 74 m³/h |
| Water tank | 6.5 L, fixed, with drain tap |
| Noise at 1 m | 41 dB(A) |
| Dimensions (W × H × D) | 482 × 640 × 310 mm |
| Weight, tank empty | 23.5 kg |

## Electrical

| Property | Value |
|---|---|
| Supply | 100 to 240 V AC, 50/60 Hz, internal power supply |
| Power, typical | 58 W |
| Power, peak | 140 W |
| Connector | appliance inlet with switch and fuse (T 2 A) |
| Interfaces | RS-485 (19,200 baud, 8N1), Ethernet 10/100 |
| Relay outputs | 2 change-over contacts, 30 V DC, 2 A |

## Environment

| Property | Value |
|---|---|
| Operating temperature | 5 to 38 °C |
| Storage temperature | -10 to 50 °C, tank drained, cartridges removed |
| Protection class | IP42 |

## Construction

The 260 stands on the floor on four castors, two of them with brakes. It cannot be hung on a wall. Two MC-9 cartridges work
in turn: while one gives off or takes up moisture, the other recovers. This is why the 260 has no recovery pause.

## Logging

The controller stores 240,000 readings in a ring buffer. Interval and access are the same as for the Velm 230.

## Sensors

Two probes with 5 m cables are included. The controller regulates on the average of both. If the two differ by more than
5 % RH for half an hour, it reports a fault and continues with the more cautious one.

## Night mode

Between two programmable times the fans are limited to their lowest step. In vault rooms there is rarely a reason for it.

## In the box

- Controller with two membrane cartridges MC-9 fitted
- Two probes with 5 m cables
- Hose set, 4 m, with distributor for two cases
- Mains lead (please state the country when ordering)
- Commissioning record, to be filled in and kept
