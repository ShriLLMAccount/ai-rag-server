# Velm 210 - data sheet

Humidity controller for small closed display cases. Halvern Works, document HD-210, revision 7, June 2025.

The Velm 210 keeps the relative humidity in a closed case at a set value. It moves case air through a hose loop, past a
membrane cartridge that either gives off or takes up moisture, and back. There is no open water surface and no compressor.

## At a glance

| Property | Value |
|---|---|
| Order number | HV-210-00 |
| Case volume | up to 0.8 m³ |
| Set range | 35 to 65 % RH |
| Control accuracy | ±2.5 % RH after settling |
| Air flow | 11 m³/h |
| Water tank | 0.9 L, removable |
| Noise at 1 m | 27 dB(A) |
| Dimensions (W × H × D) | 214 × 160 × 78 mm |
| Weight, tank empty | 2.1 kg |

## Electrical

| Property | Value |
|---|---|
| Supply | 24 V DC, ±10 % |
| Power, typical | 14 W |
| Power, peak | 31 W |
| Connector | two-pole screw terminal, polarity protected |
| Serial interface | RS-485, 19,200 baud, 8N1 |
| Expansion slot | 1, for relay module RM-2 |

## Environment

| Property | Value |
|---|---|
| Operating temperature | 8 to 34 °C |
| Storage temperature | -10 to 50 °C, tank and cartridge removed |
| Protection class | IP30 |

## Sensor

The probe is a combined humidity and temperature sensor in a slotted sleeve, 9 mm in diameter, on a 1.5 m cable. It plugs
into the socket marked P1. Put it where the objects are, not next to the inlet hose. The probe is calibrated at the factory
and remembers its own correction values, so probes can be swapped between controllers without any adjustment.

## Operation

A four-digit display shows the measured humidity. Two buttons change the set value in steps of 0.5 % RH. Holding both
buttons for four seconds locks the panel; doing the same again unlocks it.

If the measured value stays more than 6 % RH away from the set value for an hour, the display starts to blink. Fault codes
are listed in the troubleshooting guide.

## In the box

- Controller with membrane cartridge MC-2 fitted
- Probe with 1.5 m cable
- Two silicone hoses, 1 m each, with end pieces
- Wall bracket WB-1 with screws
- Funnel and quick guide

The power supply is not included. See the compatibility list for suitable ones.

## Notes

- For cases with more than two door openings per day, choose a controller one size larger.
- The volume above assumes a case that exchanges its air less than 0.4 times per day.
