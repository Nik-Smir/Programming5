"""
Сборка Pybind11-модуля external_sort_cpp.

Использование:
    pip install pybind11
    python setup.py build_ext --inplace
или
    pip install .
"""

from setuptools import setup, Extension
import pybind11
import sys
import os

ext = Extension(
    name="external_sort_cpp",
    sources=["external_sort.cpp"],
    include_dirs=[pybind11.get_include()],
    define_macros=[("PYBIND11_MODULE", None)],
    extra_compile_args=[
        "-O3", "-std=c++17",
        "-fvisibility=hidden",
    ] if sys.platform != "win32" else [
        "/O2", "/std:c++17",
    ],
    language="c++",
)

# Линковка с filesystem для старых GCC
if sys.platform.startswith("linux"):
    import subprocess, re
    try:
        r = subprocess.check_output(["gcc", "--version"]).decode()
        ver = tuple(int(x) for x in re.search(r"(\d+\.\d+\.\d+)", r).group(1).split("."))
        if ver < (9, 0, 0):
            ext.extra_link_args = ["-lstdc++fs"]
    except Exception:
        pass

setup(
    name="external_sort_cpp",
    version="1.0.0",
    description="C++ external sort via Pybind11 (plant monitoring)",
    ext_modules=[ext],
    python_requires=">=3.8",
    install_requires=["pybind11>=2.10"],
)
