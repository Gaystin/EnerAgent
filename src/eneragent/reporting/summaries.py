from __future__ import annotations

import os

from eppy.modeleditor import IDF


class WorkflowReporting:
    def _print_parallel_final_report(self):
        """【并行工作流】汇总所有工作流的优化结果"""
        try:
            if hasattr(self._log_context, 'workflow_id'):
                del self._log_context.workflow_id
            self.logger.info(f"\n{'='*80}")
            self.logger.info(f"【最终汇总报告 - {self.num_workflows}条并行工作流】")
            self.logger.info(f"{'='*80}\n")
            
            # 线程安全地读取所有工作流数据快照
            with self.workflows_lock:
                all_workflows = dict(self.workflows)

            # ---------- 随后为每个工作流打印完整的最优详情（也写入各自的工作流日志） ----------
            printed_workflow_optimal = set()
            global_best = None
            global_best_workflow = None
            global_best_energy = float('inf')

            for workflow_id in sorted(all_workflows.keys()):
                self._log_context.workflow_id = workflow_id
                try:
                    workflow_data = all_workflows[workflow_id]
                    best_metrics = workflow_data.get('best_metrics')
                    iteration_history = workflow_data.get('iteration_history', [])
                    wlogger = workflow_data.get('logger')

                    if best_metrics:
                        self.logger.info(f"{'─'*80}")
                        self.logger.info(f"[{workflow_id}] 优化结果")
                        self.logger.info(f"{'─'*80}")
                        self.logger.info(f"  最优轮次: 第{workflow_data.get('best_iteration', 0)}轮")
                        self.logger.info(f"  总建筑能耗: {best_metrics.get('total_site_energy_kwh')} kWh")
                        self.logger.info(f"  单位面积能耗: {best_metrics.get('eui_kwh_per_m2')} kWh/m²")
                        self.logger.info(f"  制冷能耗: {best_metrics.get('total_cooling_kwh_per_m2')} kWh/m²")
                        self.logger.info(f"  供暖能耗: {best_metrics.get('total_heating_kwh_per_m2')} kWh/m²")

                        if iteration_history and len(iteration_history) > 0:
                            baseline_metrics = iteration_history[0].get('metrics', {})

                            header = "【各轮能耗对比】"
                            table_header = f"{'轮次':<8} {'总建筑能耗':<15} {'EUI':<15} {'冷却能耗':<15} {'供暖能耗':<15} {'状态'}"
                            self.logger.info(header)
                            if wlogger:
                                wlogger.info(header)
                            self.logger.info(table_header)
                            if wlogger:
                                wlogger.info(table_header)
                            self.logger.info("-" * 85)
                            if wlogger:
                                wlogger.info("-" * 85)

                            for item in iteration_history:
                                iteration = item.get('iteration')
                                m = item.get('metrics', {})
                                if iteration == 0:
                                    status = '基准'
                                elif iteration == workflow_data.get('best_iteration'):
                                    status = '最优 ✓'
                                else:
                                    status = ''

                                def _pct_str(curr, base):
                                    try:
                                        base = float(base)
                                        curr = float(curr)
                                    except Exception:
                                        return '(N/A)'
                                    if base == 0:
                                        return '(N/A)'
                                    pct = (curr - base) / base * 100
                                    return f"({pct:+.1f}%)"

                                total_val = m.get('total_site_energy_kwh', 0)
                                eui_val = m.get('eui_kwh_per_m2', 0)
                                cool_val = m.get('total_cooling_kwh_per_m2', 0)
                                heat_val = m.get('total_heating_kwh_per_m2', 0)

                                total_pct = _pct_str(total_val, baseline_metrics.get('total_site_energy_kwh', 0))
                                eui_pct = _pct_str(eui_val, baseline_metrics.get('eui_kwh_per_m2', 0))
                                cool_pct = _pct_str(cool_val, baseline_metrics.get('total_cooling_kwh_per_m2', 0))
                                heat_pct = _pct_str(heat_val, baseline_metrics.get('total_heating_kwh_per_m2', 0))

                                total_str = f"{total_val:<12.2f} {total_pct:<8}"
                                eui_str = f"{eui_val:<12.2f} {eui_pct:<8}"
                                cool_str = f"{cool_val:<12.2f} {cool_pct:<8}"
                                heat_str = f"{heat_val:<12.2f} {heat_pct:<8}"

                                line = f"{iteration:<8} {total_str} {eui_str} {cool_str} {heat_str} {status}"
                                self.logger.info(line)
                                if wlogger:
                                    wlogger.info(line)

                            best_iter = workflow_data.get('best_iteration', 0)
                            best_idf_path = None
                            if best_iter is not None and iteration_history and 0 <= best_iter < len(iteration_history):
                                best_idf_path = iteration_history[best_iter].get('idf_path')

                            if best_iter is None:
                                best_from_line = "最优方案来自: N/A"
                            elif best_iter == 0:
                                best_from_line = "最优方案来自: 第0轮基准模拟"
                            else:
                                best_from_line = f"最优方案来自: 第{best_iter}轮优化"
                            idf_line = f"对应IDF: {best_idf_path or 'N/A'}"
                            self.logger.info("")
                            self.logger.info(best_from_line)
                            self.logger.info(idf_line)
                            if wlogger:
                                wlogger.info("")
                                wlogger.info(best_from_line)
                                wlogger.info(idf_line)

                            total_energy_saved = baseline_metrics.get('total_site_energy_kwh', 0) - best_metrics.get('total_site_energy_kwh', 0)
                            total_energy_pct = (total_energy_saved / baseline_metrics.get('total_site_energy_kwh', 1) * 100) if baseline_metrics.get('total_site_energy_kwh', 0) > 0 else 0
                            eui_saved = baseline_metrics.get('eui_kwh_per_m2', 0) - best_metrics.get('eui_kwh_per_m2', 0)
                            eui_pct = (eui_saved / baseline_metrics.get('eui_kwh_per_m2', 1) * 100) if baseline_metrics.get('eui_kwh_per_m2', 0) > 0 else 0
                            cooling_saved = baseline_metrics.get('total_cooling_kwh_per_m2', 0) - best_metrics.get('total_cooling_kwh_per_m2', 0)
                            cooling_pct = (cooling_saved / baseline_metrics.get('total_cooling_kwh_per_m2', 1) * 100) if baseline_metrics.get('total_cooling_kwh_per_m2', 0) > 0 else 0
                            heating_saved = baseline_metrics.get('total_heating_kwh_per_m2', 0) - best_metrics.get('total_heating_kwh_per_m2', 0)
                            heating_pct = (heating_saved / baseline_metrics.get('total_heating_kwh_per_m2', 1) * 100) if baseline_metrics.get('total_heating_kwh_per_m2', 0) > 0 else 0

                            summary_lines = [
                                "  【优化效果】",
                                f"  总建筑能耗节能: {total_energy_saved:.2f} kWh ({total_energy_pct:.1f}%)",
                                f"  单位面积总建筑能耗改善: {eui_saved:.2f} kWh/m² ({eui_pct:.1f}%)",
                                f"  冷却能耗节能: {cooling_saved:.2f} kWh/m² ({cooling_pct:.1f}%)",
                                f"  供暖能耗节能: {heating_saved:.2f} kWh/m² ({heating_pct:.1f}%)",
                                f"  迭代次数: {len(iteration_history)}轮"
                            ]
                            for sl in summary_lines:
                                self.logger.info(sl)
                                if wlogger:
                                    wlogger.info(sl)

                            workflow_total = float(workflow_data.get('workflow_total_duration_sec', 0.0) or 0.0)
                            llm_total = float(workflow_data.get('llm_total_duration_sec', 0.0) or 0.0)
                            sim_total = float(workflow_data.get('sim_total_duration_sec', 0.0) or 0.0)
                            llm_records = workflow_data.get('llm_call_records', []) or []
                            sim_records = workflow_data.get('sim_call_records', []) or []

                            timing_header_lines = [
                                "  【工作流耗时统计】",
                                f"  工作流总时长: {workflow_total:.2f}s",
                                f"  LLM总耗时: {llm_total:.2f}s (调用{len(llm_records)}次)",
                                f"  模拟总耗时: {sim_total:.2f}s (调用{len(sim_records)}次)"
                            ]
                            for line in timing_header_lines:
                                self.logger.info(line)
                                if wlogger:
                                    wlogger.info(line)

                            if llm_records:
                                self.logger.info("  LLM各次耗时明细:")
                                if wlogger:
                                    wlogger.info("  LLM各次耗时明细:")
                                for idx, rec in enumerate(llm_records, start=1):
                                    extra = rec.get('extra', {}) or {}
                                    iter_no = extra.get('iteration')
                                    iter_text = f"第{iter_no}轮" if iter_no is not None else "未知轮次"
                                    global_idx = extra.get('global_call_index', '?')
                                    temp_val = extra.get('temperature', '?')
                                    detail = (
                                        f"    {idx}. {rec.get('call_label')} "
                                        f"(全局#{global_idx}, {iter_text}, temperature={temp_val}) "
                                        f"-> {float(rec.get('duration_sec', 0.0)):.2f}s"
                                    )
                                    self.logger.info(detail)
                                    if wlogger:
                                        wlogger.info(detail)

                            if sim_records:
                                self.logger.info("  模拟各次耗时明细:")
                                if wlogger:
                                    wlogger.info("  模拟各次耗时明细:")
                                for idx, rec in enumerate(sim_records, start=1):
                                    detail = (
                                        f"    {idx}. {rec.get('call_label')} "
                                        f"-> {float(rec.get('duration_sec', 0.0)):.2f}s"
                                    )
                                    self.logger.info(detail)
                                    if wlogger:
                                        wlogger.info(detail)
                        else:
                            self.logger.warning(f"  ⚠️ {workflow_id} 无迭代历史记录")

                        if best_metrics.get('total_site_energy_kwh', float('inf')) < global_best_energy:
                            global_best_energy = best_metrics.get('total_site_energy_kwh')
                            global_best = best_metrics
                            global_best_workflow = workflow_id

                        try:
                            best_iter = workflow_data.get('best_iteration', 0)
                            if best_iter is not None and iteration_history and 0 <= best_iter < len(iteration_history):
                                best_idf = iteration_history[best_iter].get('idf_path')
                                lines = self._format_cumulative_parameter_detail_lines(iteration_history)
                                if not lines:
                                    lines = self._format_optimal_parameters(self.idf_path, best_idf)
                                for line in lines:
                                    self.logger.info(line)
                                if wlogger:
                                    for line in lines:
                                        wlogger.info(line)
                                printed_workflow_optimal.add(workflow_id)
                            else:
                                self.logger.info(f"[{workflow_id}] 无有效最优轮次或最优IDF，跳过最优参数逐项对比输出")
                        except Exception as _e:
                            self.logger.warning(f"打印{workflow_id}最优参数逐项对比时出错: {_e}")
                    else:
                        self.logger.info(f"\n[{workflow_id}] 无有效最优结果")
                        try:
                            best_iter = workflow_data.get('best_iteration', 0)
                            if best_iter is not None and iteration_history and 0 <= best_iter < len(iteration_history):
                                best_idf = iteration_history[best_iter].get('idf_path')
                                lines = self._format_cumulative_parameter_detail_lines(iteration_history)
                                if not lines:
                                    lines = self._format_optimal_parameters(self.idf_path, best_idf)
                                for line in lines:
                                    self.logger.info(line)
                                if wlogger:
                                    for line in lines:
                                        wlogger.info(line)
                            else:
                                self.logger.info(f"[{workflow_id}] 无有效最优轮次或最优IDF，跳过最优参数逐项对比输出")
                        except Exception as _e:
                            self.logger.warning(f"打印{workflow_id}最优参数逐项对比时出错: {_e}")
                finally:
                    if hasattr(self._log_context, 'workflow_id'):
                        del self._log_context.workflow_id

            if hasattr(self._log_context, 'workflow_id'):
                del self._log_context.workflow_id
            
            # 打印全局最优结果
            # ---------- 在所有工作流详情输出完成后，生成并打印各工作流最优能耗对比表（汇总） ----------
            try:
                summary_rows = []
                for workflow_id in sorted(all_workflows.keys()):
                    wd = all_workflows[workflow_id]
                    bm = wd.get('best_metrics')
                    # 尝试获取基准值用于计算百分比
                    baseline = None
                    iteration_history = wd.get('iteration_history') or []
                    if iteration_history and len(iteration_history) > 0:
                        baseline = iteration_history[0].get('metrics', {})

                    if bm:
                        total = bm.get('total_site_energy_kwh', None)
                        eui = bm.get('eui_kwh_per_m2', None)
                        cooling = bm.get('total_cooling_kwh_per_m2', None)
                        heating = bm.get('total_heating_kwh_per_m2', None)

                        def _pct(curr, base):
                            try:
                                if base is None or float(base) == 0:
                                    return 0
                                return (float(curr) - float(base)) / float(base) * 100
                            except Exception:
                                return 0

                        total_pct = _pct(total, (baseline.get('total_site_energy_kwh') if baseline else None))
                        eui_pct = _pct(eui, (baseline.get('eui_kwh_per_m2') if baseline else None))
                        cooling_pct = _pct(cooling, (baseline.get('total_cooling_kwh_per_m2') if baseline else None))
                        heating_pct = _pct(heating, (baseline.get('total_heating_kwh_per_m2') if baseline else None))

                        summary_rows.append({
                            'workflow': workflow_id,
                            'best_iter': wd.get('best_iteration', 0),
                            'total': total,
                            'eui': eui,
                            'cooling': cooling,
                            'heating': heating,
                            'total_pct': total_pct,
                            'eui_pct': eui_pct,
                            'cooling_pct': cooling_pct,
                            'heating_pct': heating_pct
                        })
                    else:
                        summary_rows.append({
                            'workflow': workflow_id,
                            'best_iter': 0,
                            'total': None,
                            'eui': None,
                            'cooling': None,
                            'heating': None,
                            'total_pct': 0,
                            'eui_pct': 0,
                            'cooling_pct': 0,
                            'heating_pct': 0
                        })

                self.logger.info("\n【各工作流最优能耗对比】")
                self.logger.info(f"{'Workflow':<12} {'BestIter':<8} {'TotalEnergy(kWh)':<22} {'EUI(kWh/m2)':<18} {'Cooling(kWh)':<18} {'Heating(kWh)':<18}")
                self.logger.info('=' * 100)
                for row in summary_rows:
                    def _fmt(v):
                        try:
                            return float(v)
                        except Exception:
                            return None

                    def _fmt_val_pct(val, pct):
                        if val is None:
                            return 'N/A'
                        try:
                            return f"{val:.2f} ({pct:+.1f}%)"
                        except Exception:
                            return str(val)

                    total = _fmt(row['total'])
                    eui = _fmt(row['eui'])
                    cooling = _fmt(row['cooling'])
                    heating = _fmt(row['heating'])

                    total_display = _fmt_val_pct(total, row.get('total_pct', 0)) if total is not None else 'N/A'
                    eui_display = _fmt_val_pct(eui, row.get('eui_pct', 0)) if eui is not None else 'N/A'
                    cooling_display = _fmt_val_pct(cooling, row.get('cooling_pct', 0)) if cooling is not None else 'N/A'
                    heating_display = _fmt_val_pct(heating, row.get('heating_pct', 0)) if heating is not None else 'N/A'

                    self.logger.info(f"{row['workflow']:<12} {row['best_iter']:<8} {total_display:<28} {eui_display:<22} {cooling_display:<22} {heating_display:<22}")
                self.logger.info('\n')
            except Exception:
                pass
            if global_best and global_best_workflow:
                self.logger.info(f"\n{'─'*80}")
                self.logger.info(f"【🏆 全局最优方案】{global_best_workflow}")
                self.logger.info(f"{'─'*80}")
                self.logger.info(f"总建筑能耗: {global_best['total_site_energy_kwh']} kWh")
                self.logger.info(f"单位面积能耗: {global_best['eui_kwh_per_m2']} kWh/m²")
                self.logger.info(f"制冷能耗: {global_best['total_cooling_kwh_per_m2']} kWh/m²")
                self.logger.info(f"供暖能耗: {global_best['total_heating_kwh_per_m2']} kWh/m²")
                
                # 计算全局最优的4个指标与基准的变化 - 检查 iteration_history 是否为空
                if all_workflows[global_best_workflow]['iteration_history'] and len(all_workflows[global_best_workflow]['iteration_history']) > 0:
                    baseline_metrics = all_workflows[global_best_workflow]['iteration_history'][0]['metrics']
                    
                    # 计算4个指标的变化
                    total_energy_saved = baseline_metrics['total_site_energy_kwh'] - global_best['total_site_energy_kwh']
                    total_energy_pct = (total_energy_saved / baseline_metrics['total_site_energy_kwh'] * 100) if baseline_metrics['total_site_energy_kwh'] > 0 else 0
                    
                    eui_saved = baseline_metrics['eui_kwh_per_m2'] - global_best['eui_kwh_per_m2']
                    eui_pct = (eui_saved / baseline_metrics['eui_kwh_per_m2'] * 100) if baseline_metrics['eui_kwh_per_m2'] > 0 else 0
                    
                    cooling_saved = baseline_metrics['total_cooling_kwh_per_m2'] - global_best['total_cooling_kwh_per_m2']
                    cooling_pct = (cooling_saved / baseline_metrics['total_cooling_kwh_per_m2'] * 100) if baseline_metrics['total_cooling_kwh_per_m2'] > 0 else 0
                    
                    heating_saved = baseline_metrics['total_heating_kwh_per_m2'] - global_best['total_heating_kwh_per_m2']
                    heating_pct = (heating_saved / baseline_metrics['total_heating_kwh_per_m2'] * 100) if baseline_metrics['total_heating_kwh_per_m2'] > 0 else 0
                    
                    # 输出4个指标的节能百分比
                    self.logger.info("【较基准节能汇总】")
                    self.logger.info(f"  - 总建筑能耗: {total_energy_saved:+.2f} kWh ({total_energy_pct:+.1f}%)")
                    self.logger.info(f"  - 单位面积能耗: {eui_saved:+.2f} kWh/m² ({eui_pct:+.1f}%)")
                    self.logger.info(f"  - 制冷能耗: {cooling_saved:+.2f} kWh/m² ({cooling_pct:+.1f}%)")
                    self.logger.info(f"  - 供暖能耗: {heating_saved:+.2f} kWh/m² ({heating_pct:+.1f}%)")
                    
                    # 保存最优IDF路径 - 检查索引是否合法
                    iteration_history = all_workflows[global_best_workflow]['iteration_history']
                    best_iteration = all_workflows[global_best_workflow]['best_iteration']
                    if best_iteration is not None and 0 <= best_iteration < len(iteration_history):
                        best_idf_path = iteration_history[best_iteration]['idf_path']
                        self.logger.info(f"最优IDF文件: {best_idf_path}")
                    else:
                        self.logger.warning(f"⚠️ 无效的最优轮次索引: {best_iteration}")
                else:
                    self.logger.warning("⚠️ 全局最优方案所在工作流无迭代历史记录")

                # ========== 打印全局最优参数逐项对比（格式同单工作流） ==========
                try:
                    if global_best and global_best_workflow:
                        gh_iteration_history = all_workflows[global_best_workflow].get('iteration_history', [])
                        gh_best_iter = all_workflows[global_best_workflow].get('best_iteration', 0)
                        if gh_best_iter is not None and gh_iteration_history and 0 <= gh_best_iter < len(gh_iteration_history):
                            gh_best_idf = gh_iteration_history[gh_best_iter].get('idf_path')
                            gh_lines = self._format_cumulative_parameter_detail_lines(gh_iteration_history)
                            if not gh_lines:
                                gh_lines = self._format_optimal_parameters(self.idf_path, gh_best_idf)
                            # 写到汇总日志（无需额外前缀，因为已在全局上下文）
                            for ln in gh_lines:
                                self.logger.info(ln)
                            # 同时写入该工作流的专属日志（如果存在且尚未为该工作流写过相同最优输出）
                            wlogger = all_workflows[global_best_workflow].get('logger')
                            if wlogger:
                                if global_best_workflow not in printed_workflow_optimal:
                                    for ln in gh_lines:
                                        wlogger.info(ln)
                                    printed_workflow_optimal.add(global_best_workflow)
                                else:
                                    # 如果已在先前为该工作流写过最优详情，则跳过写入以避免重复
                                    self.logger.debug(f"已为{global_best_workflow}写入最优详情，跳过重复写入到其工作流日志")
                        else:
                            self.logger.info("全局最优没有有效IDF路径，跳过详细参数对比输出")
                except Exception as _e:
                    self.logger.warning(f"打印全局最优参数逐项对比时出错: {_e}")
            
            # Token使用统计
            self.logger.info(f"{'─'*80}")
            self.logger.info("【Token使用统计】")
            self.logger.info(f"{'─'*80}")
            self.logger.info(f"总Token消耗: {self.total_tokens_used}")
            self.logger.info(f"LLM调用次数: {self.llm_calls_count}")
            if self.llm_calls_count > 0:
                avg_tokens = self.total_tokens_used / self.llm_calls_count
                self.logger.info(f"平均每次Token数: {avg_tokens:.2f}")

            # 全局耗时统计（并行总时长 + 各工作流累计LLM/模拟时长）
            total_llm_duration = 0.0
            total_sim_duration = 0.0
            for _wid, _wf in all_workflows.items():
                total_llm_duration += float(_wf.get('llm_total_duration_sec', 0.0) or 0.0)
                total_sim_duration += float(_wf.get('sim_total_duration_sec', 0.0) or 0.0)

            self.logger.info(f"{'─'*80}")
            self.logger.info("【全局耗时统计】")
            self.logger.info(f"{'─'*80}")
            self.logger.info(f"并行流程总耗时: {float(getattr(self, 'parallel_total_duration_sec', 0.0) or 0.0):.2f}s")
            self.logger.info(f"LLM总耗时(各工作流累计): {total_llm_duration:.2f}s")
            self.logger.info(f"模拟总耗时(各工作流累计): {total_sim_duration:.2f}s")

            # 生成并行可视化曲线：每个工作流单独图 + 所有工作流汇总图
            self._generate_parallel_energy_plots(all_workflows)
            
            self.logger.info(f"{'='*80}")
            self.logger.info("【并行优化循环完成】")
            self.logger.info(f"{'='*80}\n")
            
        except Exception as e:
            self.logger.error(f"最终报告汇总异常: {e}", exc_info=True)

    def _format_parameter_detail_lines(self, target_updates):
        """把本轮实际执行的修改计划格式化为可缓存的参数详情文本。"""
        if not target_updates:
            return ["未检测到参数修改（可能原始文件和优化文件相同）"]

        def _fmt_num(n):
            try:
                n = float(n)
            except Exception:
                return str(n)
            an = abs(n)
            if an == 0:
                return "0"
            if an < 1e-4:
                return f"{n:.8f}"
            if an < 1e-2:
                return f"{n:.6f}"
            if an < 1:
                return f"{n:.4f}"
            if an < 1000:
                return f"{n:.2f}"
            return f"{n:.2f}"

        lines = []
        object_types = sorted({u.get('type') for u in target_updates if u.get('type')})
        lines.append(f"【修改对象类型】({len(object_types)}种)")
        lines.append(', '.join(object_types))
        lines.append("")
        lines.append("【统计口径说明】仅统计当前轮实际执行且产生净变化的字段；已跳过无效修改与未变化项")
        lines.append(f"【参数修改详情】(共{len(target_updates)}项修改)")

        current_obj_type = None
        for mod in sorted(target_updates, key=lambda x: (str(x.get('type', '')), str(x.get('name', '')))):
            obj_type = mod.get('type', '')
            if obj_type != current_obj_type:
                current_obj_type = obj_type
                lines.append(f"\n━━ {current_obj_type} ━━")

            obj_name = mod.get('name', '')
            field = mod.get('field', '')
            baseline = mod.get('old_value')
            optimal = mod.get('value')

            try:
                baseline_num = float(baseline)
                optimal_num = float(optimal)
                baseline_str = _fmt_num(baseline_num)
                optimal_str = _fmt_num(optimal_num)
                change_str = f"{baseline_str} → {optimal_str}"
                pct_str = ""
                if baseline_num != 0:
                    change_pct = ((optimal_num - baseline_num) / baseline_num) * 100
                    if change_pct != 0:
                        pct_str = f"({change_pct:+.2f}%)"
                lines.append(f"  • {obj_name}")
                lines.append(f"    └─ {field}: {change_str} {pct_str}")
            except Exception:
                change_str = f"{baseline} → {optimal}"
                lines.append(f"  • {obj_name}")
                lines.append(f"    └─ {field}: {change_str}")

        return lines

    def _format_cumulative_parameter_detail_lines(self, iteration_history):
        """汇总截至当前所有轮次的修改（基于每轮缓存），用于最终报告。"""
        if not iteration_history:
            return ["未检测到参数修改（迭代历史为空）"]

        aggregated = {}
        total_events = 0

        for item in iteration_history:
            iteration = item.get('iteration')
            updates = list(item.get('parameter_updates', []) or [])
            if not updates:
                continue

            for upd in updates:
                obj_type = str(upd.get('type', '') or '')
                obj_name = str(upd.get('name', '') or '')
                field = str(upd.get('field', '') or '')
                key = (obj_type, obj_name, field)

                if key not in aggregated:
                    aggregated[key] = {
                        'type': obj_type,
                        'name': obj_name,
                        'field': field,
                        'first_old_value': upd.get('old_value'),
                        'latest_value': upd.get('value'),
                        'first_iteration': iteration,
                        'last_iteration': iteration,
                        'count': 1,
                    }
                else:
                    aggregated[key]['latest_value'] = upd.get('value')
                    aggregated[key]['last_iteration'] = iteration
                    aggregated[key]['count'] = int(aggregated[key].get('count', 0)) + 1

                total_events += 1

        if not aggregated:
            return ["未检测到参数修改（缓存为空或仅有基准轮）"]

        def _fmt_num(n):
            try:
                n = float(n)
            except Exception:
                return str(n)
            an = abs(n)
            if an == 0:
                return "0"
            if an < 1e-4:
                return f"{n:.8f}"
            if an < 1e-2:
                return f"{n:.6f}"
            if an < 1:
                return f"{n:.4f}"
            if an < 1000:
                return f"{n:.2f}"
            return f"{n:.2f}"

        lines = []
        object_types = sorted({v.get('type') for v in aggregated.values() if v.get('type')})
        lines.append(f"【修改对象类型】({len(object_types)}种)")
        lines.append(', '.join(object_types))
        lines.append("")
        lines.append("【统计口径说明】统计截至当前轮次所有修改事件的汇总（跨轮次聚合，不仅限最优单轮）")
        lines.append(f"【参数修改详情】(累计事件{total_events}项，累计唯一字段{len(aggregated)}项)")

        current_obj_type = None
        ordered = sorted(aggregated.values(), key=lambda x: (str(x.get('type', '')), str(x.get('name', '')), str(x.get('field', ''))))
        for mod in ordered:
            obj_type = mod.get('type', '')
            if obj_type != current_obj_type:
                current_obj_type = obj_type
                lines.append(f"\n━━ {current_obj_type} ━━")

            obj_name = mod.get('name', '')
            field = mod.get('field', '')
            baseline = mod.get('first_old_value')
            optimal = mod.get('latest_value')
            count = int(mod.get('count', 0) or 0)
            first_iter = mod.get('first_iteration')
            last_iter = mod.get('last_iteration')

            try:
                baseline_num = float(baseline)
                optimal_num = float(optimal)
                baseline_str = _fmt_num(baseline_num)
                optimal_str = _fmt_num(optimal_num)
                change_str = f"{baseline_str} → {optimal_str}"
                pct_str = ""
                if baseline_num != 0:
                    change_pct = ((optimal_num - baseline_num) / baseline_num) * 100
                    if change_pct != 0:
                        pct_str = f"({change_pct:+.2f}%)"
                lines.append(f"  • {obj_name}")
                lines.append(
                    f"    └─ {field}: {change_str} {pct_str} "
                    f"[累计修改{count}次，首次第{first_iter}轮，最近第{last_iter}轮]"
                )
            except Exception:
                change_str = f"{baseline} → {optimal}"
                lines.append(f"  • {obj_name}")
                lines.append(
                    f"    └─ {field}: {change_str} "
                    f"[累计修改{count}次，首次第{first_iter}轮，最近第{last_iter}轮]"
                )

        return lines

    def _format_optimal_parameters(self, baseline_idf_path, optimal_idf_path):
        """比较基准IDF与最优IDF，生成逐项参数修改的文本行列表（不直接写日志）。

        返回: list[str]，每一行为一条待写入日志的文本
        """
        if not hasattr(self, '_optimal_parameter_lines_cache'):
            self._optimal_parameter_lines_cache = {}

        lines = []
        if not os.path.exists(optimal_idf_path):
            lines.append(f"最优IDF文件不存在: {optimal_idf_path}")
            return lines

        cache_key = None
        try:
            baseline_abs = os.path.abspath(baseline_idf_path)
            optimal_abs = os.path.abspath(optimal_idf_path)
            cache_key = (
                baseline_abs,
                optimal_abs,
                os.path.getmtime(baseline_abs) if os.path.exists(baseline_abs) else None,
                os.path.getmtime(optimal_abs) if os.path.exists(optimal_abs) else None,
            )
            cached = self._optimal_parameter_lines_cache.get(cache_key)
            if cached is not None:
                return list(cached)
        except Exception:
            cache_key = None

        try:
            baseline_idf = IDF(baseline_idf_path)
            optimal_idf = IDF(optimal_idf_path)

            modifications = []
            modified_objects = set()

            for obj_type in optimal_idf.idfobjects:
                if obj_type not in baseline_idf.idfobjects:
                    continue

                baseline_objs = {getattr(o, 'Name', str(i)): o for i, o in enumerate(baseline_idf.idfobjects[obj_type])}
                optimal_objs = {getattr(o, 'Name', str(i)): o for i, o in enumerate(optimal_idf.idfobjects[obj_type])}

                for obj_name in optimal_objs:
                    if obj_name not in baseline_objs:
                        continue

                    baseline_obj = baseline_objs[obj_name]
                    optimal_obj = optimal_objs[obj_name]

                    for field in optimal_obj.fieldnames:
                        try:
                            baseline_val = getattr(baseline_obj, field, None)
                            optimal_val = getattr(optimal_obj, field, None)
                            if baseline_val != optimal_val:
                                if field.lower() not in ['name', 'type']:
                                    try:
                                        baseline_num = float(baseline_val) if baseline_val is not None and str(baseline_val) != '' else 0
                                        optimal_num = float(optimal_val) if optimal_val is not None and str(optimal_val) != '' else 0
                                        if baseline_num != optimal_num:
                                            change_pct = ((optimal_num - baseline_num) / baseline_num * 100) if baseline_num != 0 else 0
                                            modifications.append({
                                                'object_type': obj_type,
                                                'object_name': obj_name,
                                                'field': field,
                                                'baseline_value': baseline_num,
                                                'optimal_value': optimal_num,
                                                'change_pct': change_pct
                                            })
                                            modified_objects.add(obj_type)
                                    except (ValueError, TypeError):
                                        if str(baseline_val) != str(optimal_val):
                                            modifications.append({
                                                'object_type': obj_type,
                                                'object_name': obj_name,
                                                'field': field,
                                                'baseline_value': baseline_val,
                                                'optimal_value': optimal_val,
                                                'change_pct': 'N/A'
                                            })
                                            modified_objects.add(obj_type)
                        except Exception:
                            continue

            # format lines similar to 原始单工作流格式
            if modifications:
                lines.append(f"【修改对象类型】({len(modified_objects)}种)")
                lines.append(', '.join(sorted(modified_objects)))
                lines.append("")
                lines.append("【统计口径说明】仅统计基准IDF与最优IDF之间的净变化；中途尝试、回退或被覆盖的修改不计入")
                lines.append(f"【参数修改详情】(共{len(modifications)}项修改)")

                current_obj_type = None
                def _fmt_num(n):
                    try:
                        n = float(n)
                    except Exception:
                        return str(n)
                    an = abs(n)
                    if an == 0:
                        return "0"
                    if an < 1e-4:
                        return f"{n:.8f}"
                    if an < 1e-2:
                        return f"{n:.6f}"
                    if an < 1:
                        return f"{n:.4f}"
                    if an < 1000:
                        return f"{n:.2f}"
                    return f"{n:.2f}"

                for mod in sorted(modifications, key=lambda x: (x['object_type'], x['object_name'])):
                    if mod['object_type'] != current_obj_type:
                        current_obj_type = mod['object_type']
                        lines.append(f"\n━━ {current_obj_type} ━━")

                    obj_name = mod['object_name']
                    field = mod['field']
                    baseline = mod['baseline_value']
                    optimal = mod['optimal_value']
                    change_pct = mod['change_pct']

                    if isinstance(change_pct, str):
                        change_str = f"{baseline} → {optimal}"
                        lines.append(f"  • {obj_name}")
                        lines.append(f"    └─ {field}: {change_str}")
                    else:
                        # 使用更高精度输出，避免非常小的数被截断为0
                        baseline_str = _fmt_num(baseline)
                        optimal_str = _fmt_num(optimal)
                        change_str = f"{baseline_str} → {optimal_str}"
                        pct_str = f"({change_pct:+.2f}%)" if change_pct != 0 else ""
                        lines.append(f"  • {obj_name}")
                        lines.append(f"    └─ {field}: {change_str} {pct_str}")
            else:
                lines.append("未检测到参数修改（可能原始文件和优化文件相同）")

            if cache_key is not None:
                self._optimal_parameter_lines_cache[cache_key] = list(lines)
                if len(self._optimal_parameter_lines_cache) > 10:
                    oldest_key = next(iter(self._optimal_parameter_lines_cache))
                    self._optimal_parameter_lines_cache.pop(oldest_key, None)

            return lines
        except Exception as e:
            return [f"解析最优方案修改详情时出错: {e}"]


class IterationReporting:
    def _print_iteration_savings(self, metrics, iteration):
        """打印每轮节能明细（终端+日志）"""
        if not self.iteration_history:
            return

        baseline_metrics = self.iteration_history[0]['metrics']

        def _safe_pct(saved_value, base_value):
            if base_value == 0:
                return 0.0
            return saved_value / base_value * 100

        total_saved_vs_baseline = baseline_metrics['total_site_energy_kwh'] - metrics['total_site_energy_kwh']
        eui_saved_vs_baseline = baseline_metrics['eui_kwh_per_m2'] - metrics['eui_kwh_per_m2']
        cooling_saved_vs_baseline = baseline_metrics['total_cooling_kwh_per_m2'] - metrics['total_cooling_kwh_per_m2']
        heating_saved_vs_baseline = baseline_metrics['total_heating_kwh_per_m2'] - metrics['total_heating_kwh_per_m2']

        self.logger.info("\n【本轮节能明细（相对初始基准）】")
        self.logger.info(
            f"- 总建筑能耗: {total_saved_vs_baseline:+.2f} kWh "
            f"({_safe_pct(total_saved_vs_baseline, baseline_metrics['total_site_energy_kwh']):+.2f}%)"
        )
        self.logger.info(
            f"- 单位面积总建筑能耗(EUI): {eui_saved_vs_baseline:+.2f} kWh/m² "
            f"({_safe_pct(eui_saved_vs_baseline, baseline_metrics['eui_kwh_per_m2']):+.2f}%)"
        )
        self.logger.info(
            f"- 制冷能耗: {cooling_saved_vs_baseline:+.2f} kWh/m² "
            f"({_safe_pct(cooling_saved_vs_baseline, baseline_metrics['total_cooling_kwh_per_m2']):+.2f}%)"
        )
        self.logger.info(
            f"- 供暖能耗: {heating_saved_vs_baseline:+.2f} kWh/m² "
            f"({_safe_pct(heating_saved_vs_baseline, baseline_metrics['total_heating_kwh_per_m2']):+.2f}%)"
        )

        if iteration > 0 and len(self.iteration_history) >= 2:
            prev_metrics = self.iteration_history[-2]['metrics']

            total_saved_vs_prev = prev_metrics['total_site_energy_kwh'] - metrics['total_site_energy_kwh']
            eui_saved_vs_prev = prev_metrics['eui_kwh_per_m2'] - metrics['eui_kwh_per_m2']
            cooling_saved_vs_prev = prev_metrics['total_cooling_kwh_per_m2'] - metrics['total_cooling_kwh_per_m2']
            heating_saved_vs_prev = prev_metrics['total_heating_kwh_per_m2'] - metrics['total_heating_kwh_per_m2']

            self.logger.info("【本轮节能明细（相对上一轮）】")
            self.logger.info(
                f"- 总建筑能耗: {total_saved_vs_prev:+.2f} kWh "
                f"({_safe_pct(total_saved_vs_prev, prev_metrics['total_site_energy_kwh']):+.2f}%)"
            )
            self.logger.info(
                f"- 单位面积总建筑能耗(EUI): {eui_saved_vs_prev:+.2f} kWh/m² "
                f"({_safe_pct(eui_saved_vs_prev, prev_metrics['eui_kwh_per_m2']):+.2f}%)"
            )
            self.logger.info(
                f"- 制冷能耗: {cooling_saved_vs_prev:+.2f} kWh/m² "
                f"({_safe_pct(cooling_saved_vs_prev, prev_metrics['total_cooling_kwh_per_m2']):+.2f}%)"
            )
            self.logger.info(
                f"- 供暖能耗: {heating_saved_vs_prev:+.2f} kWh/m² "
                f"({_safe_pct(heating_saved_vs_prev, prev_metrics['total_heating_kwh_per_m2']):+.2f}%)"
            )
