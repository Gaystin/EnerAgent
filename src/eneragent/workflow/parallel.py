from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import copy
from time import perf_counter


class ParallelWorkflowRunner:
    def run_optimization_loop(self, max_iterations=None):
        """运行并行工作流优化循环 - 5条工作流同时进行
        
        直接复制原有的单工作流逻辑 5 遍并行执行，不改变任何 prompt、代码逻辑、字段修改规则等。
        """
        if max_iterations is None:
            max_iterations = int(self.max_iterations_cap)

        self.logger.info(f"\n{'█'*80}")
        self.logger.info(f"启动{max_iterations}轮迭代优化 (并行{self.num_workflows}条工作流)")
        self.logger.info("执行模型说明：工作流在线程池并行推进；日志会按完成先后交错显示，不代表串行执行")
        target_enabled = bool(getattr(self, 'early_stop_target_enabled', True))
        convergence_enabled = bool(getattr(self, 'early_stop_convergence_enabled', True))

        if convergence_enabled and target_enabled:
            self.logger.info(
                f"早停策略：目标节能率≥{self.early_stop_target_total_saving_pct:.2f}% 或最近"
                f"{self.early_stop_convergence_patience}轮节能率变化≤{self.early_stop_min_delta_pct:.2f}个百分点"
            )
        elif convergence_enabled:
            self.logger.info(
                f"早停策略：收敛优先。最近{self.early_stop_convergence_patience}轮"
                f"节能率变化≤{self.early_stop_min_delta_pct:.2f}个百分点时停止"
            )
        elif target_enabled:
            self.logger.info(
                f"早停策略：仅当目标节能率达到≥{self.early_stop_target_total_saving_pct:.2f}%时停止，"
                f"用于评估达到目标所需最小迭代轮次"
            )
        else:
            self.logger.info("早停策略：已禁用（将运行到最大迭代轮次）")
        self.logger.info(f"{'█'*80}\n")
        
        parallel_start = perf_counter()

        # 并行调用 5 条工作流的优化循环
        with ThreadPoolExecutor(max_workers=self.num_workflows) as executor:
            futures = []
            for workflow_id in self.workflows.keys():
                # Agents use instance attributes for the active round. Keep them worker-local.
                # The registry, synchronization lock, logger and client remain shared.
                worker = copy(self)
                worker.initialize_climate_agent()
                if getattr(self, "knowledge_base", None) is not None:
                    worker.knowledge_base = copy(self.knowledge_base)
                    worker.knowledge_base._modifiable_fields_cache = {}
                future = executor.submit(
                    worker._single_workflow_optimization_loop,
                    workflow_id,
                    max_iterations
                )
                futures.append(future)
            
            # 等待所有工作流完成
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as e:
                    self.logger.error(f"工作流优化出错: {e}")

            self.parallel_total_duration_sec = perf_counter() - parallel_start
            self.logger.info(f"【计时】【总】并行流程总耗时(墙钟时间): {self.parallel_total_duration_sec:.2f}s")
        
        # 所有工作流完成后汇总报告
        self._print_parallel_final_report()
