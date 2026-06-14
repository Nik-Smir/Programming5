"""
gui.py — Tkinter GUI для демонстрации внешней сортировки
Стандартный вид tkinter.

Fixes:
  - C++ сортировка не замораживает GUI (вызов в daemon-потоке)
  - stderr C++ не перехватывается TextRedirector (идёт в консоль)
  - прогрессбар обновляется через after() из главного потока
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import threading
import os
import time
import sys
import io


# ── Редирект stdout/stderr в лог-виджет ──────────────────────────────────────
# Пишем ТОЛЬКО в очередь через after() — никаких прямых вызовов из потоков.
class TextRedirector(io.TextIOBase):
    def __init__(self, widget: scrolledtext.ScrolledText):
        self._widget = widget

    def write(self, s: str):
        # after() потокобезопасен — ставит вызов в очередь Tk
        self._widget.after(0, self._insert, s)
        return len(s)

    def _insert(self, s):
        self._widget.configure(state="normal")
        self._widget.insert(tk.END, s)
        self._widget.see(tk.END)
        self._widget.configure(state="disabled")

    def flush(self):
        pass


KEYS = ["plant_name", "humidity", "soil_acidity", "conductivity", "co2_exceeded"]
HEADER = ["plant_name", "humidity", "soil_acidity", "conductivity", "co2_exceeded"]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Plant Monitoring — External Sort")
        self.geometry("1000x750")
        self.resizable(True, True)

        self._build_ui()
        self._redirect_stdout()   # только stdout → лог; stderr оставляем системным

    # ── Построение UI ─────────────────────────────────────────────────────────
    def _build_ui(self):
        hdr = tk.Frame(self, pady=6)
        hdr.pack(fill="x", padx=10)

        tk.Label(hdr, text="External Sort — Plant Monitoring",
                 font=("TkDefaultFont", 13, "bold")).pack(side="left")

        from sort_bridge import is_cpp_available
        cpp_lbl = "C++ (Pybind11): OK" if is_cpp_available() else "C++ module: not built"
        tk.Label(hdr, text=cpp_lbl).pack(side="right", padx=10)

        ttk.Separator(self, orient="horizontal").pack(fill="x", padx=10)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=8)

        self._tab_generate(nb)
        self._tab_sort(nb)
        self._tab_view(nb)
        self._tab_log(nb)

    # ─── Tab 1: Генерация ─────────────────────────────────────────────────────
    def _tab_generate(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="1. Generate")

        tk.Label(f, text="Generate data.csv",
                 font=("TkDefaultFont", 11, "bold")).pack(pady=(15, 5))

        frm = ttk.LabelFrame(f, text="Parameters", padding=12)
        frm.pack(padx=20, pady=8, fill="x")

        tk.Label(frm, text="Output file:").grid(row=0, column=0, sticky="w", pady=4)
        self.gen_out = tk.StringVar(value="data.csv")
        tk.Entry(frm, textvariable=self.gen_out, width=48).grid(
            row=0, column=1, padx=6, pady=4)
        ttk.Button(frm, text="Browse...", command=self._gen_browse).grid(
            row=0, column=2, padx=4)

        tk.Label(frm, text="Size (GB):").grid(row=1, column=0, sticky="w", pady=4)
        self.gen_gb = tk.DoubleVar(value=1.0)
        tk.Spinbox(frm, from_=0.1, to=10.0, increment=0.1,
                   textvariable=self.gen_gb, width=10).grid(
            row=1, column=1, sticky="w", padx=6)

        self.gen_progress = ttk.Progressbar(f, mode="indeterminate", length=560)
        self.gen_progress.pack(pady=10)

        self.gen_status = tk.Label(f, text="")
        self.gen_status.pack()

        ttk.Button(f, text="Generate", command=self._start_generate).pack(pady=12)

    def _gen_browse(self):
        p = filedialog.asksaveasfilename(defaultextension=".csv",
                                         filetypes=[("CSV", "*.csv"), ("All", "*")])
        if p:
            self.gen_out.set(p)

    def _start_generate(self):
        path = self.gen_out.get()
        gb = self.gen_gb.get()
        self.gen_progress.start(15)
        self.gen_status.config(text="Generating...")

        def run():
            try:
                from generate_data import generate_file
                t0 = time.time()
                generate_file(path, gb)
                elapsed = time.time() - t0
                sz = os.path.getsize(path) / 1024 ** 2
                self.after(0, self.gen_progress.stop)
                self.after(0, self.gen_status.config,
                           {"text": f"Done: {sz:.0f} MB in {elapsed:.1f}s  ->  {path}"})
                self.after(0, self.sort_in.set, path)
            except Exception as ex:
                self.after(0, self.gen_progress.stop)
                self.after(0, self.gen_status.config, {"text": f"Error: {ex}"})

        threading.Thread(target=run, daemon=True).start()

    # ─── Tab 2: Сортировка ────────────────────────────────────────────────────
    def _tab_sort(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="2. Sort")

        tk.Label(f, text="External Sort Settings",
                 font=("TkDefaultFont", 11, "bold")).pack(pady=(15, 5))

        frm = ttk.LabelFrame(f, text="Parameters", padding=12)
        frm.pack(padx=20, pady=8, fill="x")

        tk.Label(frm, text="Input CSV:").grid(row=0, column=0, sticky="w", pady=4)
        self.sort_in = tk.StringVar(value="data.csv")
        tk.Entry(frm, textvariable=self.sort_in, width=48).grid(
            row=0, column=1, padx=6)
        ttk.Button(frm, text="Browse...", command=self._sort_browse_in).grid(
            row=0, column=2, padx=4)

        tk.Label(frm, text="Output CSV:").grid(row=1, column=0, sticky="w", pady=4)
        self.sort_out = tk.StringVar(value="sorted.csv")
        tk.Entry(frm, textvariable=self.sort_out, width=48).grid(
            row=1, column=1, padx=6)
        ttk.Button(frm, text="Browse...", command=self._sort_browse_out).grid(
            row=1, column=2, padx=4)

        tk.Label(frm, text="Sort key:").grid(row=2, column=0, sticky="w", pady=4)
        self.sort_key = tk.StringVar(value="plant_name")
        ttk.Combobox(frm, textvariable=self.sort_key, values=KEYS,
                     state="readonly", width=24).grid(
            row=2, column=1, sticky="w", padx=6)

        self.sort_rev = tk.BooleanVar(value=False)
        ttk.Checkbutton(frm, text="Reverse (DESC)", variable=self.sort_rev).grid(
            row=3, column=1, sticky="w", padx=6, pady=4)

        tk.Label(frm, text="Engine:").grid(row=4, column=0, sticky="w", pady=4)
        self.sort_engine = tk.StringVar(value="cpp")
        ef = tk.Frame(frm)
        ef.grid(row=4, column=1, sticky="w", padx=6)
        ttk.Radiobutton(ef, text="C++ (Pybind11)",
                         variable=self.sort_engine, value="cpp").pack(side="left")
        ttk.Radiobutton(ef, text="Python",
                         variable=self.sort_engine, value="python").pack(
            side="left", padx=10)

        tk.Label(frm, text="Memory limit:").grid(row=5, column=0, sticky="w", pady=4)
        self.sort_mem = tk.DoubleVar(value=0.10)
        mf = tk.Frame(frm)
        mf.grid(row=5, column=1, sticky="w", padx=6)
        tk.Spinbox(mf, from_=0.01, to=0.25, increment=0.01,
                   textvariable=self.sort_mem, width=8).pack(side="left")
        tk.Label(mf, text="(fraction of file size, <= 0.10)").pack(side="left", padx=6)

        self.sort_bar = ttk.Progressbar(f, mode="indeterminate", length=560)
        self.sort_bar.pack(pady=10)

        self.sort_status = tk.Label(f, text="")
        self.sort_status.pack()

        self.metrics_text = scrolledtext.ScrolledText(
            f, height=7, state="disabled", font=("Courier", 9))
        self.metrics_text.pack(fill="x", padx=20, pady=(0, 8))

        btn_row = tk.Frame(f)
        btn_row.pack()
        ttk.Button(btn_row, text="Run Sort", command=self._start_sort).pack(
            side="left", padx=8)
        ttk.Button(btn_row, text="Verify", command=self._verify).pack(
            side="left", padx=8)

    def _sort_browse_in(self):
        p = filedialog.askopenfilename(filetypes=[("CSV", "*.csv"), ("All", "*")])
        if p:
            self.sort_in.set(p)

    def _sort_browse_out(self):
        p = filedialog.asksaveasfilename(defaultextension=".csv",
                                          filetypes=[("CSV", "*.csv"), ("All", "*")])
        if p:
            self.sort_out.set(p)

    def _start_sort(self):
        inp = self.sort_in.get()
        out = self.sort_out.get()
        key = self.sort_key.get()
        rev = self.sort_rev.get()
        mem = self.sort_mem.get()
        use_cpp = (self.sort_engine.get() == "cpp")

        if not os.path.exists(inp):
            messagebox.showerror("Error", f"Input file not found:\n{inp}")
            return

        # Блокируем кнопку на время работы
        self.sort_bar.start(15)
        self.after(0, self.sort_status.config, {"text": "Sorting... (see console for progress)"})
        self._metrics_set("Sorting in progress...")

        def run():
            try:
                from sort_bridge import run_sort
                metrics = run_sort(inp, out, key, use_cpp, mem, rev)
                self.after(0, self._on_sort_done, metrics, out, key)
            except Exception as ex:
                self.after(0, self._on_sort_error, str(ex))

        threading.Thread(target=run, daemon=True).start()

    def _on_sort_done(self, metrics, out, key):
        self.sort_bar.stop()
        t = metrics.get('total_time_s', 0)
        self.sort_status.config(text=f"Done in {t:.2f}s  ->  {out}")
        self._metrics_set(self._fmt_metrics(metrics))
        self.view_path.set(out)
        self.view_key.set(key)

    def _on_sort_error(self, msg):
        self.sort_bar.stop()
        self.sort_status.config(text=f"Error: {msg}")
        self._metrics_set(msg)

    def _verify(self):
        out = self.sort_out.get()
        key = self.sort_key.get()
        rev = self.sort_rev.get()
        if not os.path.exists(out):
            messagebox.showerror("Error", f"Output file not found:\n{out}")
            return
        self.sort_status.config(text="Verifying...")

        def run():
            try:
                from sort_bridge import verify
                ok, total, _h, _t = verify(out, key, reverse=rev)
                status = f"Sorted OK ({total:,} rows)" if ok else f"NOT sorted! ({total:,} rows)"
                self.after(0, self.sort_status.config, {"text": status})
            except Exception as ex:
                self.after(0, self.sort_status.config, {"text": f"Verify error: {ex}"})

        threading.Thread(target=run, daemon=True).start()

    def _metrics_set(self, text: str):
        self.metrics_text.configure(state="normal")
        self.metrics_text.delete("1.0", tk.END)
        self.metrics_text.insert(tk.END, text)
        self.metrics_text.configure(state="disabled")

    @staticmethod
    def _fmt_metrics(m: dict) -> str:
        lines = [
            f"  File size   : {m.get('file_size_mb', 0):.1f} MB",
            f"  Chunk size  : {m.get('chunk_mb', 0):.1f} MB",
            f"  Sort key    : {m.get('key', '?')}",
            f"  Split time  : {m.get('split_time_s', 0):.3f} s",
            f"  Merge time  : {m.get('merge_time_s', 0):.3f} s",
            f"  Total time  : {m.get('total_time_s', 0):.3f} s",
        ]
        return "\n".join(lines)

    # ─── Tab 3: Просмотр ──────────────────────────────────────────────────────
    def _tab_view(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="3. View / Verify")

        tk.Label(f, text="View File Contents",
                 font=("TkDefaultFont", 11, "bold")).pack(pady=(15, 5))

        ctrl = ttk.LabelFrame(f, text="File", padding=10)
        ctrl.pack(padx=20, pady=5, fill="x")

        tk.Label(ctrl, text="File:").grid(row=0, column=0, sticky="w")
        self.view_path = tk.StringVar(value="sorted.csv")
        tk.Entry(ctrl, textvariable=self.view_path, width=46).grid(
            row=0, column=1, padx=6)
        ttk.Button(ctrl, text="Browse...", command=self._view_browse).grid(
            row=0, column=2, padx=4)

        tk.Label(ctrl, text="Key:").grid(row=1, column=0, sticky="w", pady=4)
        self.view_key = tk.StringVar(value="plant_name")
        ttk.Combobox(ctrl, textvariable=self.view_key, values=KEYS,
                     state="readonly", width=22).grid(
            row=1, column=1, sticky="w", padx=6)

        tk.Label(ctrl, text="Rows:").grid(row=1, column=2, sticky="e", padx=(10, 2))
        self.view_n = tk.IntVar(value=20)
        tk.Spinbox(ctrl, from_=5, to=200, textvariable=self.view_n, width=6).grid(
            row=1, column=3, sticky="w")

        btn_row = tk.Frame(f)
        btn_row.pack(pady=6)
        ttk.Button(btn_row, text="Head",
                   command=lambda: self._load_view("head")).pack(side="left", padx=5)
        ttk.Button(btn_row, text="Tail",
                   command=lambda: self._load_view("tail")).pack(side="left", padx=5)
        ttk.Button(btn_row, text="Verify sort",
                   command=self._load_verify).pack(side="left", padx=5)

        self.view_status = tk.Label(f, text="")
        self.view_status.pack()

        tree_frame = tk.Frame(f)
        tree_frame.pack(fill="both", expand=True, padx=20, pady=8)

        vsb = ttk.Scrollbar(tree_frame, orient="vertical")
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal")
        self.tree = ttk.Treeview(tree_frame, columns=HEADER, show="headings",
                                  yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        vsb.config(command=self.tree.yview)
        hsb.config(command=self.tree.xview)

        widths = [140, 80, 110, 120, 110]
        for col, w in zip(HEADER, widths):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=w, anchor="center")

        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)

    def _view_browse(self):
        p = filedialog.askopenfilename(filetypes=[("CSV", "*.csv"), ("All", "*")])
        if p:
            self.view_path.set(p)

    def _load_view(self, mode: str):
        path = self.view_path.get()
        n = self.view_n.get()
        if not os.path.exists(path):
            messagebox.showerror("Error", f"File not found:\n{path}")
            return
        self.view_status.config(text="Loading...")

        def run():
            import csv
            with open(path, "r", encoding="utf-8", newline="") as fh:
                reader = csv.reader(fh)
                next(reader)
                all_rows = list(reader)
            rows = all_rows[:n] if mode == "head" else all_rows[-n:]
            self.after(0, self._populate_tree, rows, mode, len(all_rows))

        threading.Thread(target=run, daemon=True).start()

    def _populate_tree(self, rows, mode, total):
        for item in self.tree.get_children():
            self.tree.delete(item)
        for row in rows:
            self.tree.insert("", "end", values=row)
        self.view_status.config(text=f"Showing {mode} {len(rows)} of {total:,} rows")

    def _load_verify(self):
        path = self.view_path.get()
        key = self.view_key.get()
        n = self.view_n.get()
        if not os.path.exists(path):
            messagebox.showerror("Error", f"File not found:\n{path}")
            return
        self.view_status.config(text="Verifying...")

        def run():
            try:
                from sort_bridge import verify
                ok, total, head, tail = verify(path, key, n, n)
                status = (f"Sorted OK ({total:,} rows)" if ok
                          else f"NOT sorted! ({total:,} rows)")
                combined = head + [["---", "--", "------", "----", "----"]] + tail
                self.after(0, self.view_status.config, {"text": status})
                self.after(0, self._populate_tree, combined, "head+tail", total)
            except Exception as ex:
                self.after(0, self.view_status.config, {"text": f"Error: {ex}"})

        threading.Thread(target=run, daemon=True).start()

    # ─── Tab 4: Лог ───────────────────────────────────────────────────────────
    def _tab_log(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="4. Log")

        tk.Label(f, text="Console Output (Python)",
                 font=("TkDefaultFont", 11, "bold")).pack(pady=(12, 4))

        tk.Label(f, text="C++ progress is printed to the terminal window",
                 font=("TkDefaultFont", 9)).pack()

        self.log_widget = scrolledtext.ScrolledText(
            f, state="disabled", font=("Courier", 9))
        self.log_widget.pack(fill="both", expand=True, padx=15, pady=(4, 8))

        ttk.Button(f, text="Clear log", command=self._clear_log).pack(pady=(0, 10))

    def _clear_log(self):
        self.log_widget.configure(state="normal")
        self.log_widget.delete("1.0", tk.END)
        self.log_widget.configure(state="disabled")

    def _redirect_stdout(self):
        # Перехватываем только Python stdout.
        # stderr оставляем системным — туда пишет C++ модуль.
        sys.stdout = TextRedirector(self.log_widget)


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()