# Velm firmware release notes

One firmware file serves the whole family; the controller picks what it needs. Copy `velm_fw.hbin` to an empty memory
stick, plug it in while the controller is running, and wait for `donE` on the display. Settings are kept unless a note below
says otherwise. Going back to an older version is possible but resets all settings.

## 3.6.1 - 2 September 2025

- Fixed: web page of the 230 showed the set value of the second probe, which has none.
- Fixed: wrong day of the week in the log table after the clock had been set by hand.
- Known issue: with more than 24 controllers on a line, `FLT?` may answer late. The fix is planned for 3.7.0.

## 3.6.0 - 21 July 2025

- New web page with a chart of the last 14 days (230, 260).
- New: relay outputs can follow the night mode.
- The program no longer fits into the memory of the Velm 210 and 210L. Both stay on 3.5.4, which will continue to receive
  corrections if necessary.
- Needs boot loader 1.8 or later. The update to 3.5.0 installed it.

## 3.5.4 - 6 May 2025

- Fixed: display stayed dark after unlocking the panel at the same moment as a fault.
- Texts on the web page corrected.

## 3.5.2 - 12 February 2025

- Fixed: fault E-27 was reported for no reason when the cartridge had been changed while the controller was switched on.
- Fixed: set value could be moved outside the range over RS-485.

## 3.5.0 - 9 January 2025

- Installs boot loader 1.8. The update takes about 7 minutes. Do not disconnect the supply.
- Probe values are now averaged over 20 seconds instead of 5.

## 3.4.0 - 17 September 2024

- New: seasonal drift. The set value can follow a yearly curve of up to ±5 % RH. Off by default.
- Factory setting of the logging interval changed from 10 minutes to 5 minutes. Controllers already in use keep their
  setting.

## 3.3.0 - 28 March 2024

- Velm 230: the second level switch is evaluated, so the external water tank can be used.
- Velm 260: cartridge change-over is quieter.
- Fault codes E-31 and E-33 are now told apart. Before, both appeared as E-30.

## 3.2.1 - 8 November 2023

- Fixed: clock ran 40 seconds per week too fast (230, 260).

## 3.2.0 - 3 October 2023

- First version for the Velm 260.
- Night mode for 230 and 260.

## 3.1.0 - 14 April 2023

- Panel lock.
- Display brightness in five steps.

Older versions are no longer documented. If a controller still reports a version starting with 2, contact support before
updating, because the file format has changed.
