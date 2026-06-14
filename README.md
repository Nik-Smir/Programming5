
### 1. Сборка C++-модуля (Pybind11)

```bash
python setup.py build_ext --inplace
```

Альтернатива через CMake:
```bash
mkdir build && cd build
cmake .. -DPYBIND11_VIA_PIP=ON
cmake --build . --config Release
cp external_sort_cpp*.so ..   # скопировать рядом с gui.py
```