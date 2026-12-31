#!/bin/sh
# AIRAG_SRC=/path/to/source PY=/path/to/python ./run.sh SCRIPT.py [arguments]     T: seconds until it is ended (its servers are ended with it)
exec timeout -k 15 -s INT "${T:-110}" "${PY:-python3}" "$@"
