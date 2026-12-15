# runtime_wiretapper.py
import sys
import time


class EcosystemWiretapper:
    def __init__(self, target_module_prefix=""):
        self.target_prefix = target_module_prefix
        self.call_logs = []

    def trace_calls(self, frame, event, arg):
        if event == "call":
            co = frame.f_code
            filename = co.co_filename
            func_name = co.co_name
            if self.target_prefix in filename and "<" not in func_name:
                self.call_logs.append(
                    {
                        "time": time.time(),
                        "file": filename,
                        "function": func_name,
                        "line": frame.f_lineno,
                    }
                )
        return self.trace_calls

    def __enter__(self):
        sys.settrace(self.trace_calls)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        sys.settrace(None)
        print(f"Wiretapper captured {len(self.call_logs)} cross-module calls.")
