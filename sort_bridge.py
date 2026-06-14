"""
sort_bridge.py
Мост между GUI и модулями сортировки (Python + C++ via Pybind11).

C++ вызывается в отдельном потоке — GUI не замерзает.
stderr C++ идёт в sys.__stderr__ (консоль), не в TextRedirector.
"""

import sys
import os

_cpp_available = False
_cpp_module = None


def try_load_cpp():
    global _cpp_available, _cpp_module
    try:
        import external_sort_cpp as m
        _cpp_module = m
        _cpp_available = True
        print("[Bridge] C++ module loaded OK", file=sys.__stderr__)
    except ImportError as e:
        print(f"[Bridge] C++ module not available: {e}", file=sys.__stderr__)


try_load_cpp()


def is_cpp_available() -> bool:
    return _cpp_available


def run_sort(input_path: str,
             output_path: str,
             key_name: str,
             use_cpp: bool = True,
             memory_limit_ratio: float = 0.10,
             reverse: bool = False,
             progress_callback=None) -> dict:
    """
    Запуск сортировки. Всегда безопасен для вызова из потока.
    Возвращает dict с метриками.
    """
    if use_cpp and _cpp_available:
        return _run_cpp(input_path, output_path, key_name, memory_limit_ratio, reverse)
    else:
        return _run_python(input_path, output_path, key_name, memory_limit_ratio, reverse)


def _run_cpp(input_path, output_path, key_name, mem_ratio, reverse) -> dict:
    # C++ пишет прогресс в stderr — пусть идёт в настоящий stderr (консоль),
    # не в TextRedirector, чтобы не было гонки с Tk.
    old_err = sys.stderr
    sys.stderr = sys.__stderr__
    try:
        metrics = _cpp_module.external_sort_cpp(
            input_path, output_path, key_name, mem_ratio, reverse
        )
        return metrics.to_dict()
    finally:
        sys.stderr = old_err


def _run_python(input_path, output_path, key_name, mem_ratio, reverse) -> dict:
    from external_sort import external_sort
    return external_sort(input_path, output_path, key_name, mem_ratio, reverse)


def verify(output_path: str,
           key_name: str,
           n_head: int = 10,
           n_tail: int = 10,
           reverse: bool = False):
    from external_sort import verify_sort
    return verify_sort(output_path, key_name, n_head, n_tail, reverse)