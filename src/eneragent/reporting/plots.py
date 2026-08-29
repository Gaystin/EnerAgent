from __future__ import annotations

import os
import threading
from datetime import datetime



class WorkflowPlots:
    def _generate_parallel_energy_plots(self, all_workflows):
        """生成并行工作流能耗变化曲线。

        输出内容：
        1) 每个工作流单独图：供冷实线、供暖虚线
        2) 所有工作流汇总图：不同工作流使用不同颜色，供冷实线、供暖虚线
        3) 每个工作流单独图：总建筑能耗曲线
        4) 所有工作流汇总图：总建筑能耗曲线（颜色区分工作流）
        5) 每个工作流单独图：单位面积总建筑能耗曲线 (kWh/m²)
        6) 所有工作流汇总图：单位面积总建筑能耗曲线 (kWh/m²)
        """
        if threading.current_thread() is not threading.main_thread():
            self.logger.warning("当前非主线程，跳过绘图以避免GUI后端线程冲突")
            return

        try:
            import matplotlib
            matplotlib.use('Agg', force=True)
            import matplotlib.pyplot as plt

            plot_dir = self.plot_dir
            os.makedirs(plot_dir, exist_ok=True)

            # 尽量设置中文字体，找不到则使用默认字体继续绘图
            try:
                import matplotlib.font_manager as fm
                font_candidates = ["Microsoft YaHei", "SimHei", "Arial Unicode MS", "DejaVu Sans"]
                font_name = None
                for candidate in font_candidates:
                    try:
                        fm.findfont(candidate, fallback_to_default=False)
                        font_name = candidate
                        break
                    except Exception:
                        continue
                if font_name:
                    matplotlib.rcParams['font.sans-serif'] = [font_name]
                matplotlib.rcParams['axes.unicode_minus'] = False
            except Exception:
                pass

            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')

            # ---------- 1) 每个工作流单独曲线 ----------
            valid_workflows = []
            for workflow_id in sorted(all_workflows.keys()):
                history = all_workflows[workflow_id].get('iteration_history', [])
                if not history:
                    self.logger.warning(f"[{workflow_id}] 无迭代历史，跳过单工作流曲线生成")
                    continue

                x = [item.get('iteration', idx + 1) for idx, item in enumerate(history)]
                cooling = [item['metrics']['total_cooling_kwh_per_m2'] for item in history]
                heating = [item['metrics']['total_heating_kwh_per_m2'] for item in history]
                total_site = [item['metrics']['total_site_energy_kwh'] for item in history]

                fig, ax = plt.subplots(figsize=(10, 6))
                ax.plot(x, cooling, color='tab:blue', linestyle='-', marker='o', linewidth=2,
                        label='Cooling (solid)')
                ax.plot(x, heating, color='tab:orange', linestyle='--', marker='s', linewidth=2,
                        label='Heating (dashed)')

                ax.set_title(f"{workflow_id} Cooling/Heating Energy Curve")
                ax.set_xlabel("Iteration")
                ax.set_ylabel("Energy (kWh/m2)")
                ax.grid(True, alpha=0.3)
                # 显式设置横轴刻度为连续整数，确保每个迭代都标号
                try:
                    if x:
                        xticks = list(range(min(x), max(x) + 1))
                        ax.set_xticks(xticks)
                except Exception:
                    pass
                ax.legend()

                workflow_plot_path = os.path.join(plot_dir, f"{workflow_id}_cooling_heating_curve_{timestamp}.png")
                workflow_plot_svg_path = os.path.join(plot_dir, f"{workflow_id}_cooling_heating_curve_{timestamp}.svg")
                fig.savefig(workflow_plot_path, bbox_inches='tight', dpi=150)
                fig.savefig(workflow_plot_svg_path, bbox_inches='tight')
                plt.close(fig)

                self.logger.info(
                    f"[{workflow_id}] 已保存单工作流能耗曲线: {workflow_plot_path} | {workflow_plot_svg_path}"
                )

                # 单工作流总建筑能耗曲线
                fig_total, ax_total = plt.subplots(figsize=(10, 6))
                ax_total.plot(x, total_site, color='tab:green', linestyle='-', marker='o', linewidth=2,
                              label='Total Site Energy')
                ax_total.set_title(f"{workflow_id} Total Site Energy Curve")
                ax_total.set_xlabel("Iteration")
                ax_total.set_ylabel("Energy (kWh)")
                ax_total.grid(True, alpha=0.3)
                # 显式设置横轴刻度为连续整数，确保每个迭代都标号
                try:
                    if x:
                        xticks = list(range(min(x), max(x) + 1))
                        ax_total.set_xticks(xticks)
                except Exception:
                    pass
                ax_total.legend()

                workflow_total_plot_path = os.path.join(
                    plot_dir,
                    f"{workflow_id}_total_site_energy_curve_{timestamp}.png"
                )
                workflow_total_plot_svg_path = os.path.join(
                    plot_dir,
                    f"{workflow_id}_total_site_energy_curve_{timestamp}.svg"
                )
                fig_total.savefig(workflow_total_plot_path, bbox_inches='tight', dpi=150)
                fig_total.savefig(workflow_total_plot_svg_path, bbox_inches='tight')
                plt.close(fig_total)

                self.logger.info(
                    f"[{workflow_id}] 已保存单工作流总建筑能耗曲线: "
                    f"{workflow_total_plot_path} | {workflow_total_plot_svg_path}"
                )
                # ---------- 单工作流：单位面积总建筑能耗曲线 (kWh/m²) ----------
                try:
                    eui_vals = []
                    for item in history:
                        eui = item.get('metrics', {}).get('eui_kwh_per_m2')
                        if not eui:
                            area = getattr(self, 'building_area_m2', None)
                            total_kwh = item.get('metrics', {}).get('total_site_energy_kwh')
                            if area and total_kwh:
                                try:
                                    eui = round(float(total_kwh) / float(area), 4)
                                except Exception:
                                    eui = None
                        eui_vals.append(eui or 0)

                    fig_eui, ax_eui = plt.subplots(figsize=(10, 6))
                    ax_eui.plot(x, eui_vals, color='tab:purple', linestyle='-', marker='o', linewidth=2,
                                 label='Total Site Energy per m²')
                    ax_eui.set_title(f"{workflow_id} Total Site Energy per m² Curve")
                    ax_eui.set_xlabel("Iteration")
                    ax_eui.set_ylabel("Energy (kWh/m²)")
                    ax_eui.grid(True, alpha=0.3)
                    try:
                        if x:
                            xticks = list(range(min(x), max(x) + 1))
                            ax_eui.set_xticks(xticks)
                    except Exception:
                        pass
                    ax_eui.legend()

                    workflow_eui_plot_path = os.path.join(plot_dir, f"{workflow_id}_total_site_eui_curve_{timestamp}.png")
                    workflow_eui_plot_svg_path = os.path.join(plot_dir, f"{workflow_id}_total_site_eui_curve_{timestamp}.svg")
                    fig_eui.savefig(workflow_eui_plot_path, bbox_inches='tight', dpi=150)
                    fig_eui.savefig(workflow_eui_plot_svg_path, bbox_inches='tight')
                    plt.close(fig_eui)

                    self.logger.info(
                        f"[{workflow_id}] 已保存单工作流单位面积总建筑能耗曲线: {workflow_eui_plot_path} | {workflow_eui_plot_svg_path}"
                    )
                except Exception as _e:
                    self.logger.debug(f"[{workflow_id}] 生成单位面积能耗曲线失败: {_e}")

                valid_workflows.append((workflow_id, x, cooling, heating, total_site))

            # ---------- 2) 所有工作流汇总曲线 ----------
            if valid_workflows:
                fig, ax = plt.subplots(figsize=(12, 7))
                cmap = plt.get_cmap('tab10')

                # 计算全局横轴范围并显示每个整数刻度
                try:
                    global_max_x = max([max(x) for (_, x, _, _, _) in valid_workflows])
                    global_xticks = list(range(1, global_max_x + 1))
                except Exception:
                    global_xticks = None

                for idx, (workflow_id, x, cooling, heating, total_site) in enumerate(valid_workflows):
                    color = cmap(idx % 10)
                    # 供冷：实线；供暖：虚线；同一workflow同色
                    ax.plot(x, cooling, color=color, linestyle='-', marker='o', linewidth=2,
                            label=f"{workflow_id} Cooling")
                    ax.plot(x, heating, color=color, linestyle='--', marker='s', linewidth=2,
                            label=f"{workflow_id} Heating")

                ax.set_title("All Workflows Cooling/Heating Energy Curves")
                ax.set_xlabel("Iteration")
                ax.set_ylabel("Energy (kWh/m2)")
                ax.grid(True, alpha=0.3)
                if global_xticks:
                    try:
                        ax.set_xticks(global_xticks)
                    except Exception:
                        pass
                ax.legend(ncol=2, fontsize=9)

                summary_plot_path = os.path.join(plot_dir, f"all_workflows_cooling_heating_curve_{timestamp}.png")
                summary_plot_svg_path = os.path.join(plot_dir, f"all_workflows_cooling_heating_curve_{timestamp}.svg")
                fig.savefig(summary_plot_path, bbox_inches='tight', dpi=150)
                fig.savefig(summary_plot_svg_path, bbox_inches='tight')
                plt.close(fig)

                self.logger.info(f"已保存并行汇总能耗曲线: {summary_plot_path} | {summary_plot_svg_path}")

                # ---------- 3) 所有工作流汇总总建筑能耗曲线 ----------
                fig_total_sum, ax_total_sum = plt.subplots(figsize=(12, 7))
                for idx, (workflow_id, x, cooling, heating, total_site) in enumerate(valid_workflows):
                    color = cmap(idx % 10)
                    ax_total_sum.plot(
                        x,
                        total_site,
                        color=color,
                        linestyle='-',
                        marker='o',
                        linewidth=2,
                        label=f"{workflow_id} Total Site"
                    )

                ax_total_sum.set_title("All Workflows Total Site Energy Curves")
                ax_total_sum.set_xlabel("Iteration")
                ax_total_sum.set_ylabel("Energy (kWh)")
                ax_total_sum.grid(True, alpha=0.3)
                if global_xticks:
                    try:
                        ax_total_sum.set_xticks(global_xticks)
                    except Exception:
                        pass
                ax_total_sum.legend(ncol=2, fontsize=9)

                total_summary_plot_path = os.path.join(
                    plot_dir,
                    f"all_workflows_total_site_energy_curve_{timestamp}.png"
                )
                total_summary_plot_svg_path = os.path.join(
                    plot_dir,
                    f"all_workflows_total_site_energy_curve_{timestamp}.svg"
                )
                fig_total_sum.savefig(total_summary_plot_path, bbox_inches='tight', dpi=150)
                fig_total_sum.savefig(total_summary_plot_svg_path, bbox_inches='tight')
                plt.close(fig_total_sum)

                self.logger.info(
                    f"已保存并行汇总总建筑能耗曲线: "
                    f"{total_summary_plot_path} | {total_summary_plot_svg_path}"
                )
                # ---------- 所有工作流汇总：单位面积总建筑能耗曲线 ----------
                try:
                    fig_eui_sum, ax_eui_sum = plt.subplots(figsize=(12, 7))
                    for idx, (workflow_id, x, cooling, heating, total_site) in enumerate(valid_workflows):
                        color = cmap(idx % 10)
                        # 计算单位面积总能耗序列
                        eui_seq = []
                        for itm in all_workflows[workflow_id].get('iteration_history', []):
                            eui = itm.get('metrics', {}).get('eui_kwh_per_m2')
                            if not eui:
                                area = getattr(self, 'building_area_m2', None)
                                total_kwh = itm.get('metrics', {}).get('total_site_energy_kwh')
                                if area and total_kwh:
                                    try:
                                        eui = round(float(total_kwh) / float(area), 4)
                                    except Exception:
                                        eui = None
                            eui_seq.append(eui or 0)

                        ax_eui_sum.plot(
                            x,
                            eui_seq,
                            color=color,
                            linestyle='-',
                            marker='o',
                            linewidth=2,
                            label=f"{workflow_id} Total Site per m²"
                        )

                    ax_eui_sum.set_title("All Workflows Total Site Energy per m² Curves")
                    ax_eui_sum.set_xlabel("Iteration")
                    ax_eui_sum.set_ylabel("Energy (kWh/m²)")
                    ax_eui_sum.grid(True, alpha=0.3)
                    if global_xticks:
                        try:
                            ax_eui_sum.set_xticks(global_xticks)
                        except Exception:
                            pass
                    ax_eui_sum.legend(ncol=2, fontsize=9)

                    total_eui_summary_plot_path = os.path.join(plot_dir, f"all_workflows_total_site_eui_curve_{timestamp}.png")
                    total_eui_summary_plot_svg_path = os.path.join(plot_dir, f"all_workflows_total_site_eui_curve_{timestamp}.svg")
                    fig_eui_sum.savefig(total_eui_summary_plot_path, bbox_inches='tight', dpi=150)
                    fig_eui_sum.savefig(total_eui_summary_plot_svg_path, bbox_inches='tight')
                    plt.close(fig_eui_sum)

                    self.logger.info(
                        f"已保存并行汇总单位面积总建筑能耗曲线: {total_eui_summary_plot_path} | {total_eui_summary_plot_svg_path}"
                    )
                except Exception as _e:
                    self.logger.debug(f"生成并行汇总单位面积能耗曲线失败: {_e}")
            else:
                self.logger.warning("无有效工作流历史，未生成汇总能耗曲线")

        except Exception as e:
            self.logger.warning(f"生成并行能耗曲线失败: {e}")
