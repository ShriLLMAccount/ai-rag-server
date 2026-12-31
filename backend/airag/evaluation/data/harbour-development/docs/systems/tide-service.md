# Tide service

The tide service reads the water level every 5 minutes from two sensors, `LVL-A` at East 1 and `LVL-B` at North 2.
If the two differ by more than 30 centimetres, it reports error `TS-207` and shows the lower value.

`TS-101` means that a sensor has not answered for 20 minutes.
The readings are kept for 400 days.
