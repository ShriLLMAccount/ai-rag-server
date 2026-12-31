# Installing Tidegate on the harbour server

*Written for version 2.1.0, November 2024. Later changes are listed only in the changelog.*

## 1. Machine

Tidegate runs on the small server in the terminal basement. It needs 512 MB of memory and 2 GB of disk space. No graphics card and no internet connection are needed; the tide service runs in the same local network.

## 2. User and folders

Create a user called `tidegate` without a login shell. Put the program into `/opt/tidegate` and give the user write access to `plans` and `logs` only. Do not run the program as root.

## 3. First start

```
sudo -u tidegate python3 -m tidegate.cli serve
```

The service listens on port 8400. Open the address in a browser on the same machine. You should see an empty plan.

## 4. Start at boot

Install the unit file `tidegate.service` and enable it:

```
sudo systemctl enable --now tidegate
```

The unit restarts the program 10 seconds after a crash, but at most five times in ten minutes.

## 5. Nightly job

At 03:40 a timer plans the next seven days. If the tide table is missing, the job stops with exit code 2 and writes a line to the log. It does not send an e-mail; look at the log every morning.

## 6. Update

1. Stop the service.
2. Copy the folder `/opt/tidegate` to `/opt/tidegate.old`.
3. Unpack the new version.
4. Run `python3 -m tidegate.cli check` for tomorrow.
5. Start the service.

To go back, stop the service, rename the folders and start again. Plans written by a newer version can be read by an older one as long as the first number of the version is the same.

## 7. Screens in the waiting halls

The screens are small computers that open the page `/board` in full-screen mode. They are switched off by a timer at 22:15 and on again at 05:30. If a screen stays black, pull the plug, wait ten seconds and plug it in again.

## 8. What not to do

- Do not edit a plan file by hand while the service is running.
- Do not delete the tide table of the old year before 7 January.
- Do not open the port in the firewall.
