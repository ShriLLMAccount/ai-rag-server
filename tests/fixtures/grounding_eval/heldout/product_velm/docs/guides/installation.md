# Velm installation guide

For Velm 210, 210L, 230 and 260. Document HG-01, revision 11.

Read this guide to the end before you drill holes. It takes ten minutes, and the holes are permanent.

## 1. Tools

Drill, spirit level, a set of hex keys, a torque screwdriver, a sharp knife for the hoses, a cloth. For the 260: a second
person.

## 2. Unpacking

- Check the shock indicator on the carton. If it is red, take a photograph before opening.
- If the goods were carried or stored below 5 °C, leave the closed carton at room temperature for 3 hours before connecting
  the supply. Otherwise moisture settles on the electronics.
- Keep the carton. The warranty department only accepts units in their original packaging.

## 3. Choosing the place

The controller may stand below, beside or behind the case, but not above it: water always finds a way down.

| Model | Mounting | Longest hose per direction | Free space at the back |
|---|---|---|---|
| 210 | wall or shelf | 1.8 m | 60 mm |
| 210L | wall or shelf | 1.2 m | 90 mm |
| 230 | wall or floor stand | 4 m | 60 mm |
| 260 | floor, on castors | 9 m | 150 mm |

Longer hoses do not break anything, but the stated accuracy no longer applies.

## 4. Mounting the bracket

1. Hold the bracket against the wall, level it and mark the holes.
2. Use plugs that suit the wall. The ones supplied are for concrete and solid brick.
3. Tighten the bracket screws to 1.2 N·m. If they are any tighter, the bracket bends and the unit rattles.
4. Hang the controller in the bracket and push down until it clicks.

On the 210L, put the rubber washers between the bracket and the wall.

## 5. Hoses and probe

- Cut the hoses to length. Avoid loops, water collects in them.
- Inlet and outlet belong at opposite ends of the case.
- Fix the probe close to the objects, at least 200 mm away from the outlet.
- Seal the cable passage with the grey putty.

## 6. Water

Use distilled or fully demineralised water with a conductivity below 15 µS/cm. Fill the tank up to the line. Do not add
disinfectant or perfume. The membrane absorbs both and gives them back for months.

## 7. Supply

Connect the supply last. The 210, 210L and 230 need 24 V DC. The 260 is plugged directly into the mains.

After switching on, the display counts down from 90 while the fan and the heater test themselves.

## 8. Commissioning

1. Set the humidity that the conservator has asked for.
2. Close the case and leave it vacant while the controller regulates for 36 hours.
3. Compare the reading with an independent hygrometer.
4. If the difference is below 3 % RH, the case may be filled. If not, look for leaks first and suspect the probe last.

## 9. Serial connection

Up to 30 controllers share one RS-485 line. The factory address is 17; give each one its own address before connecting a
second. Terminate both ends of the line with 120 ohms.

| Request | Answer |
|---|---|
| `ID?` | model and firmware |
| `RH?` | measured humidity |
| `SP?` / `SP=52.0` | read or change the set value |
| `FLT?` | active fault code or `0` |

A sample script is in the `tools` folder.

## 10. Handing over

Fill in the commissioning record. Show the person in charge how to fill the tank and what a blinking display means, and give
them the troubleshooting guide.
