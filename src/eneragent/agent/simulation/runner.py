from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import tempfile
import threading
import time
from time import perf_counter

from .rules import RESULT_COPY_ATTEMPTS, SIMULATION_TIMEOUT_SECONDS, TEMP_DIRECTORY_CLEANUP_ATTEMPTS, SimulationRules


ENERGYPLUS_IDD_VERSION = "24.2"
_cached_energyplus_exe: str | None = None
_energyplus_search_lock = threading.Lock()


def _filesystem_roots() -> tuple[str, ...]:
    """Return every mounted filesystem root currently visible to the process."""
    if os.name != "nt":
        return (os.path.abspath(os.sep),)

    buffer_length = ctypes.windll.kernel32.GetLogicalDriveStringsW(0, None)
    if not buffer_length:
        return ()

    buffer = ctypes.create_unicode_buffer(buffer_length)
    ctypes.windll.kernel32.GetLogicalDriveStringsW(buffer_length, buffer)
    return tuple(root for root in buffer[:].split("\0") if root and os.path.isdir(root))


def _is_compatible_energyplus(exe_path: str) -> bool:
    """Validate the executable using the version header in its bundled IDD."""
    if not os.path.isfile(exe_path) or os.path.basename(exe_path).casefold() != "energyplus.exe":
        return False

    bundled_idd = os.path.join(os.path.dirname(exe_path), "Energy+.idd")
    try:
        with open(bundled_idd, "r", encoding="utf-8", errors="replace") as idd_file:
            version_line = idd_file.readline().strip()
    except OSError:
        return False

    return version_line == f"!IDD_Version {ENERGYPLUS_IDD_VERSION}.0"


def _energyplus_candidates(search_roots: tuple[str, ...]):
    """Yield EnergyPlus executables from PATH and all accessible mounted filesystems."""
    seen_paths = set()
    path_candidate = shutil.which("energyplus.exe")
    if path_candidate:
        resolved_candidate = os.path.abspath(path_candidate)
        seen_paths.add(os.path.normcase(resolved_candidate))
        yield resolved_candidate

    for search_root in search_roots:
        for current_dir, directory_names, file_names in os.walk(search_root, onerror=lambda _error: None):
            directory_names.sort(key=str.casefold)
            for file_name in file_names:
                if file_name.casefold() != "energyplus.exe":
                    continue
                candidate = os.path.abspath(os.path.join(current_dir, file_name))
                normalized_candidate = os.path.normcase(candidate)
                if normalized_candidate not in seen_paths:
                    seen_paths.add(normalized_candidate)
                    yield candidate


class SimulationRunner(SimulationRules):
    def _locate_energyplus(self):
        """在所有当前可访问的文件系统中定位兼容的EnergyPlus安装。"""
        global _cached_energyplus_exe

        with _energyplus_search_lock:
            if _cached_energyplus_exe and _is_compatible_energyplus(_cached_energyplus_exe):
                self.logger.info(f"✓ 找到EnergyPlus: {os.path.dirname(_cached_energyplus_exe)}")
                return _cached_energyplus_exe

            _cached_energyplus_exe = None
            search_roots = _filesystem_roots()
            self.logger.info(f"正在自动查找EnergyPlus {ENERGYPLUS_IDD_VERSION}: {', '.join(search_roots)}")

            for exe_path in _energyplus_candidates(search_roots):
                if _is_compatible_energyplus(exe_path):
                    _cached_energyplus_exe = exe_path
                    self.logger.info(f"✓ 找到EnergyPlus: {os.path.dirname(exe_path)}")
                    return exe_path

            self.logger.error(
                f"未在当前可访问位置找到EnergyPlus {ENERGYPLUS_IDD_VERSION}: {', '.join(search_roots)}"
            )
            return None

    def run_simulation(self, idf_path, iteration_name, workflow_id=None):
        """运行EnergyPlus模拟"""
        self.logger.info(f"\n【模拟】{iteration_name}")
        self.logger.info("-" * 80)

        resolved_workflow_id = workflow_id or getattr(self._log_context, 'workflow_id', None)
        sim_start = perf_counter()
        run_dir = None
        temp_run_dir = None
        try:
            # 运行目录按工作流隔离，避免并行时同名轮次目录冲突
            if workflow_id:
                run_dir = os.path.join(self.optimization_dir, workflow_id, iteration_name)
            else:
                run_dir = os.path.join(self.optimization_dir, iteration_name)
            os.makedirs(run_dir, exist_ok=True)

            # 在唯一临时目录运行，避免ReadVarsESO与历史文件锁冲突
            temp_parent = os.path.join(self.optimization_dir, "_temp_runs")
            os.makedirs(temp_parent, exist_ok=True)
            temp_run_dir = tempfile.mkdtemp(prefix=f"{workflow_id or 'wf0'}_{iteration_name}_", dir=temp_parent)

            # 复制IDF到临时运行目录
            idf_name = os.path.splitext(os.path.basename(idf_path))[0]
            sim_idf = os.path.join(temp_run_dir, f"{idf_name}.idf")
            shutil.copy2(idf_path, sim_idf)
            self._ensure_sqlite_tabular_output(sim_idf)

            # 运行EnergyPlus
            cmd = [
                self.eplus_exe,
                "-w", self.epw_path,
                "-d", temp_run_dir,
                "-r",
                sim_idf
            ]

            self.logger.info(f"执行EnergyPlus: {iteration_name}")
            # 使用二进制捕获后手动容错解码，避免Windows默认GBK解码失败
            result = subprocess.run(cmd, capture_output=True, text=False, timeout=SIMULATION_TIMEOUT_SECONDS)

            if result.returncode == 0:
                # 回写产物到稳定目录，供后续提取与可视化读取
                for name in os.listdir(temp_run_dir):
                    src = os.path.join(temp_run_dir, name)
                    dst = os.path.join(run_dir, name)
                    if os.path.isdir(src):
                        continue
                    copied = False
                    for attempt in range(RESULT_COPY_ATTEMPTS):
                        try:
                            if os.path.exists(dst):
                                os.remove(dst)
                            shutil.copy2(src, dst)
                            copied = True
                            break
                        except PermissionError:
                            # Windows偶发文件锁（防病毒/索引器）时做退避重试
                            time.sleep(0.05 * (attempt + 1))
                        except OSError:
                            time.sleep(0.03 * (attempt + 1))
                    if not copied:
                        self.logger.warning(f"回写文件失败，已跳过: {name}")

                self.logger.info(f"✓ 模拟完成: {iteration_name}")
                return run_dir
            else:
                self.logger.error(f"✗ 模拟失败: {iteration_name}")
                self.logger.error(f"返回码: {result.returncode}")
                stderr_text = ""
                if result.stderr:
                    stderr_text = result.stderr.decode('utf-8', errors='replace')
                if stderr_text:
                    self.logger.error(f"错误: {stderr_text[:500]}")

                # 追加读取 eplusout.err，提取 Severe/Fatal 关键行，便于快速定位失败原因
                err_file = os.path.join(temp_run_dir or run_dir, "eplusout.err")
                if os.path.exists(err_file):
                    try:
                        with open(err_file, 'r', encoding='utf-8', errors='replace') as ef:
                            err_lines = ef.readlines()
                        key_lines = [ln.strip() for ln in err_lines if ("** Severe" in ln or "**  Fatal" in ln or "Terminated" in ln)]
                        if key_lines:
                            self.logger.error("EnergyPlus错误摘要（eplusout.err）:")
                            for ln in key_lines[-8:]:
                                self.logger.error(f"  {ln}")
                    except Exception as _e:
                        self.logger.warning(f"读取eplusout.err失败: {_e}")
                return None

        except subprocess.TimeoutExpired:
            self.logger.error(f"✗ 模拟超时: {iteration_name}")
            return None
        except Exception as e:
            self.logger.error(f"✗ 模拟异常: {str(e)}")
            return None
        finally:
            # 清理临时目录，忽略锁定文件，避免影响后续运行
            if temp_run_dir and os.path.exists(temp_run_dir):
                for attempt in range(TEMP_DIRECTORY_CLEANUP_ATTEMPTS):
                    try:
                        shutil.rmtree(temp_run_dir, ignore_errors=False)
                        break
                    except OSError:
                        time.sleep(0.05 * (attempt + 1))
                        continue

            sim_elapsed = perf_counter() - sim_start
            self._record_workflow_timing(
                resolved_workflow_id,
                "simulation",
                sim_elapsed,
                call_label=iteration_name,
                extra={
                    'idf_path': idf_path
                }
            )
            if resolved_workflow_id:
                self.logger.info(
                    f"【计时】[{resolved_workflow_id}] 模拟 {iteration_name} 耗时: {sim_elapsed:.2f}s"
                )
