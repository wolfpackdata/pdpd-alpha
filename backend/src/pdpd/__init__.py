"""pdpd backend package.

The application scaffold plus the data-directory + port seam (spec 07): all mutable
state lives under one overridable data directory, every listener under one overridable
port set, resolved per-process only. An instance *is* its (data dir, port set) pair.
"""

__version__ = "0.0.0"
