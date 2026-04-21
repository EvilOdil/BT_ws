"""Compatibility shim.

This project is configured in `pyproject.toml` (PEP 621). Keeping a tiny
`setup.py` helps older tooling, but modern pip/setuptools will still use the
PEP 660 editable install hooks.
"""

from setuptools import setup


if __name__ == "__main__":
	setup()

