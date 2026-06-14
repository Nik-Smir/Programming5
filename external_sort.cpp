/*
 * external_sort.cpp
 * Внешняя сортировка CSV-файла мониторинга растений.
 * Компиляция (standalone):
 *   g++ -O2 -std=c++17 -o external_sort external_sort.cpp
 * Компиляция как Pybind11-модуль — см. CMakeLists.txt / setup.py
 *
 * Алгоритм:
 *   1. Split phase: читаем блок ≤ chunk_size, сортируем, пишем run-файл
 *   2. Merge phase: K-way merge через priority_queue
 */

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <queue>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

#ifdef PYBIND11_MODULE
#  include <pybind11/pybind11.h>
#  include <pybind11/stl.h>
namespace py = pybind11;
#endif

namespace fs = std::filesystem;

// ── Структура строки ──────────────────────────────────────────────────────────
struct PlantRow {
    std::string plant_name;   // 0
    int         humidity;     // 1
    double      soil_acidity; // 2
    float       conductivity; // 3
    bool        co2_exceeded; // 4

    static PlantRow parse(const std::string& line) {
        PlantRow r{};
        std::istringstream ss(line);
        std::string tok;

        auto next = [&]() -> std::string {
            if (!std::getline(ss, tok, ',')) tok = "";
            // trim CR
            while (!tok.empty() && (tok.back() == '\r' || tok.back() == '\n'))
                tok.pop_back();
            return tok;
        };

        r.plant_name   = next();
        r.humidity     = std::stoi(next());
        r.soil_acidity = std::stod(next());
        r.conductivity = std::stof(next());
        std::string bv = next();
        r.co2_exceeded = (bv == "True" || bv == "true" || bv == "1");
        return r;
    }

    std::string to_csv() const {
        std::ostringstream ss;
        ss << plant_name   << ','
           << humidity     << ','
           << soil_acidity << ','
           << conductivity << ','
           << (co2_exceeded ? "True" : "False");
        return ss.str();
    }
};

// ── Ключ сортировки ───────────────────────────────────────────────────────────
enum class SortKey { PLANT_NAME, HUMIDITY, SOIL_ACIDITY, CONDUCTIVITY, CO2_EXCEEDED };

SortKey parse_key(const std::string& s) {
    if (s == "plant_name")   return SortKey::PLANT_NAME;
    if (s == "humidity")     return SortKey::HUMIDITY;
    if (s == "soil_acidity") return SortKey::SOIL_ACIDITY;
    if (s == "conductivity") return SortKey::CONDUCTIVITY;
    if (s == "co2_exceeded") return SortKey::CO2_EXCEEDED;
    throw std::invalid_argument("Unknown sort key: " + s);
}

auto make_comparator(SortKey key, bool reverse) {
    return [key, reverse](const PlantRow& a, const PlantRow& b) -> bool {
        bool less_val;
        switch (key) {
            case SortKey::PLANT_NAME:   less_val = a.plant_name   < b.plant_name;   break;
            case SortKey::HUMIDITY:     less_val = a.humidity     < b.humidity;     break;
            case SortKey::SOIL_ACIDITY: less_val = a.soil_acidity < b.soil_acidity; break;
            case SortKey::CONDUCTIVITY: less_val = a.conductivity < b.conductivity; break;
            case SortKey::CO2_EXCEEDED: less_val = (int)a.co2_exceeded < (int)b.co2_exceeded; break;
            default:                    less_val = false;
        }
        return reverse ? !less_val : less_val;
    };
}

// ── Split phase ───────────────────────────────────────────────────────────────
struct SplitResult {
    std::vector<std::string> run_paths;
    double elapsed_s;
};

SplitResult split_phase(const std::string& input_path,
                        const std::string& tmp_dir,
                        SortKey            key,
                        size_t             chunk_bytes,
                        bool               reverse)
{
    SplitResult res;
    auto t0 = std::chrono::high_resolution_clock::now();

    std::ifstream fin(input_path);
    if (!fin) throw std::runtime_error("Cannot open: " + input_path);

    std::string header_line;
    std::getline(fin, header_line); // skip header

    std::vector<PlantRow> buf;
    buf.reserve(chunk_bytes / 64);

    size_t buf_bytes = 0;
    int    run_idx   = 0;

    auto flush_run = [&]() {
        auto cmp = make_comparator(key, reverse);
        std::sort(buf.begin(), buf.end(), cmp);

        std::string path = tmp_dir + "/run_" + std::to_string(run_idx++) + ".tmp";
        std::ofstream fout(path);
        for (auto& r : buf) fout << r.to_csv() << '\n';
        fout.close();
        res.run_paths.push_back(path);
        buf.clear();
        buf_bytes = 0;
        std::cerr << "\r  Split: " << run_idx << " runs" << std::flush;
    };

    std::string line;
    while (std::getline(fin, line)) {
        if (line.empty()) continue;
        buf.push_back(PlantRow::parse(line));
        buf_bytes += line.size() + 1;
        if (buf_bytes >= chunk_bytes) flush_run();
    }
    if (!buf.empty()) flush_run();

    auto t1 = std::chrono::high_resolution_clock::now();
    res.elapsed_s = std::chrono::duration<double>(t1 - t0).count();
    std::cerr << "\n  Split done: " << res.run_paths.size()
              << " runs in " << res.elapsed_s << "s\n";
    return res;
}

// ── Merge phase ───────────────────────────────────────────────────────────────
struct HeapEntry {
    PlantRow row;
    int      file_idx;
};

double merge_phase(const std::vector<std::string>& run_paths,
                   const std::string&              output_path,
                   SortKey                         key,
                   bool                            reverse)
{
    auto t0 = std::chrono::high_resolution_clock::now();

    // greater<> = min-heap по умолчанию; нам нужна min-heap по ключу
    auto heap_cmp = [&key, reverse](const HeapEntry& a, const HeapEntry& b) {
        // priority_queue — max-heap по умолчанию; инвертируем
        auto cmp = make_comparator(key, reverse);
        return cmp(b.row, a.row); // >
    };

    std::priority_queue<HeapEntry,
                        std::vector<HeapEntry>,
                        decltype(heap_cmp)> pq(heap_cmp);

    std::vector<std::ifstream> handles(run_paths.size());
    for (size_t i = 0; i < run_paths.size(); ++i) {
        handles[i].open(run_paths[i]);
        std::string line;
        if (std::getline(handles[i], line) && !line.empty())
            pq.push({PlantRow::parse(line), (int)i});
    }

    std::ofstream fout(output_path);
    fout << "plant_name,humidity,soil_acidity,conductivity,co2_exceeded\n";

    long long written = 0;
    while (!pq.empty()) {
        auto [row, idx] = pq.top(); pq.pop();
        fout << row.to_csv() << '\n';
        ++written;
        if (written % 500'000 == 0)
            std::cerr << "\r  Merge: " << written << " rows" << std::flush;

        std::string line;
        if (std::getline(handles[idx], line) && !line.empty())
            pq.push({PlantRow::parse(line), idx});
    }
    fout.close();

    auto t1 = std::chrono::high_resolution_clock::now();
    double elapsed = std::chrono::duration<double>(t1 - t0).count();
    std::cerr << "\n  Merge done: " << written << " rows in " << elapsed << "s\n";
    return elapsed;
}

// ── Публичный API ─────────────────────────────────────────────────────────────
struct SortMetrics {
    std::string input_path;
    std::string output_path;
    std::string key;
    double      file_size_mb = 0;
    double      chunk_mb     = 0;
    double      split_time_s = 0;
    double      merge_time_s = 0;
    double      total_time_s = 0;
};

SortMetrics external_sort_cpp(const std::string& input_path,
                               const std::string& output_path,
                               const std::string& key_name,
                               double             memory_limit_ratio,
                               bool               reverse)
{
    SortKey key = parse_key(key_name);

    auto file_size = (size_t)fs::file_size(input_path);
    size_t chunk   = std::max((size_t)(file_size * memory_limit_ratio),
                               (size_t)(10 * 1024 * 1024));

    std::cerr << "[C++] External sort\n"
              << "  Input : " << input_path
              << " (" << file_size/1024/1024 << " MB)\n"
              << "  Output: " << output_path << "\n"
              << "  Key   : " << key_name
              << "  reverse=" << reverse << "\n"
              << "  Chunk : " << chunk/1024/1024 << " MB\n";

    // Создаём временную папку рядом с выходным файлом
    std::string tmp_dir = output_path + "_tmp_" + std::to_string(
        std::chrono::system_clock::now().time_since_epoch().count());
    fs::create_directories(tmp_dir);

    auto t_total = std::chrono::high_resolution_clock::now();

    auto [run_paths, t_split] = split_phase(input_path, tmp_dir, key, chunk, reverse);
    double t_merge = merge_phase(run_paths, output_path, key, reverse);

    // Удаляем временные файлы
    fs::remove_all(tmp_dir);
    std::cerr << "  Temp dir removed.\n";

    double t_total_s = std::chrono::duration<double>(
        std::chrono::high_resolution_clock::now() - t_total).count();

    SortMetrics m;
    m.input_path   = input_path;
    m.output_path  = output_path;
    m.key          = key_name;
    m.file_size_mb = file_size / 1024.0 / 1024.0;
    m.chunk_mb     = chunk     / 1024.0 / 1024.0;
    m.split_time_s = t_split;
    m.merge_time_s = t_merge;
    m.total_time_s = t_total_s;

    std::cerr << "\n  Total: " << t_total_s << "s\n";
    return m;
}

// ── Pybind11 привязки ─────────────────────────────────────────────────────────
#ifdef PYBIND11_MODULE
PYBIND11_MODULE(external_sort_cpp, m) {
    m.doc() = "C++ external sort for plant monitoring CSV (via Pybind11)";

    py::class_<SortMetrics>(m, "SortMetrics")
        .def_readonly("input_path",   &SortMetrics::input_path)
        .def_readonly("output_path",  &SortMetrics::output_path)
        .def_readonly("key",          &SortMetrics::key)
        .def_readonly("file_size_mb", &SortMetrics::file_size_mb)
        .def_readonly("chunk_mb",     &SortMetrics::chunk_mb)
        .def_readonly("split_time_s", &SortMetrics::split_time_s)
        .def_readonly("merge_time_s", &SortMetrics::merge_time_s)
        .def_readonly("total_time_s", &SortMetrics::total_time_s)
        .def("to_dict", [](const SortMetrics& s) {
            py::dict d;
            d["input_path"]   = s.input_path;
            d["output_path"]  = s.output_path;
            d["key"]          = s.key;
            d["file_size_mb"] = s.file_size_mb;
            d["chunk_mb"]     = s.chunk_mb;
            d["split_time_s"] = s.split_time_s;
            d["merge_time_s"] = s.merge_time_s;
            d["total_time_s"] = s.total_time_s;
            return d;
        });

    m.def("external_sort_cpp",
          &external_sort_cpp,
          py::arg("input_path"),
          py::arg("output_path")          = "sorted.csv",
          py::arg("key_name")             = "plant_name",
          py::arg("memory_limit_ratio")   = 0.10,
          py::arg("reverse")              = false,
          "Run C++ external sort on a CSV file.\n"
          "key_name: plant_name | humidity | soil_acidity | conductivity | co2_exceeded");
}
#endif  // PYBIND11_MODULE

// ── main (standalone) ─────────────────────────────────────────────────────────
#ifndef PYBIND11_MODULE
int main(int argc, char* argv[]) {
    if (argc < 2) {
        std::cerr << "Usage: external_sort <input.csv> [output.csv] "
                     "[key] [mem_ratio] [reverse]\n";
        return 1;
    }
    std::string inp  = argv[1];
    std::string out  = argc > 2 ? argv[2] : "sorted.csv";
    std::string key  = argc > 3 ? argv[3] : "plant_name";
    double      mem  = argc > 4 ? std::atof(argv[4]) : 0.10;
    bool        rev  = argc > 5 && std::string(argv[5]) == "1";

    auto m = external_sort_cpp(inp, out, key, mem, rev);
    std::cout << "\nMetrics:"
              << "\n  file_size_mb=" << m.file_size_mb
              << "\n  chunk_mb="     << m.chunk_mb
              << "\n  split_time_s=" << m.split_time_s
              << "\n  merge_time_s=" << m.merge_time_s
              << "\n  total_time_s=" << m.total_time_s << "\n";
    return 0;
}
#endif
