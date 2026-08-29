"""EnerAgent five-agent EnergyPlus optimization workflow framework."""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from threading import Lock
from time import perf_counter

SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


from eneragent.agent.simulation.agent import SimulationAgent
from eneragent.agent.decision.agent import DecisionAgent
from eneragent.agent.optimization.agent import OptimizationAgent
from eneragent.agent.climate.agent import ClimateAgent
from eneragent.agent.context.agent import ContextAgent
from eneragent.logging.setup import LoggingSetup
from eneragent.logging.workflow_handler import WorkflowLogHandler
from eneragent.reporting.summaries import IterationReporting, WorkflowReporting
from eneragent.reporting.plots import WorkflowPlots
from eneragent.workflow.state import WorkflowStateManagement, create_workflow_state
from eneragent.workflow.early_stop import EarlyStopPolicy
from eneragent.workflow.parallel import ParallelWorkflowRunner

os.environ.setdefault("MPLBACKEND", "Agg")


class EnergyPlusWorkflow(
    SimulationAgent,
    DecisionAgent,
    OptimizationAgent,
    ClimateAgent,
    ContextAgent,
    LoggingSetup,
    WorkflowLogHandler,
    WorkflowReporting,
    WorkflowPlots,
    WorkflowStateManagement,
    EarlyStopPolicy,
    ParallelWorkflowRunner,
    IterationReporting,
):
    def __init__(
        self,
        idf_path,
        idd_path,
        api_key_path,
        epw_path="weather.epw",
        log_dir="optimization_logs_并行",
        optimization_dir="optimization_results_并行",
        plot_dir="optimization_plot_并行",
        num_workflows=1,
        city_name=None,
        optimization_mode="target",
    ):
        self.idf_path = idf_path
        self.idd_path = idd_path
        self.epw_path = epw_path
        self.city_name = city_name
        self.log_dir = log_dir
        self.optimization_dir = optimization_dir
        self.plot_dir = plot_dir
        self._log_context = threading.local()

        os.makedirs(log_dir, exist_ok=True)
        os.makedirs(optimization_dir, exist_ok=True)
        os.makedirs(plot_dir, exist_ok=True)
        self.logger = self._setup_logging()
        self.logger.info("=" * 80)
        self.logger.info("EnergyPlus 5轮迭代优化系统启动")
        self.logger.info("=" * 80)

        self.initialize_simulation_agent(idf_path, idd_path, epw_path)
        self.initialize_decision_agent(idd_path, idf_path, api_key_path)

        self.num_workflows = num_workflows
        self.workflows = {}
        self.workflows_lock = Lock()
        self.logger.info(f"初始化{num_workflows}条并行工作流")
        self.optimization_mode = self._normalize_optimization_mode(optimization_mode)

        self.early_stop_enabled = True
        self.early_stop_target_total_saving_pct = 50.0
        self.early_stop_min_iterations = 2
        self.early_stop_convergence_patience = 5
        self.early_stop_min_delta_pct = 0.2
        self.max_iterations_cap = 50

        self.initialize_context_agent()
        self.initialize_climate_agent()
        self.initialize_optimization_agent()
        self.logger.info(
            f"优化模式: {self.optimization_mode} "
            f"(target_enabled={self.early_stop_target_enabled}, "
            f"convergence_enabled={self.early_stop_convergence_enabled})"
        )

        for index in range(num_workflows):
            workflow_id = f"workflow_{index + 1}"
            workflow_logger = self._setup_workflow_logger(workflow_id)
            self.workflows[workflow_id] = create_workflow_state(idf_path, workflow_logger)

        self.best_metrics_global = None
        self.best_workflow_id = None
        self.best_metrics = None
        self.best_iteration = 0
        self.iteration_history = []
        self.current_idf_path = idf_path
        self.parallel_total_duration_sec = 0.0

    def _normalize_optimization_mode(self, mode):
        """标准化优化模式，仅允许 target 或 convergence。"""
        m = str(mode or "target").strip().lower()
        if m in ("target", "goal", "达标", "达标优先"):
            return "target"
        if m in ("convergence", "收敛", "收敛早停"):
            return "convergence"
        self.logger.warning(f"未知optimization_mode='{mode}'，已回退为target模式")
        return "target"






    def _single_workflow_optimization_loop(self, workflow_id, max_iterations):
        """单工作流优化循环 - 直接复制原有的单工作流逻辑
        
        参数:
            workflow_id: 工作流ID（如 "workflow_1"）
            max_iterations: 最大迭代次数
        """
        thread_handler = self._attach_workflow_thread_handler(workflow_id)
        workflow_start = perf_counter()
        try:
            self._log_context.workflow_id = workflow_id
            self.logger.info(f"\n{'█'*80}")
            self.logger.info(f"启动{max_iterations}轮迭代优化（第0轮为基准模拟）")
            self.logger.info(f"{'█'*80}\n")

            for iteration in range(0, max_iterations + 1):
                self.logger.info(f"\n{'═'*80}")
                self.logger.info(f"【第{iteration}轮/{max_iterations}】")
                self.logger.info(f"{'═'*80}\n")
                self._log_context.iteration = iteration

                with self.workflows_lock:
                    current_idf_path = self.workflows[workflow_id]['current_idf_path']
                    self.current_idf_path = current_idf_path
                    self.current_workflow_id = workflow_id
                    self.iteration_history = self.workflows[workflow_id]['iteration_history']
                    self.best_metrics = self.workflows[workflow_id]['best_metrics']
                    self.best_iteration = self.workflows[workflow_id]['best_iteration']
                    self.field_modification_history = dict(self.workflows[workflow_id].get('field_modification_history', {}))
                    self.last_round_fields = set(self.workflows[workflow_id].get('last_round_fields', set()))

                if iteration == 0:
                    sim_idf = current_idf_path
                    iter_name = "initial_baseline"
                else:
                    with self.workflows_lock:
                        current_metrics = self.workflows[workflow_id]['best_metrics']
                    if not current_metrics:
                        self.logger.error(f"第{iteration}轮无有效指标，中断优化")
                        break

                    # 生成优化建议（保持原逻辑）
                    with self.workflows_lock:
                        self.current_idf_path = self.workflows[workflow_id]['current_idf_path']
                        self.current_workflow_id = workflow_id
                        self.iteration_history = self.workflows[workflow_id]['iteration_history']
                        self.field_modification_history = dict(self.workflows[workflow_id].get('field_modification_history', {}))
                        self.last_round_fields = set(self.workflows[workflow_id].get('last_round_fields', set()))
                    plan = self.generate_optimization_suggestions(current_metrics, iteration)
                    if not plan:
                        self.logger.warning(f"第{iteration}轮LLM无法生成建议，使用默认方案")
                        plan = self._get_default_suggestions(iteration)
                    if not plan:
                        self.logger.error(f"第{iteration}轮无有效计划，中断优化")
                        break

                    # 应用优化（保持并行安全）
                    candidate_modified_idf = None
                    # 仅统计每轮最终执行的建议（中间重试不统计）
                    self._update_suggestion_frequency_for_workflow(workflow_id, plan)
                    with self.workflows_lock:
                        self.current_idf_path = self.workflows[workflow_id]['current_idf_path']
                        self.current_workflow_id = workflow_id
                        self.iteration_history = self.workflows[workflow_id]['iteration_history']
                        self.field_modification_history = dict(self.workflows[workflow_id].get('field_modification_history', {}))
                        self.last_round_fields = set(self.workflows[workflow_id].get('last_round_fields', set()))
                        modified_idf_path = self.apply_optimization(plan, iteration)
                        self.workflows[workflow_id]['field_modification_history'] = dict(self.field_modification_history)
                        self.workflows[workflow_id]['last_round_fields'] = set(self.last_round_fields)

                    if not modified_idf_path or not os.path.exists(modified_idf_path):
                        self.logger.warning(f"第{iteration}轮优化应用失败，使用当前IDF重新运行")
                        sim_idf = current_idf_path
                    else:
                        sim_idf = modified_idf_path
                        candidate_modified_idf = modified_idf_path

                    iter_name = f"iteration_{iteration}"

                sim_dir = self.run_simulation(sim_idf, iter_name, workflow_id=workflow_id)
                if not sim_dir:
                    self.logger.error(f"第{iteration}轮模拟失败，中断优化")
                    break

                metrics = self.extract_metrics(sim_dir)
                if not metrics:
                    self.logger.error(f"第{iteration}轮无法提取能耗数据，中断优化")
                    break

                # 仅在新IDF模拟与提取都成功后，才把它确认为工作流当前IDF
                if iteration > 0 and 'candidate_modified_idf' in locals() and candidate_modified_idf and os.path.exists(candidate_modified_idf):
                    with self.workflows_lock:
                        self.workflows[workflow_id]['current_idf_path'] = candidate_modified_idf

                with self.workflows_lock:
                    self.workflows[workflow_id]['iteration_history'].append({
                        'iteration': iteration,
                        'metrics': metrics,
                        'idf_path': sim_idf,
                        'plan_description': '基准模拟' if iteration == 0 else '优化方案',
                        'is_early_stop_trigger_iteration': False,
                        'early_stop_reason': '',
                        'parameter_detail_lines': list(self.workflows[workflow_id].get('last_parameter_detail_lines', []) or []),
                        'parameter_updates': list(self.workflows[workflow_id].get('last_parameter_updates', []) or [])
                    })
                    self.iteration_history = self.workflows[workflow_id]['iteration_history']
                    self.best_metrics = self.workflows[workflow_id]['best_metrics']
                    self.best_iteration = self.workflows[workflow_id]['best_iteration']

                self._print_iteration_savings(metrics, iteration)
                self.update_best_metrics(metrics, iteration)

                delta_saved_for_effectiveness = None
                with self.workflows_lock:
                    self.workflows[workflow_id]['best_metrics'] = self.best_metrics
                    self.workflows[workflow_id]['best_iteration'] = self.best_iteration
                    self.workflows[workflow_id]['field_modification_history'] = dict(self.field_modification_history)
                    self.workflows[workflow_id]['last_round_fields'] = set(self.last_round_fields)

                    # 记录本轮相对上一轮的实际收益，供后续LLM学习有效字段
                    if iteration > 0 and len(self.workflows[workflow_id]['iteration_history']) >= 2:
                        prev_metrics = self.workflows[workflow_id]['iteration_history'][-2].get('metrics', {})
                        try:
                            prev_total = float(prev_metrics.get('total_site_energy_kwh', 0.0) or 0.0)
                            curr_total = float(metrics.get('total_site_energy_kwh', 0.0) or 0.0)
                            delta_saved_for_effectiveness = prev_total - curr_total
                        except Exception:
                            delta_saved_for_effectiveness = 0.0

                if delta_saved_for_effectiveness is not None:
                    self._update_effectiveness_history(workflow_id, delta_saved_for_effectiveness)

                should_stop, stop_reason = self._should_early_stop_workflow(workflow_id)
                if should_stop:
                    self.logger.info(f"【早停】第{iteration}轮后停止该工作流：{stop_reason}")
                    with self.workflows_lock:
                        wf = self.workflows.get(workflow_id, {})
                        history = wf.get('iteration_history', [])
                        if history:
                            history[-1]['is_early_stop_trigger_iteration'] = True
                            history[-1]['early_stop_reason'] = stop_reason
                    break
            
        except Exception as e:
            self.logger.error(f"优化循环异常: {e}", exc_info=True)
        finally:
            workflow_elapsed = perf_counter() - workflow_start
            suggestion_obj_freq = {}
            suggestion_field_freq = {}
            with self.workflows_lock:
                if workflow_id in self.workflows:
                    self.workflows[workflow_id]['workflow_total_duration_sec'] = workflow_elapsed
                    suggestion_obj_freq = dict(self.workflows[workflow_id].get('suggestion_object_frequency', {}) or {})
                    suggestion_field_freq = dict(self.workflows[workflow_id].get('suggestion_field_frequency', {}) or {})

            self.logger.info(f"【计时】[{workflow_id}] 工作流总耗时: {workflow_elapsed:.2f}s")

            # 输出每个工作流最终执行建议中的对象/字段出现频率（仅输出>0的项）
            if suggestion_obj_freq:
                self.logger.info("【优化建议对象出现频率（仅最终执行建议）】")
                for obj_key, count in sorted(suggestion_obj_freq.items(), key=lambda x: (-x[1], x[0])):
                    self.logger.info(f"  - {obj_key}: {count}次")
            else:
                self.logger.info("【优化建议对象出现频率（仅最终执行建议）】暂无记录")

            if suggestion_field_freq:
                self.logger.info("【优化建议字段出现频率（仅最终执行建议）】")
                for field_key, count in sorted(suggestion_field_freq.items(), key=lambda x: (-x[1], x[0])):
                    self.logger.info(f"  - {field_key}: {count}次")
            else:
                self.logger.info("【优化建议字段出现频率（仅最终执行建议）】暂无记录")

            if hasattr(self._log_context, 'workflow_id'):
                del self._log_context.workflow_id
            if hasattr(self._log_context, 'iteration'):
                del self._log_context.iteration
            self._detach_workflow_thread_handler(thread_handler)

if __name__ == "__main__":
    from eneragent.batch.cities import main

    main()
