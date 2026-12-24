# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""SigMF-style metadata (core namespace 1.0.0 plus a 'sounder:' namespace) for every run."""
import json
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import scipy


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def software_versions():
    v = {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__}
    try:
        import SoapySDR
        v |= {"soapysdr_api": SoapySDR.getAPIVersion(), "soapysdr_lib": SoapySDR.getLibVersion()}
    except ImportError:
        v["soapysdr"] = "not installed"
    try:
        repo = Path(__file__).resolve().parent.parent
        rev = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=repo,
                             capture_output=True, text=True, timeout=5).stdout.strip()
        v["git"] = rev or "unknown"
    except (OSError, subprocess.SubprocessError):
        v["git"] = "unknown"
    return v


def write_meta(path, *, sample_rate, center_freq, start_time, description, sounder, hw="",
               dataset=None, annotations=()):
    meta = {
        "global": {
            "core:datatype": "cf32_le",
            "core:sample_rate": sample_rate,
            "core:version": "1.0.0",
            "core:description": description,
            "core:recorder": "sounder.tx",
            "core:hw": hw,
            "core:host": platform.node(),
            **({"core:dataset": dataset} if dataset else {}),
            "sounder:software": software_versions(),
            **{f"sounder:{k}": v for k, v in sounder.items()},
        },
        "captures": [{"core:sample_start": 0, "core:frequency": center_freq, "core:datetime": start_time}],
        "annotations": list(annotations),
    }
    Path(path).write_text(json.dumps(meta, indent=2, default=_jsonable) + "\n")


def _jsonable(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))
