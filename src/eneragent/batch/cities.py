"""Multi-city batch runner extracted from the original main.py entry point."""
from __future__ import annotations

import os

from main import EnergyPlusWorkflow
from eneragent.reporting.excel import (
    _build_run_round_metric_rows,
    _collect_run_export_rows,
    _export_all_cities_run_round_metrics_xlsx,
    _export_city_xlsx,
)


def main() -> None:
    IDF_PATH = "in_v24.2.idf"
    IDD_PATH = "Energy+v24.2.idd"
    API_KEY_PATH = "api_key.txt"
    WEATHER_DIR = "weather"
    OPTIMIZATION_MODE = "convergence"  # 可选: "target"(达标优先) / "convergence"(收敛早停)

    # 运行7个目标城市
    TARGET_CITIES = ["Beijing"]
    RUNS_PER_CITY = 1

    # 所有城市结果统一收敛到该目录下
    ROOT_OUTPUT_DIR = "各城市迭代结果"

    try:
        # 建立城市名到EPW路径的映射
        city_epw_map = {}
        for city in TARGET_CITIES:
            epw_path = os.path.join(WEATHER_DIR, f"{city}.epw")
            if os.path.exists(epw_path):
                city_epw_map[city] = epw_path
            else:
                print(f"⚠ 跳过城市 {city}：未找到气象文件 {epw_path}")

        if not city_epw_map:
            raise FileNotFoundError("未找到任何目标城市的EPW文件，请检查weather目录")

        total_runs = len(city_epw_map) * RUNS_PER_CITY
        completed_runs = 0
        city_metric_rows_map = {}

        for city, epw_path in city_epw_map.items():
            city_root = os.path.join(ROOT_OUTPUT_DIR, city)
            os.makedirs(city_root, exist_ok=True)
            city_rows = {
                'run_summary': [],
                'round_details': [],
                'early_stop': [],
                'object_freq': [],
                'field_freq': [],
                'iteration_object_freq': [],
                'iteration_field_freq': [],
                'run_frequency_combined': [],
            }

            print("\n" + "=" * 100)
            print(f"开始城市批量模拟: {city} | EPW: {epw_path}")
            print("=" * 100)

            for run_idx in range(1, RUNS_PER_CITY + 1):
                run_tag = f"run_{run_idx:02d}"
                run_root = os.path.join(city_root, run_tag)

                # 每次运行的日志、结果、图像独立归档，避免相互覆盖
                log_dir = os.path.join(run_root, f"optimization_logs_并行_{city}_{run_tag}")
                optimization_dir = os.path.join(run_root, f"optimization_results_并行_{city}_{run_tag}")
                plot_dir = os.path.join(run_root, f"optimization_plot_并行_{city}_{run_tag}")

                os.makedirs(run_root, exist_ok=True)

                print("\n" + "-" * 100)
                print(f"[{city}] 第{run_idx}/{RUNS_PER_CITY}次自动运行开始")
                print(f"输出目录: {run_root}")
                print("-" * 100)

                try:
                    optimizer = None
                    optimizer = EnergyPlusWorkflow(
                        idf_path=IDF_PATH,
                        idd_path=IDD_PATH,
                        api_key_path=API_KEY_PATH,
                        epw_path=epw_path,
                        city_name=city,
                        optimization_mode=OPTIMIZATION_MODE,
                        log_dir=log_dir,
                        optimization_dir=optimization_dir,
                        plot_dir=plot_dir
                    )

                    # 保持原逻辑：每次运行内仍由早停机制决定提前结束
                    optimizer.run_optimization_loop()

                    run_rows = _collect_run_export_rows(city, run_tag, optimizer, run_status="success", error_message="")
                    for key in city_rows.keys():
                        city_rows[key].extend(run_rows.get(key, []))

                    completed_runs += 1
                    print(f"✓ [{city}] 第{run_idx}/{RUNS_PER_CITY}次运行完成")
                    print(f"✓ 总进度: {completed_runs}/{total_runs}")

                except Exception as run_err:
                    run_rows = _collect_run_export_rows(
                        city,
                        run_tag,
                        optimizer if 'optimizer' in locals() else None,
                        run_status="failed",
                        error_message=str(run_err)
                    )
                    for key in city_rows.keys():
                        city_rows[key].extend(run_rows.get(key, []))

                    completed_runs += 1
                    print(f"✗ [{city}] 第{run_idx}/{RUNS_PER_CITY}次运行失败: {run_err}")
                    print(f"✗ 总进度: {completed_runs}/{total_runs}")

            # 每个城市运行结束后导出该城市xlsx
            try:
                xlsx_path = _export_city_xlsx(city_root, city, city_rows)
                print(f"✓ [{city}] 统计表导出完成: {xlsx_path}")
                city_metric_rows_map[city] = _build_run_round_metric_rows(city_rows.get('round_details', []))
            except Exception as export_err:
                print(f"✗ [{city}] 统计表导出失败: {export_err}")

        # 额外导出跨城市汇总xlsx：每个城市一个sheet，记录各run各轮四指标
        try:
            all_city_xlsx_path = _export_all_cities_run_round_metrics_xlsx(
                ROOT_OUTPUT_DIR,
                city_metric_rows_map,
            )
            print(f"✓ 跨城市四指标汇总导出完成: {all_city_xlsx_path}")
        except Exception as export_err:
            print(f"✗ 跨城市四指标汇总导出失败: {export_err}")

        print("\n" + "=" * 100)
        print(f"全部批量任务结束，共执行 {completed_runs}/{total_runs} 次")
        print(f"结果总目录: {ROOT_OUTPUT_DIR}")
        print("=" * 100)

    except Exception as e:
        print(f"✗ 批量优化过程异常: {e}")
        import traceback
        traceback.print_exc()
