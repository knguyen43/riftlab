"""Build the actor-local CPython extension using the active interpreter's C++ toolchain."""
from pathlib import Path
import sys
from setuptools import Extension, setup

folder = Path(__file__).resolve().parent
if __name__ == '__main__':
    setup(name='riftlab-rune-scan', ext_modules=[
        Extension('_rune_scan', [str(folder/'scan.cpp')], language='c++')],
        script_args=['build_ext', '--build-lib', str(folder),
                     '--build-temp', str(folder/'build')])
