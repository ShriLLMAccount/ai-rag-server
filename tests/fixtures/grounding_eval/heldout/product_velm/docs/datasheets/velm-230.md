# Velm 230 - data sheet

Humidity controller for large display cases and archive cabinets. Halvern Works, document HD-230, revision 9, July 2025.

## At a glance

| Property | Value |
|---|---|
| Order number | HV-230-00 |
| Case volume | up to 2.2 m³ |
| Set range | 30 to 70 % RH |
| Control accuracy | ±1.8 % RH after settling |
| Air flow | 29 m³/h |
| Water tank | 2.4 L, removable |
| Noise at 1 m | 33 dB(A), 26 dB(A) in night mode |
| Dimensions (W × H × D) | 348 × 262 × 121 mm |
| Weight, tank empty | 4.7 kg |

## Electrical

| Property | Value |
|---|---|
| Supply | 24 V DC, ±10 % |
| Power, typical | 29 W |
| Power, peak | 66 W |
| Connector | lockable three-pole plug, mating part included |
| Interfaces | RS-485 (19,200 baud, 8N1), Ethernet 10/100 |
| Relay output | 1 change-over contact, 30 V DC, 2 A |

## Environment

| Property | Value |
|---|---|
| Operating temperature | 5 to 36 °C |
| Storage temperature | -10 to 50 °C, tank and cartridge removed |
| Protection class | IP32 |

## Logging

The controller stores 51,840 readings in a ring buffer. One reading holds the time, humidity, temperature and set value.
When the buffer is full the oldest readings are overwritten. The logging interval can be set between 1 and 60 minutes; the
factory setting depends on the firmware, see the release notes.

The log can be read over RS-485 or downloaded as a table from the built-in web page.

The clock is buffered and keeps running for about 12 days without supply. After that, the time has to be set again, and
readings taken before that carry a question mark in the table.

## Sensor

One probe with a 2 m cable is included. A second probe can be connected to socket P2 for monitoring only; the controller
regulates on P1.

## Night mode

Between two programmable times the fan is limited to its lowest step. Regulation gets slower but keeps working. Do not use
night mode in the first week after installation.

## In the box

- Controller with membrane cartridge MC-5 fitted
- Probe with 2 m cable
- Two reinforced hoses, 2 m each
- Wall bracket WB-4 with screws
- Mating plug for the supply
- Quick guide

The power supply and the floor stand are sold separately.
