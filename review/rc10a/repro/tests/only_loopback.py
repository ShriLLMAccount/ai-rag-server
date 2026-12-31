"""Runs a command in a network namespace of its own in which only 127.0.0.1 exists: no test can reach another computer, whatever language it is written in.

Run: unshare -n python only_loopback.py COMMAND ...      (as root; ``unshare -rn`` as a user, then tests that look at file owners can differ)
"""
import fcntl
import os
import socket
import struct
import sys

with socket.socket() as s:
    fcntl.ioctl(s, 0x8914, struct.pack("16sH14s", b"lo", 1 | 8 | 64, b""))  # SIOCSIFFLAGS: IFF_UP
os.execvp(sys.argv[1], sys.argv[1:])
