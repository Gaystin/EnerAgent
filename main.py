"""
EnergyPlus 5-轮迭代优化闭环系统
完整实现：模拟→提取→LLM优化→修改→循环
"""
import json
import os
import re
import sqlite3
import subprocess
import logging
import sys
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from datetime import datetime
from time import perf_counter
from pathlib import Path
from collections import defaultdict
from eppy.modeleditor import IDF
from openai import OpenAI
from knowledge_base_components.knowledge_base import EnergyPlusKnowledgeBase
from agent.llm_iteration_agent import LLMIterationEfficiencyAgent
from agent.climate_adaptation_agent import ClimateAdaptationAgent

# 强制使用无界面绘图后端，避免Tkinter在多线程退出时触发Tcl_AsyncDelete崩溃
os.environ.setdefault("MPLBACKEND", "Agg")


class EnergyPlusOptimizer:
    """EnergyPlus 5轮并行工作流迭代自动优化系统"""
    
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
        optimization_mode="target"
    ):
        self.idf_path = idf_path
        self.idd_path = idd_path
        self.epw_path = epw_path
        self.city_name = city_name
        self.log_dir = log_dir
        self.optimization_dir = optimization_dir
        self.plot_dir = plot_dir
        # 线程级日志上下文：仅用于汇总日志添加[workflow_x]前缀
        self._log_context = threading.local()
        
        # 创建日志目录
        os.makedirs(log_dir, exist_ok=True)
        os.makedirs(self.optimization_dir, exist_ok=True)
        os.makedirs(self.plot_dir, exist_ok=True)
        
        # 初始化日志
        self.logger = self._setup_logging()
        
        self.logger.info("="*80)
        self.logger.info("EnergyPlus 5轮迭代优化系统启动")
        self.logger.info("="*80)
        
        # 验证文件
        if not os.path.exists(idf_path): 
            self.logger.error(f"IDF文件不存在: {idf_path}")
            raise FileNotFoundError(f"IDF not found: {idf_path}")
        if not os.path.exists(idd_path): 
            self.logger.error(f"IDD文件不存在: {idd_path}")
            raise FileNotFoundError(f"IDD not found: {idd_path}")
        if not os.path.exists(epw_path):
            self.logger.error(f"EPW文件不存在: {epw_path}")
            raise FileNotFoundError(f"EPW not found: {epw_path}")
        
        # 加载IDF
        try:
            IDF.setiddname(idd_path)
            self.base_idf = IDF(idf_path)
            self.logger.info(f"✓ IDF文件加载成功")
        except Exception as e:
            self.logger.error(f"加载IDF失败: {e}")
            raise
        
        # 初始化知识库（传入idf_path以分析实际可修改字段）
        try:
            self.knowledge_base = EnergyPlusKnowledgeBase(idd_path, idf_path)
            self.logger.info("✓ 知识库加载成功")
        except Exception as e:
            self.logger.warning(f"知识库加载失败: {e}")
            self.knowledge_base = None
        
        # 初始化OpenAI客户端
        try:
            with open(api_key_path, 'r') as f:
                api_key = f.read().strip()
            self.client = OpenAI(api_key=api_key)
            self.logger.info("✓ OpenAI客户端初始化成功")
        except Exception as e:
            self.logger.error(f"初始化OpenAI失败: {e}")
            self.client = None
        
        # 定位EnergyPlus
        self.eplus_exe = self._locate_energyplus()
        if not self.eplus_exe:
            self.logger.error("未找到EnergyPlus安装")
            raise RuntimeError("EnergyPlus not found")
        
        # 并行工作流配置
        self.num_workflows = num_workflows
        self.workflows = {}  # 存储各工作流的独立数据
        self.workflows_lock = Lock()  # 保护共享资源的锁
        self.logger.info(f"初始化{num_workflows}条并行工作流")

        # 优化模式开关：
        # - target: 达标优先（50%目标）
        # - convergence: 收敛早停优先
        self.optimization_mode = self._normalize_optimization_mode(optimization_mode)

        # 早停配置（基础参数）
        self.early_stop_enabled = True
        self.early_stop_target_total_saving_pct = 50.0      # 达到目标节能率可提前停止
        self.early_stop_min_iterations = 2                  # 至少完成基准+1轮后再判定
        self.early_stop_convergence_patience = 5            # 连续N次增益极小判定收敛
        self.early_stop_min_delta_pct = 0.2                   # 节能率变化阈值（百分点）
        self.max_iterations_cap = 50                        # 自动模式下的最大安全上限

        # 模式路由：不改动两种模式各自既有能力，仅决定启用组合
        if self.optimization_mode == "convergence":
            self.early_stop_target_enabled = False
            self.early_stop_convergence_enabled = True
            self.iteration_efficiency_agent = None  # 达标专属智能体在收敛模式关闭
        else:
            self.early_stop_target_enabled = True
            self.early_stop_convergence_enabled = False
            self.iteration_efficiency_agent = LLMIterationEfficiencyAgent(
                target_saving_pct=self.early_stop_target_total_saving_pct
            )

        self.logger.info(
            f"优化模式: {self.optimization_mode} "
            f"(target_enabled={self.early_stop_target_enabled}, "
            f"convergence_enabled={self.early_stop_convergence_enabled})"
        )
        self.climate_adaptation_agent = ClimateAdaptationAgent()
        
        # 初始化各工作流的数据结构
        for i in range(num_workflows):
            workflow_id = f"workflow_{i+1}"
            self.workflows[workflow_id] = {
                'best_metrics': None,
                'best_iteration': 0,
                'iteration_history': [],
                'current_idf_path': idf_path,
                'field_modification_history': {},
                'field_effectiveness': {},
                'object_effectiveness': {},
                'last_round_fields': set(),
                'suggestion_object_frequency': {},
                'suggestion_field_frequency': {},
                'suggestion_object_frequency_by_iteration': {},
                'suggestion_field_frequency_by_iteration': {},
                'last_parameter_detail_lines': [],
                'last_parameter_updates': [],
                'workflow_total_duration_sec': 0.0,
                'llm_total_duration_sec': 0.0,
                'sim_total_duration_sec': 0.0,
                'llm_call_records': [],
                'sim_call_records': [],
                'llm_token_records': [],
                'logger': self._setup_workflow_logger(workflow_id)  # 为每个workflow创建独立logger
            }
        
        # 全局最优指标（所有工作流中最优）
        self.best_metrics_global = None
        self.best_workflow_id = None
        
        # 初始化追踪数据（兼容旧版本）
        self.best_metrics = None
        self.best_iteration = 0
        self.iteration_history = []
        self.current_idf_path = idf_path  # 当前工作IDF
        
        # Token使用追踪
        self.total_tokens_used = 0
        self.llm_calls_count = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_cached_input_tokens = 0

        # 全局并行耗时统计
        self.parallel_total_duration_sec = 0.0
        
        # 当前优化建议文本（用于关键词检查）
        self.current_user_request = ""
        self.current_plan_context = ""
        self.current_building_mode = "冷热均衡"
        self.current_heating_to_cooling_ratio = None
        self.initial_sizing_temperature_baselines = {}
        self._building_mode_cached = False
        
        # 字段修改频率统计（格式：{"OBJECT_TYPE.Field_Name": count}）
        # 用于追踪各字段的使用频率，避免过度集中修改少数字段
        self.field_modification_history = {}
        
        # 字段锁（被锁定的字段在后续轮次不得再次修改），格式: {"OBJ.TYPE.NAME.FIELD": reason}
        self.field_locks = {}
        
        # 上一轮修改的字段列表（用于检查轮次间的差异性）
        self.last_round_fields = set()
        
        # 字段修改的关键词限制规则（配置化，非硬编码）
        # 格式：{"对象类型": {"字段名": ["必需关键词1", "必需关键词2"]}}
        # 只有当建议文本中包含至少一个必需关键词时，才允许修改该字段
        self.field_keyword_rules = {
            "ZONEHVAC:IDEALLOADSAIRSYSTEM": {
                # 阈值字段需要出现阈值/上下限/限制等语义即可修改
                "MINIMUM_COOLING_SUPPLY_AIR_TEMPERATURE": ["阈值", "上下限", "上限", "下限", "最大", "最小", "限制", "limit", "threshold"],
                "MAXIMUM_HEATING_SUPPLY_AIR_TEMPERATURE": ["阈值", "上下限", "上限", "下限", "最大", "最小", "限制", "limit", "threshold"],
                # 热回收效率无需关键词限制，可自由修改
            },
            "SIZING:ZONE": {
                # 设计温度参数：出现供风/送风/设计温度语义即可修改
                "ZONE_COOLING_DESIGN_SUPPLY_AIR_TEMPERATURE": ["供冷", "制冷", "供风温度", "送风温度", "设计供风温度", "设计温度", "供暖供冷温度"],
                "ZONE_HEATING_DESIGN_SUPPLY_AIR_TEMPERATURE": ["供暖", "制热", "供风温度", "送风温度", "设计供风温度", "设计温度", "供暖供冷温度"],
            }
        }

    def _has_ite_aircooled_object(self) -> bool:
        """检测当前 IDF 是否包含 ITE 设备对象。"""
        try:
            for ot in getattr(self.base_idf, 'idfobjects', {}) or {}:
                ot_u = str(ot).upper()
                if ot_u.startswith('ELECTRICEQUIPMENT:ITE'):
                    return True
        except Exception:
            return False
        return False

    def _is_ite_return_air_fraction_locked(self, object_type: str, field_name: str) -> bool:
        """ITE 场景下锁定 Lights.Return_Air_Fraction。"""
        if not self._has_ite_aircooled_object():
            return False
        obj_u = str(object_type).upper()
        fld_u = self._normalize_field_label(field_name)
        return obj_u == 'LIGHTS' and fld_u == 'RETURNAIRFRACTION'

    def _update_building_mode_context(self, metrics):
        """基于当前基准能耗缓存建筑模式与供暖/制冷比。"""
        if getattr(self, '_building_mode_cached', False):
            return

        try:
            heating = float(metrics.get('total_heating_kwh_per_m2', metrics.get('total_heating_kwh', 0)) or 0)
        except Exception:
            heating = 0.0
        try:
            cooling = float(metrics.get('total_cooling_kwh_per_m2', metrics.get('total_cooling_kwh', 0)) or 0)
        except Exception:
            cooling = 0.0

        if heating > cooling * 1.5:
            mode = "供暖主导"
        elif cooling > heating * 1.5:
            mode = "制冷主导"
        else:
            mode = "冷热均衡"

        self.current_building_mode = mode
        self.current_heating_to_cooling_ratio = None if cooling <= 0 else round(heating / cooling, 3)
        self._building_mode_cached = True

        if not self.initial_sizing_temperature_baselines:
            self._capture_initial_sizing_temperature_baselines()

    def _capture_initial_sizing_temperature_baselines(self):
        """缓存初始 Sizing:System / Sizing:Zone 供风温度，用于累计偏移保护。"""
        baselines = {}
        try:
            for obj_type in ('SIZING:SYSTEM', 'SIZING:ZONE'):
                for obj in self.base_idf.idfobjects.get(obj_type, []):
                    obj_name = self._get_object_identifier(obj).upper()
                    if obj_type == 'SIZING:SYSTEM':
                        fields = ('Central_Cooling_Design_Supply_Air_Temperature', 'Central_Heating_Design_Supply_Air_Temperature')
                    else:
                        fields = ('Zone_Cooling_Design_Supply_Air_Temperature', 'Zone_Heating_Design_Supply_Air_Temperature')
                    for field_name in fields:
                        try:
                            field_value = getattr(obj, field_name, None)
                        except Exception:
                            field_value = None
                        if field_value is None:
                            continue
                        try:
                            baselines[(obj_type, obj_name, field_name.upper())] = float(field_value)
                        except Exception:
                            continue
        except Exception:
            baselines = {}

        self.initial_sizing_temperature_baselines = baselines

    def _get_initial_sizing_temperature_baseline(self, obj_type_u: str, obj_name_u: str, field_name: str):
        """获取初始供风温度基准值，找不到时返回 None。"""
        if not self.initial_sizing_temperature_baselines:
            self._capture_initial_sizing_temperature_baselines()
        return self.initial_sizing_temperature_baselines.get((obj_type_u, obj_name_u, field_name.upper()))

    
    def _setup_logging(self):
        """初始化日志系统"""
        log_file = os.path.join(
            self.log_dir, 
            f"optimization_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        )
        
        logger = logging.getLogger(__name__)
        logger.handlers = []  # 清除之前的处理器
        logger.setLevel(logging.DEBUG)
        
        # 文件处理器
        fh = logging.FileHandler(log_file, encoding='utf-8')
        fh.setLevel(logging.DEBUG)
        
        # 控制台处理器
        ch = logging.StreamHandler(sys.stdout)
        ch.setLevel(logging.INFO)
        
        # 仅在汇总日志处理器上加工作流前缀，分工作流日志保持老版格式
        class _WorkflowPrefixFilter(logging.Filter):
            def __init__(self, context):
                super().__init__()
                self._context = context

            def filter(self, record):
                workflow_id = getattr(self._context, 'workflow_id', None)
                record.workflow_prefix = f"{self_outer._format_scope_tag(workflow_id)} "
                return True

        self_outer = self
        prefix_filter = _WorkflowPrefixFilter(self._log_context)
        fh.addFilter(prefix_filter)
        ch.addFilter(prefix_filter)

        # 格式器（汇总日志会自动加 workflow 前缀）
        formatter = logging.Formatter(
            '%(asctime)s - %(levelname)s - %(workflow_prefix)s%(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        fh.setFormatter(formatter)
        ch.setFormatter(formatter)
        
        logger.addHandler(fh)
        logger.addHandler(ch)
        
        return logger

    def _format_scope_tag(self, workflow_id=None):
        """统一日志作用域标记：有工作流时输出【工作流N】，否则输出【总】。"""
        if not workflow_id:
            return "【总】"

        wid = str(workflow_id)
        match = re.match(r"^workflow_(\d+)$", wid, flags=re.IGNORECASE)
        if match:
            return f"【工作流{match.group(1)}】"
        return f"【{wid}】"

    def _normalize_optimization_mode(self, mode):
        """标准化优化模式，仅允许 target 或 convergence。"""
        m = str(mode or "target").strip().lower()
        if m in ("target", "goal", "达标", "达标优先"):
            return "target"
        if m in ("convergence", "收敛", "收敛早停"):
            return "convergence"
        self.logger.warning(f"未知optimization_mode='{mode}'，已回退为target模式")
        return "target"
    
    def _setup_workflow_logger(self, workflow_id):
        """为单个workflow初始化独立的日志系统
        
        参数:
            workflow_id: 工作流ID（如 "workflow_1"）
        
        返回:
            独立的logger实例
        """
        # 生成工作流专属日志文件名
        log_file = os.path.join(
            self.log_dir, 
            f"optimization_{workflow_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        )
        
        # 创建独立的logger实例（使用workflow_id作为名称避免冲突）
        workflow_logger = logging.getLogger(f"{__name__}.{workflow_id}")
        workflow_logger.handlers = []  # 清除之前的处理器
        workflow_logger.setLevel(logging.DEBUG)
        workflow_logger.propagate = False  # 不向父logger传播，避免重复输出
        
        # 文件处理器 - 输出到workflow专属日志文件
        fh = logging.FileHandler(log_file, encoding='utf-8')
        fh.setLevel(logging.DEBUG)
        
        # 控制台处理器 - 不添加，避免在控制台重复输出
        # 控制台输出由主logger统一管理
        
        # 格式器
        formatter = logging.Formatter(
            '%(asctime)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        fh.setFormatter(formatter)
        
        workflow_logger.addHandler(fh)
        
        return workflow_logger

    def _attach_workflow_thread_handler(self, workflow_id):
        """按线程分流日志到工作流文件，确保子方法日志完整落盘。"""
        log_file = os.path.join(
            self.log_dir,
            f"optimization_{workflow_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        )

        handler = logging.FileHandler(log_file, encoding='utf-8')
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(logging.Formatter(
            '%(asctime)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        ))

        current_thread_name = threading.current_thread().name

        class _ThreadFilter(logging.Filter):
            def filter(self, record):
                return record.threadName == current_thread_name

        handler.addFilter(_ThreadFilter())
        self.logger.addHandler(handler)
        return handler

    def _detach_workflow_thread_handler(self, handler):
        """卸载线程分流handler，防止句柄泄漏。"""
        try:
            self.logger.removeHandler(handler)
            handler.close()
        except Exception:
            pass
    
    def _locate_energyplus(self):
        """定位EnergyPlus安装"""
        common_paths = [
            r"C:\EnergyPlusV24-2-0",
        ]
        
        for path in common_paths:
            exe_path = os.path.join(path, "energyplus.exe")
            if os.path.exists(exe_path):
                self.logger.info(f"✓ 找到EnergyPlus: {path}")
                return exe_path
        
        return None

    def _record_workflow_timing(self, workflow_id, phase, duration_sec, call_label=None, extra=None):
        """记录工作流级耗时统计，确保并行场景下不串数据。"""
        if not workflow_id or workflow_id not in self.workflows:
            return

        duration_value = max(0.0, float(duration_sec or 0.0))
        with self.workflows_lock:
            wf = self.workflows.get(workflow_id)
            if not wf:
                return

            if phase == "llm":
                wf['llm_total_duration_sec'] = float(wf.get('llm_total_duration_sec', 0.0)) + duration_value
                wf.setdefault('llm_call_records', []).append({
                    'call_label': call_label or f"llm_call_{len(wf.get('llm_call_records', [])) + 1}",
                    'duration_sec': duration_value,
                    'extra': extra or {}
                })
            elif phase == "simulation":
                wf['sim_total_duration_sec'] = float(wf.get('sim_total_duration_sec', 0.0)) + duration_value
                wf.setdefault('sim_call_records', []).append({
                    'call_label': call_label or f"simulation_call_{len(wf.get('sim_call_records', [])) + 1}",
                    'duration_sec': duration_value,
                    'extra': extra or {}
                })
    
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
            result = subprocess.run(cmd, capture_output=True, text=False, timeout=600)
            
            if result.returncode == 0:
                # 回写产物到稳定目录，供后续提取与可视化读取
                for name in os.listdir(temp_run_dir):
                    src = os.path.join(temp_run_dir, name)
                    dst = os.path.join(run_dir, name)
                    if os.path.isdir(src):
                        continue
                    copied = False
                    for attempt in range(8):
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
                for attempt in range(5):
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

    def _ensure_sqlite_tabular_output(self, idf_file_path):
        """确保IDF输出SimpleAndTabular，避免SQL缺失TabularData导致提取失败。"""
        try:
            with open(idf_file_path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()

            updated = content
            changed = False

            if re.search(r"Output:SQLite\s*,", updated, flags=re.IGNORECASE):
                patched, count = re.subn(
                    r"(?is)(Output:SQLite\s*,\s*\n\s*)([^\n;!]+)\s*;",
                    r"\1SimpleAndTabular;",
                    updated,
                    count=1,
                )
                if count > 0 and patched != updated:
                    updated = patched
                    changed = True
            else:
                append_obj = (
                    "\n\nOutput:SQLite,\n"
                    "  SimpleAndTabular;          !- Option Type\n"
                )
                updated += append_obj
                changed = True

            if changed:
                with open(idf_file_path, 'w', encoding='utf-8', errors='replace') as f:
                    f.write(updated)
                self.logger.info("已自动确保 Output:SQLite 为 SimpleAndTabular")
        except Exception as e:
            # 不阻断模拟，仅记录告警
            self.logger.warning(f"自动修正Output:SQLite失败，将继续运行: {e}")

    def _extract_metrics_from_report_data(self, cursor):
        """当TabularData缺失时，从ReportData/ReportDataDictionary回退提取能耗。"""
        metrics = {
            'total_site_energy_kwh': 0,
            'eui_kwh_per_m2': 0,
            'total_cooling_kwh': 0,
            'total_heating_kwh': 0,
            'total_cooling_kwh_per_m2': 0,
            'total_heating_kwh_per_m2': 0
        }

        def _sum_name_j_prefer_non_hourly(name):
            cursor.execute(
                """
                SELECT rdd.ReportingFrequency, COALESCE(SUM(rd.Value), 0)
                FROM ReportData rd
                JOIN ReportDataDictionary rdd ON rd.ReportDataDictionaryIndex = rdd.ReportDataDictionaryIndex
                WHERE rdd.Name = ?
                AND rdd.Units = 'J'
                GROUP BY rdd.ReportingFrequency
                """,
                (name,),
            )
            rows = cursor.fetchall()
            if not rows:
                return 0.0

            by_freq = {str(freq or '').strip(): float(val or 0.0) for freq, val in rows}
            for preferred in ('Monthly', 'RunPeriod', 'Daily', 'Hourly'):
                if preferred in by_freq:
                    return by_freq[preferred]
            return float(next(iter(by_freq.values()), 0.0))

        total_components = [
            'Electricity:Facility',
            'NaturalGas:Facility',
            'AdditionalFuel:Facility',
            'DistrictCooling:Facility',
            'DistrictHeating:Facility',
            'Coal:Facility',
            'FuelOilNo1:Facility',
            'FuelOilNo2:Facility',
            'Propane:Facility',
            'Gasoline:Facility',
            'Diesel:Facility',
            'Steam:Facility',
        ]
        total_j = sum(_sum_name_j_prefer_non_hourly(name) for name in total_components)

        cooling_components = [
            'Cooling:Electricity',
            'Cooling:NaturalGas',
            'Cooling:DistrictCooling',
            'Cooling:DistrictHeating',
            'Cooling:Propane',
            'Cooling:Steam',
        ]
        cooling_j = sum(_sum_name_j_prefer_non_hourly(name) for name in cooling_components)

        heating_components = [
            'Heating:Electricity',
            'Heating:NaturalGas',
            'Heating:DistrictHeating',
            'Heating:DistrictCooling',
            'Heating:Propane',
            'Heating:Steam',
        ]
        heating_j = sum(_sum_name_j_prefer_non_hourly(name) for name in heating_components)

        metrics['total_site_energy_kwh'] = round(total_j / 3_600_000.0, 2)
        metrics['total_cooling_kwh'] = round(cooling_j / 3_600_000.0, 2)
        metrics['total_heating_kwh'] = round(heating_j / 3_600_000.0, 2)

        cursor.execute(
            """
            SELECT COALESCE(SUM(FloorArea * Multiplier * ListMultiplier), 0)
            FROM Zones
            WHERE IsPartOfTotalArea = 1
            """
        )
        area_result = cursor.fetchone()
        building_area_m2 = float(area_result[0] or 0.0) if area_result else 0.0

        if building_area_m2 > 0 and metrics['total_site_energy_kwh'] > 0:
            metrics['eui_kwh_per_m2'] = round(metrics['total_site_energy_kwh'] / building_area_m2, 4)
            metrics['total_cooling_kwh_per_m2'] = round(metrics['total_cooling_kwh'] / building_area_m2, 4)
            metrics['total_heating_kwh_per_m2'] = round(metrics['total_heating_kwh'] / building_area_m2, 4)
            try:
                self.building_area_m2 = float(building_area_m2)
            except Exception:
                self.building_area_m2 = None

        self.logger.debug("TabularData缺失，已使用ReportData回退提取能耗指标")
        return metrics
    
    def extract_metrics(self, sim_dir):
        """从SQLite数据库提取能耗指标"""
        try:
            sql_file = os.path.join(sim_dir, "eplusout.sql")
            if not os.path.exists(sql_file):
                self.logger.error(f"SQL文件不存在: {sql_file}")
                return None
            
            conn = sqlite3.connect(sql_file)
            cursor = conn.cursor()
            
            metrics = {
                'total_site_energy_kwh': 0,
                'eui_kwh_per_m2': 0,
                'total_cooling_kwh': 0,
                'total_heating_kwh': 0,
                'total_cooling_kwh_per_m2': 0,
                'total_heating_kwh_per_m2': 0
            }

            def _table_exists(table_name):
                cursor.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
                    (table_name,)
                )
                return cursor.fetchone() is not None
            
            try:
                if not _table_exists('TabularData'):
                    fallback_metrics = self._extract_metrics_from_report_data(cursor)
                    conn.close()
                    if fallback_metrics.get('total_site_energy_kwh', 0) > 0:
                        self.logger.info(f"✓ 从ReportData回退提取能耗数据成功")
                        self.logger.info(f"  总建筑能耗: {fallback_metrics['total_site_energy_kwh']} kWh")
                        self.logger.info(f"  单位面积总建筑能耗: {fallback_metrics['eui_kwh_per_m2']} kWh/m²")
                        self.logger.info(f"  冷却能耗: {fallback_metrics['total_cooling_kwh_per_m2']} kWh/m²")
                        self.logger.info(f"  供暖能耗: {fallback_metrics['total_heating_kwh_per_m2']} kWh/m²")
                        return fallback_metrics

                    self.logger.warning("⚠ ReportData回退提取未获得有效总能耗")
                    return None

                # 从TabularData表中查询能耗数据（单位：GJ）
                # 数据结构：Total End Uses行包含所有能源类型的汇总
                # 包括：Electricity, Natural Gas, Coal, District Cooling/Heating等
                # 过滤条件：
                # - 不包含"Source"前缀（因为Source是换算后的，会重复计算）
                # - 不包含"Water"（这是用水量，不是能耗）
                
                # 1. 查询总建筑能耗 - Total End Uses行的所有非Source、非Water能源求和
                cursor.execute("""
                    SELECT su.Value, COALESCE(SUM(CAST(t.Value AS FLOAT)), 0) as TotalEnergy
                    FROM TabularData t 
                    JOIN Strings sr ON t.RowNameIndex = sr.StringIndex 
                    JOIN Strings st ON t.TableNameIndex = st.StringIndex 
                    JOIN Strings sc ON t.ColumnNameIndex = sc.StringIndex 
                    JOIN Strings su ON t.UnitsIndex = su.StringIndex 
                    WHERE sr.Value = 'Total End Uses'
                    AND st.Value = 'End Uses'
                    AND su.Value IN ('GJ', 'kWh')
                    AND sc.Value NOT LIKE 'Source%'
                    AND sc.Value != 'Water'
                    GROUP BY su.Value
                """)

                total_rows = cursor.fetchall()
                total_by_unit = {u: float(v) for u, v in total_rows}
                if 'GJ' in total_by_unit:
                    metrics['total_site_energy_kwh'] = round(total_by_unit['GJ'] * 277.778, 2)
                elif 'kWh' in total_by_unit:
                    metrics['total_site_energy_kwh'] = round(total_by_unit['kWh'], 2)
                self.logger.debug(f"总建筑能耗: {metrics['total_site_energy_kwh']} kWh")
                
                # 2. 查询冷却能耗 - Cooling行的所有非Source、非Water能源求和
                cursor.execute("""
                    SELECT su.Value, COALESCE(SUM(CAST(t.Value AS FLOAT)), 0) as CoolingEnergy
                    FROM TabularData t 
                    JOIN Strings sr ON t.RowNameIndex = sr.StringIndex 
                    JOIN Strings st ON t.TableNameIndex = st.StringIndex 
                    JOIN Strings sc ON t.ColumnNameIndex = sc.StringIndex 
                    JOIN Strings su ON t.UnitsIndex = su.StringIndex 
                    WHERE sr.Value = 'Cooling'
                    AND st.Value = 'End Uses'
                    AND su.Value IN ('GJ', 'kWh')
                    AND sc.Value NOT LIKE 'Source%'
                    AND sc.Value != 'Water'
                    GROUP BY su.Value
                """)

                cooling_rows = cursor.fetchall()
                cooling_by_unit = {u: float(v) for u, v in cooling_rows}
                if 'GJ' in cooling_by_unit:
                    metrics['total_cooling_kwh'] = round(cooling_by_unit['GJ'] * 277.778, 2)
                elif 'kWh' in cooling_by_unit:
                    metrics['total_cooling_kwh'] = round(cooling_by_unit['kWh'], 2)
                self.logger.debug(f"冷却能耗: {metrics['total_cooling_kwh']} kWh")
                
                # 3. 查询供暖能耗 - Heating行的所有非Source、非Water能源求和
                cursor.execute("""
                    SELECT su.Value, COALESCE(SUM(CAST(t.Value AS FLOAT)), 0) as HeatingEnergy
                    FROM TabularData t 
                    JOIN Strings sr ON t.RowNameIndex = sr.StringIndex 
                    JOIN Strings st ON t.TableNameIndex = st.StringIndex 
                    JOIN Strings sc ON t.ColumnNameIndex = sc.StringIndex 
                    JOIN Strings su ON t.UnitsIndex = su.StringIndex 
                    WHERE sr.Value = 'Heating'
                    AND st.Value = 'End Uses'
                    AND su.Value IN ('GJ', 'kWh')
                    AND sc.Value NOT LIKE 'Source%'
                    AND sc.Value != 'Water'
                    GROUP BY su.Value
                """)

                heating_rows = cursor.fetchall()
                heating_by_unit = {u: float(v) for u, v in heating_rows}
                if 'GJ' in heating_by_unit:
                    metrics['total_heating_kwh'] = round(heating_by_unit['GJ'] * 277.778, 2)
                elif 'kWh' in heating_by_unit:
                    metrics['total_heating_kwh'] = round(heating_by_unit['kWh'], 2)
                self.logger.debug(f"供暖能耗: {metrics['total_heating_kwh']} kWh")
                
                # 4. 查询单位面积总建筑能耗 (MJ/m²) 并转换为 kWh/m²
                cursor.execute("""
                    SELECT su.Value, t.Value
                    FROM TabularData t 
                    JOIN Strings sr ON t.RowNameIndex = sr.StringIndex 
                    JOIN Strings sc ON t.ColumnNameIndex = sc.StringIndex 
                    JOIN Strings su ON t.UnitsIndex = su.StringIndex 
                    WHERE sr.Value = 'Total Site Energy'
                    AND sc.Value = 'Energy Per Total Building Area'
                    AND su.Value IN ('MJ/m2', 'kWh/m2')
                    ORDER BY CASE WHEN su.Value = 'MJ/m2' THEN 0 ELSE 1 END
                    LIMIT 1
                """)
                
                eui_result = cursor.fetchone()
                if eui_result:
                    try:
                        eui_unit, eui_value = eui_result
                        eui_value = float(eui_value)
                        if eui_unit == 'MJ/m2':
                            metrics['eui_kwh_per_m2'] = round(eui_value / 3.6, 2)
                        else:
                            metrics['eui_kwh_per_m2'] = round(eui_value, 2)
                        self.logger.debug(f"单位面积总建筑能耗: {metrics['eui_kwh_per_m2']} kWh/m²")
                    except Exception as e:
                        self.logger.warning(f"无法从SQL查询单位面积总建筑能耗: {e}")
                
                # 在关闭连接前，尝试根据 Total Site EUI 计算建筑面积并把冷/暖能耗转换为 kWh/m²
                building_area_m2 = None
                try:
                    if metrics.get('eui_kwh_per_m2') and metrics.get('eui_kwh_per_m2') > 0 and metrics.get('total_site_energy_kwh') and metrics.get('total_site_energy_kwh') > 0:
                        building_area_m2 = metrics['total_site_energy_kwh'] / metrics['eui_kwh_per_m2']
                        self.logger.debug(f"计算建筑面积: {building_area_m2:.2f} m² (total_kWh / eui_kWh_per_m2)")
                        # 保存为全局属性以便后续轮次回退使用
                        try:
                            self.building_area_m2 = float(building_area_m2)
                        except Exception:
                            self.building_area_m2 = None
                        # 将冷/暖能耗从 kWh 转为 kWh/m²（按建筑总面积）
                        if building_area_m2 and building_area_m2 > 0:
                            old_cooling = metrics.get('total_cooling_kwh', 0)
                            old_heating = metrics.get('total_heating_kwh', 0)
                            metrics['total_cooling_kwh_per_m2'] = round(old_cooling / building_area_m2, 4)
                            metrics['total_heating_kwh_per_m2'] = round(old_heating / building_area_m2, 4)
                            self.logger.debug(f"冷却能耗: {old_cooling} kWh -> {metrics['total_cooling_kwh_per_m2']} kWh/m²")
                            self.logger.debug(f"供暖能耗: {old_heating} kWh -> {metrics['total_heating_kwh_per_m2']} kWh/m²")
                except Exception as e:
                    self.logger.warning(f"计算建筑面积或转换冷/暖能耗为kWh/m²时出错: {e}")

                # 如果本次未能从EUI计算出建筑面积，但之前已知建筑面积，则使用历史建筑面积进行转换
                if (not building_area_m2 or building_area_m2 is None) and hasattr(self, 'building_area_m2') and self.building_area_m2:
                    try:
                        old_cooling = metrics.get('total_cooling_kwh', 0)
                        old_heating = metrics.get('total_heating_kwh', 0)
                        metrics['total_cooling_kwh_per_m2'] = round(old_cooling / self.building_area_m2, 4)
                        metrics['total_heating_kwh_per_m2'] = round(old_heating / self.building_area_m2, 4)
                        self.logger.debug(f"回退使用已知建筑面积 {self.building_area_m2:.2f} m² 进行冷/暖能耗转换: {old_cooling}->{metrics['total_cooling_kwh_per_m2']} kWh/m²")
                        building_area_m2 = self.building_area_m2
                    except Exception as e:
                        self.logger.warning(f"使用历史建筑面积转换冷/暖能耗时出错: {e}")

                # TabularData存在但未取到有效总能耗时，回退到ReportData，避免第0轮直接中断
                if metrics.get('total_site_energy_kwh', 0) <= 0:
                    fallback_metrics = self._extract_metrics_from_report_data(cursor)
                    if fallback_metrics.get('total_site_energy_kwh', 0) > 0:
                        metrics = fallback_metrics
                        building_area_m2 = self.building_area_m2 if hasattr(self, 'building_area_m2') else None
                        self.logger.info("TabularData能耗为空，已回退到ReportData提取")

                conn.close()

                # 验证数据完整性
                if metrics['total_site_energy_kwh'] > 0:
                    self.logger.info(f"✓ 从SQL数据库成功提取能耗数据")
                    self.logger.info(f"  总建筑能耗: {metrics['total_site_energy_kwh']} kWh")
                    self.logger.info(f"  单位面积总建筑能耗: {metrics['eui_kwh_per_m2']} kWh/m²")
                    # 基于是否成功计算到建筑面积来标注单位
                    if building_area_m2:
                        self.logger.info(f"  冷却能耗: {metrics['total_cooling_kwh_per_m2']} kWh/m²")
                        self.logger.info(f"  供暖能耗: {metrics['total_heating_kwh_per_m2']} kWh/m²")
                    else:
                        self.logger.info(f"  冷却能耗: {metrics['total_cooling_kwh']} kWh (未转换为 kWh/m²)")
                        self.logger.info(f"  供暖能耗: {metrics['total_heating_kwh']} kWh (未转换为 kWh/m²)")
                    return metrics
                else:
                    self.logger.warning(f"⚠ 无法从SQL数据库提取能耗数据")
                    return None
                    
            except Exception as e:
                self.logger.error(f"✗ SQL查询异常: {e}")
                conn.close()
                return None
        
        except Exception as e:
            self.logger.error(f"✗ 提取数据异常: {e}")
            import traceback
            self.logger.error(traceback.format_exc())
            return None
    
    def generate_optimization_suggestions(self, metrics, iteration):
        """基于能耗数据调用LLM获取优化建议"""
        self.logger.info(f"\n【LLM优化分析】第{iteration}轮")
        self.logger.info("-" * 80)
        self.current_iteration = iteration
        self._update_building_mode_context(metrics)
        
        if not self.client:
            self.logger.error("OpenAI客户端未初始化")
            return None
        
        user_request = self._build_optimization_request(metrics, iteration)
        # 保存当前建议文本，用于后续关键词检查
        self.current_user_request = user_request
        
        try:
            IDF.setiddname(self.idd_path)
            self.base_idf = IDF(self.current_idf_path)
        except Exception as e:
            self.logger.error(f"加载当前IDF失败: {e}")
            return None

        plan = self.generate_plan_with_knowledge_base(user_request)
        if not plan:
            self.logger.error("LLM未返回有效修改方案")
            return None
        
        self._log_plan_reasoning(
            stage="最终采用方案",
            plan=plan,
            level="info"
        )
        if plan.get('confidence'):
            self.logger.info(f"[置信度] {plan['confidence']}")
        
        # 如果LLM无法找到与5个建议相关的修改方案，返回None以使用默认方案
        if plan.get('clarification_needed') or not plan.get('modifications'):
            self.logger.warning(f"LLM无法推荐有效修改方案，将使用默认优化策略")
            return None
        
        return plan
    
    def apply_optimization(self, plan, iteration):
        """根据LLM计划修改IDF（保持与 main.py 一致的过滤与修改逻辑）"""
        if not plan or 'modifications' not in plan:
            self.logger.warning("无有效的修改计划")
            return None
        
        self.logger.info(f"\n【应用优化】第{iteration}轮优化修改")
        self.logger.info("-" * 80)

        try:
            IDF.setiddname(self.idd_path)
            self.base_idf = IDF(self.current_idf_path)
        except Exception as e:
            self.logger.error(f"加载当前IDF失败: {e}")
            return None

        # 关键词过滤上下文：同时包含用户请求与LLM建议内容
        self.current_plan_context = self._build_plan_context_text(plan)
        
        coefficient = 0.85
        
        refined_plan = {
            "clarification_needed": False,
            "question": None,
            "options": [],
            "modifications": []
        }
        
        for mod in plan.get("modifications", []):
            obj_type = mod.get("object_type", "")
            fields = mod.get("fields", {})
            refined_fields = {}
            
            # 对每个字段进行关键词检查和应用系数
            for field_name, expr in fields.items():
                # 检查该字段是否允许修改（基于关键词限制）
                if not self._check_modification_allowed(obj_type, field_name):
                    self.logger.info(
                        f"  【关键词过滤】跳过 {obj_type}.{field_name} - "
                        f"建议文本未包含必需关键词，不允许修改此字段"
                    )
                    continue  # 跳过这个字段，不将其添加到refined_fields
                
                # 应用系数到表达式
                refined_fields[field_name] = self._apply_coefficient_to_expr(expr, coefficient)
            
            # 只有当该对象还有待修改的字段时，才添加到refined_plan
            if refined_fields:
                refined_plan["modifications"].append({
                    "object_type": mod.get("object_type"),
                    "name_filter": mod.get("name_filter"),
                    "apply_to_all": mod.get("apply_to_all", True),
                    "fields": refined_fields
                })
            else:
                # 所有字段都被过滤掉了，记录警告
                self.logger.info(
                    f"  【关键词过滤】对象类型 {obj_type} 的所有字段因关键词限制被过滤，不会进行任何修改"
                )
        
        # 生成输出文件名：如果存在 workflow_id，则加入文件名以区分不同工作流
        if hasattr(self, 'current_workflow_id') and self.current_workflow_id:
            output_idf = os.path.join(self.optimization_dir, f"{self.current_workflow_id}_iteration_{iteration}_optimized.idf")
        else:
            output_idf = os.path.join(self.optimization_dir, f"iteration_{iteration}_optimized.idf")
        self._execute_modifications(refined_plan, output_idf, self.current_idf_path)
        
        if os.path.exists(output_idf):
            self.logger.info(f"✓ 优化修改完成: {output_idf}")
            self.current_idf_path = output_idf
            return output_idf
        
        self.logger.warning("⚠ 优化修改未生成输出文件")
        return None

    def _build_optimization_request(self, metrics, iteration):
        """构造用于知识库检索与LLM推理的需求描述
        
        关键改进：基于历史修改频率，动态生成优化方向关键词，
        确保知识库能匹配到多样化的对象（人员、遮阳、新风等）
        """
        if iteration == 0:
            status_note = "初始基准模拟"
        else:
            status_note = f"第{iteration}轮迭代优化"
        iteration_history = list(getattr(self, 'iteration_history', []) or [])
        
        # 构建优化请求，描述当前状态和目标
        request = (
            f"{status_note}。当前能耗指标：\n"
            f"- 总建筑能耗 {metrics['total_site_energy_kwh']} kWh\n"
            f"- 单位面积总建筑能耗 {metrics['eui_kwh_per_m2']} kWh/m²\n"
            f"- 冷却能耗 {metrics['total_cooling_kwh_per_m2']} kWh/m²\n"
            f"- 供暖能耗 {metrics['total_heating_kwh_per_m2']} kWh/m²\n"
            f"\n【核心优化目标】必须同时降低总能耗、供暖能耗、制冷能耗三者，不允许其中任何一项上升。"
            f"\n【迭代效率要求】每轮优先选择预期节能贡献更高的对象/字段组合，减少低收益尝试。"
            f"\n【收敛行为要求】避免在目标阈值附近来回震荡；若上一轮出现反优化，本轮必须明确纠偏并提升总节能率。"
        )

        mode = str(getattr(self, 'current_building_mode', '冷热均衡') or '冷热均衡')
        ratio = getattr(self, 'current_heating_to_cooling_ratio', None)
        ratio_text = "无法计算" if ratio is None else f"{ratio:.3f}"
        request += (
            f"\n【建筑模式判定】当前建筑为{mode}，供暖/制冷能耗比={ratio_text}。"
            f"Fraction_Lost、Fraction_Radiant 等内部热分配参数必须遵守该模式约束，避免在不同轮次之间反复震荡。"
        )

        if bool(getattr(self, 'early_stop_target_enabled', True)):
            target_pct = float(getattr(self, 'early_stop_target_total_saving_pct', 50.0))
            request += (
                f"\n【本阶段达标目标】在修改幅度保持工程合理的前提下，优先用尽量少的迭代轮次，"
                f"尽快达到总能耗节能率≥{target_pct:.1f}%。"
            )
        else:
            request += "\n【本阶段优化目标】取消固定节能率硬目标，优先稳定降低总能耗并尽快收敛。"

        # 反馈上一轮效果，避免重复沿错误方向调整
        if len(iteration_history) >= 2:
            prev_metrics = iteration_history[-2]['metrics']
            delta_total = metrics['total_site_energy_kwh'] - prev_metrics['total_site_energy_kwh']
            delta_cooling = metrics['total_cooling_kwh_per_m2'] - prev_metrics['total_cooling_kwh_per_m2']
            delta_heating = metrics['total_heating_kwh_per_m2'] - prev_metrics['total_heating_kwh_per_m2']

            request += (
                f"\n【上一轮效果反馈】\n"
                f"  总能耗变化: {delta_total:+.2f} kWh\n"
                f"  制冷能耗变化: {delta_cooling:+.2f} kWh/m²\n"
                f"  供暖能耗变化: {delta_heating:+.2f} kWh/m²"
            )

            # 详细分析每一项的变化
            problems = []
            if delta_total > 0:
                problems.append("总能耗上升")
            if delta_cooling > 0:
                problems.append("制冷能耗上升")
            if delta_heating > 0:
                problems.append("供暖能耗上升")
            
            if problems:
                request += (
                    f"\n⚠️ 上一轮存在问题：{', '.join(problems)}。\n"
                    f"本轮必须针对性修正：\n"
                )
                if delta_total > 0:
                    request += (
                        "  - 上一轮总能耗上升，说明策略失效；本轮请优先替换为历史验证更有效的对象/字段组合，"
                        "避免重复低收益尝试。\n"
                    )
                
                # ========== 关键改进：供暖和制冷的平衡优化 ==========
                # 检查是否制冷和供暖都在上升（最棘手的情况）
                if delta_cooling > 0 and delta_heating > 0:
                    request += f"  ⚠️ 制冷（↑{delta_cooling:.2f} kWh/m²）和供暖（↑{delta_heating:.2f} kWh/m²）都上升，说明改键修改效果不理想。\n"
                    request += f"  本轮应采用['同时降低制冷和供暖'的综合策略，优先选择对两者都有利的措施：\n"
                    request += f"    • 增加围护结构保温性能（降低导热系数）- 减少冬季热损失 & 减少夏季散热失\n"
                    request += f"    • 减少空气渗透（降低渗透率）- 减少冬季冷空气进入 & 减少夏季热空气进入\n"
                    request += f"    • 提高热回收效率 - 冬季回收室外新风热量 & 夏季回收排风冷量\n"
                    request += f"    • 降低内部热源（照明、设备、人员）- 直接减少制冷需求 & 增加供暖需求（但总能耗下降）\n"
                    request += f"  ⚠️ 避免：修改遮阳系数（对制冷有利但对供暖有害）、修改供暖供风温度（影响设计）等相冲突的措施。\n"
                elif delta_cooling > 0:
                    request += f"  - 制冷能耗上升了{delta_cooling:.2f} kWh/m²，需要调整制冷相关参数（如提高制冷供风温度、增加窗户反射率、降低内部热源等）\n"
                    request += f"  - 同时注意不要增加供暖负荷，避免修改会增加冬季需热的参数。\n"
                if delta_heating > 0:
                    request += f"  - 供暖能耗上升了{delta_heating:.2f} kWh/m²，需要调整供暖相关参数（如降低供暖供风温度、增加围护结构保温、减少渗透等）\n"
                    request += f"  - 同时注意不要增加制冷负荷，避免修改会增加夏季散热困难的参数。\n"
                request += f"  - 避免重复上一轮的修改方向，应反向调整或采用更小步长。"
            else:
                request += "\n✓ 上一轮三项指标均下降，本轮继续沿此方向优化，但注意保持平衡。"
        
        # ========== 关键改进：动态添加优化方向关键词 ==========
        # 这确保知识库能匹配到多样化的对象类型
        # 传递供暖和制冷的变化信息，让优化方向对目标更有针对性
        if len(iteration_history) >= 2:
            prev_metrics = iteration_history[-2]['metrics']
            delta_cooling_for_directions = metrics['total_cooling_kwh_per_m2'] - prev_metrics['total_cooling_kwh_per_m2']
            delta_heating_for_directions = metrics['total_heating_kwh_per_m2'] - prev_metrics['total_heating_kwh_per_m2']
            optimization_directions = self._get_dynamic_optimization_directions(
                iteration, 
                delta_cooling=delta_cooling_for_directions, 
                delta_heating=delta_heating_for_directions
            )
        else:
            optimization_directions = self._get_dynamic_optimization_directions(iteration)
        
        request += f"\n{optimization_directions}"

        # 达标冲刺意识：仅达标模式启用
        try:
            if bool(getattr(self, 'early_stop_target_enabled', True)) and iteration_history:
                baseline_metrics = iteration_history[0].get('metrics', {})
                baseline_total = float(baseline_metrics.get('total_site_energy_kwh', 0.0) or 0.0)
                current_total = float(metrics.get('total_site_energy_kwh', 0.0) or 0.0)
                if baseline_total > 0:
                    current_saving_pct = (baseline_total - current_total) / baseline_total * 100.0
                    target_pct = float(getattr(self, 'early_stop_target_total_saving_pct', 50.0))
                    remaining_pct = max(0.0, target_pct - current_saving_pct)
                    if 0.0 < remaining_pct <= 5.0:
                        request += (
                            f"\n【达标冲刺模式】当前距离{target_pct:.1f}%目标仅剩{remaining_pct:.2f}个百分点。"
                            f"在保持工程约束和三项指标同步优化前提下，请优先沿已验证有效方向微调，"
                            f"减少低收益探索，尽快跨越目标阈值。"
                        )
        except Exception:
            pass

        # 气候适应智能体：提供城市气候分区/条件线索，供LLM自主判断，不做字段硬编码
        try:
            climate_agent = getattr(self, 'climate_adaptation_agent', None)
            if climate_agent is not None:
                climate_directive = climate_agent.build_directive(
                    epw_path=self.epw_path,
                    city_name=self.city_name,
                )
                if climate_directive:
                    request += f"\n\n{climate_directive}"
        except Exception as e:
            logger = getattr(self, 'logger', None)
            if logger is not None:
                logger.debug(f"生成气候适应上下文失败，跳过该增强: {e}")

        # 迭代效率智能体：把历史表现转成下一轮策略提示，辅助LLM以更少轮次达标
        iteration_efficiency_agent = getattr(self, 'iteration_efficiency_agent', None)
        if iteration_efficiency_agent is not None and bool(getattr(self, 'early_stop_target_enabled', True)):
            try:
                field_effectiveness = {}
                with self.workflows_lock:
                    current_wf = self.workflows.get(getattr(self, 'current_workflow_id', None), {})
                    if isinstance(current_wf, dict):
                        field_effectiveness = dict(current_wf.get('field_effectiveness', {}) or {})

                efficiency_directive = iteration_efficiency_agent.build_directive(
                    iteration_history=list(iteration_history or []),
                    field_modification_history=dict(getattr(self, 'field_modification_history', {}) or {}),
                    field_effectiveness=field_effectiveness,
                )
                if efficiency_directive:
                    request += f"\n\n{efficiency_directive}"
            except Exception as e:
                logger = getattr(self, 'logger', None)
                if logger is not None:
                    logger.debug(f"生成迭代效率提示失败，跳过该增强: {e}")
        
        request += f"\n请根据物理原理，推荐可执行的IDF参数修改方案（允许某些字段增大、另一些字段减小）。"
        
        return request
    
    def _get_dynamic_optimization_directions(self, iteration, delta_cooling=None, delta_heating=None):
        """动态生成优化方向提示（去除固定对象-字段绑定，鼓励LLM自由组合）。"""
        has_heating_cooling_conflict = (
            delta_cooling is not None and delta_heating is not None and delta_cooling > 0 and delta_heating > 0
        )

        direction_atoms = [
            {
                "name": "内热源控制",
                "keywords": ["PEOPLE", "LIGHTS", "ELECTRICEQUIPMENT", "WATTS", "DENSITY"],
                "description": "可在人员、照明、设备等内部热源字段中灵活选取，组合降低冷负荷并兼顾全年能耗",
                "tags": ["balanced"]
            },
            {
                "name": "围护保温",
                "keywords": ["MATERIAL", "CONDUCTIVITY", "RESISTANCE", "UFACTOR"],
                "description": "可从墙体/屋面/窗体相关热工字段中自由组合，提升保温隔热性能",
                "tags": ["balanced"]
            },
            {
                "name": "渗透与通风",
                "keywords": ["INFILTRATION", "OUTDOORAIR", "VENTILATION", "FLOW"],
                "description": "可在渗透和新风相关字段中灵活选取，并根据目标负荷动态调节",
                "tags": ["balanced"]
            },
            {
                "name": "HVAC运行效率",
                "keywords": ["HEATRECOVERY", "EFFECTIVENESS", "COP", "EER", "TEMPERATURE", "HVAC"],
                "description": "可组合供风温度、热回收、效率参数等字段，避免仅依赖单一温度字段",
                "tags": ["balanced"]
            },
            {
                "name": "窗体光学参数",
                "keywords": ["WINDOW", "GLAZING", "SHGC", "SOLAR", "VISIBLE", "EMISSIVITY"],
                "description": "可在太阳透射、反射、可见光及辐射参数间灵活配对，兼顾夏冬季负荷",
                "tags": ["seasonal"]
            },
            {
                "name": "运行设定与调度",
                "keywords": ["SCHEDULE", "SETPOINT", "CONTROL", "AVAILABILITY"],
                "description": "可结合设定点与时段调度字段组合优化，不局限固定对象",
                "tags": ["balanced"]
            },
        ]

        # 统计方向使用频率，仅做信息展示，不作为限制条件。
        usage_scores = {atom["name"]: 0 for atom in direction_atoms}
        for field_key, count in (getattr(self, 'field_modification_history', {}) or {}).items():
            key_upper = str(field_key).upper()
            for atom in direction_atoms:
                if any(token in key_upper for token in atom["keywords"]):
                    usage_scores[atom["name"]] += int(count)

        # 冲突场景下仅“弱偏好”balanced方向，不做硬禁止，保持灵活组合。
        def _rank(atom):
            balanced_penalty = 0 if (not has_heating_cooling_conflict or "balanced" in atom.get("tags", [])) else 1
            return (balanced_penalty, atom["name"])

        sorted_atoms = sorted(direction_atoms, key=_rank)
        focus_count = min(4, len(sorted_atoms))
        focus_atoms = sorted_atoms[:focus_count]

        if has_heating_cooling_conflict:
            directions_text = """【建议优化方向（冲突负荷场景）】
当前供暖与制冷负荷均需改善。
请优先选择对全年能耗更稳健的字段组合，但不要被固定模板束缚。
"""
        else:
            directions_text = "【建议优化方向】本轮可从以下方向灵活组合字段：\n"

        directions_text += "- 说明：以下方向仅作引导，不做对象-字段死绑定；请基于候选对象字段自由排列组合。\n"
        for atom in focus_atoms:
            usage = usage_scores.get(atom["name"], 0)
            sample_tokens = "、".join(atom["keywords"][:4])
            directions_text += f"  • {atom['name']}（历史使用{usage}次，关键词示例：{sample_tokens}）：{atom['description']}\n"

        return directions_text

    def generate_plan_with_knowledge_base(self, user_request):
        """使用知识库生成修改计划（与 main.py 逻辑保持一致）"""
        if not self.knowledge_base:
            self.logger.error("知识库未加载，无法生成计划")
            return None
        
        enhanced_context = self.knowledge_base.get_enhanced_context(user_request)
        
        if not enhanced_context['matched_objects']:
            self.logger.warning("知识库未找到匹配对象")
            return None
        
        kb_context = {
            'user_intent': enhanced_context['user_intent_analysis'],
            'candidates': []
        }
        
        for obj in enhanced_context['matched_objects']:
            obj_type = obj['object_type']
            candidate_fields = obj['candidate_fields']

            if self._has_ite_aircooled_object() and str(obj_type).upper() == 'LIGHTS':
                candidate_fields = [
                    field_info for field_info in candidate_fields
                    if self._normalize_field_label(field_info.get('field_name', '')) != 'RETURN_AIR_FRACTION'
                ]

            # 对有Method约束的对象，不再裁剪字段集合，避免在进入LLM前丢失潜在高价值字段。
            # 仅做“当前激活字段优先展示”的弱排序提示。
            if self._has_method_mapping(obj_type):
                active_fields = self._get_active_method_fields_for_object_type(obj_type)
                if active_fields:
                    candidate_fields = sorted(
                        candidate_fields,
                        key=lambda f: (0 if f.get('field_name') in active_fields else 1, str(f.get('field_name', '')).upper())
                    )

            current_values = {}
            if obj_type in self.base_idf.idfobjects and len(self.base_idf.idfobjects[obj_type]) > 0:
                for field_info in candidate_fields:
                    field = field_info['field_name']
                    current_values[field] = self._pick_representative_field_value(obj_type, field)

            # 优先保留当前可修改（数值且非特殊关键字）的字段，降低无效字段噪声。
            modifiable_candidate_fields = []
            for field_info in candidate_fields:
                field_name = field_info.get('field_name')
                current_value = current_values.get(field_name, "未设置")
                if self._is_numeric_value(current_value) and (not self._is_special_value(current_value)):
                    modifiable_candidate_fields.append(field_info)

            if modifiable_candidate_fields:
                candidate_fields = modifiable_candidate_fields

            field_semantics_list = []
            for field_info in candidate_fields:
                field_semantics_list.append({
                    'field_name': field_info['field_name'],
                    'description': field_info.get('description', ''),
                    'unit': field_info.get('unit', ''),
                    'range': field_info.get('range', []),
                    'semantic': field_info.get('semantic', ''),
                    'related_concepts': field_info.get('related_concepts', [])
                })

            # 与字段语义列表保持一致，避免展示被过滤掉的无效字段值。
            current_values = {f['field_name']: current_values.get(f['field_name'], "未设置") for f in candidate_fields}
            
            kb_context['candidates'].append({
                'object_type': obj_type,
                'description': obj['description'],
                'object_count': len(self.base_idf.idfobjects.get(obj_type, [])),
                'field_semantics': field_semantics_list,
                'current_sample_values': current_values
            })
        candidates_count = len(kb_context.get('candidates', [])) if isinstance(kb_context, dict) else 0
        min_categories = min(4, max(3, candidates_count)) if candidates_count > 0 else 4
        max_modifications = min(6, max(4, candidates_count if candidates_count > 0 else 6))
        min_modifications = max(4, min(5, max_modifications))

        # 不启用“低频补充/反重复”约束，仅保留覆盖度与可执行性要求
        enable_novelty_constraints = False
        base_novelty_directive = ""
        system_prompt = self.knowledge_base.build_system_prompt(
            optimization_mode=self.optimization_mode
        )
        mode = str(getattr(self, 'current_building_mode', '冷热均衡') or '冷热均衡')
        ratio = getattr(self, 'current_heating_to_cooling_ratio', None)
        ratio_text = "无法计算" if ratio is None else f"{ratio:.3f}"
        system_prompt += (
            f"\n\n【建筑模式约束】当前基准建筑模式为：{mode}。"
            f"供暖/制冷能耗比={ratio_text}。"
            f"供暖主导时降低 Fraction_Lost，制冷主导时提高 Fraction_Lost，"
            f"同时将 Fraction_Radiant 视为同类热分配字段保持谨慎，冷热均衡时避免频繁反向调整。"
            f"Zone_Cooling_Design_Supply_Air_Temperature 与 Zone_Heating_Design_Supply_Air_Temperature"
            f" 的累积偏移分别不得超过初始值 +2°C / -2°C。"
        )
        # 数据中心场景提示注入：若 IDF 中存在 ElectricEquipment:ITE:AirCooled，则在 system prompt 中加入物理约束说明
        try:
            ite_present = False
            for ot in getattr(self.base_idf, 'idfobjects', {}) or {}:
                ot_u = str(ot).upper()
                if 'ELECTRICEQUIPMENT:ITE:AIRCOOLED' in ot_u or ot_u.startswith('ELECTRICEQUIPMENT:ITE'):
                    ite_present = True
                    break
            if ite_present:
                system_prompt += "\n\n【数据中心场景物理约束】\n- 本模型含 ElectricEquipment:ITE:AirCooled，IT 设备功率随进气温度线性增加（Power_factor = -1.0 + PLR + 0.06667 × T_inlet），禁止建议升高冷却送风温度。\n- Sizing:Zone / Sizing:System 中的温度参数为系统定型参数，升高冷却温度将导致设计风量增大、风机能耗上升，且同时拉升 IT 设备功耗，严禁作为节能手段使用。\n- Design_Level = 0 的 ElectricEquipment 对象的 Fraction_* 字段对能耗无影响，禁止将其列入优化建议。"
        except Exception:
            pass
        field_usage_summary = self._get_field_usage_summary()
        user_prompt = self.knowledge_base.build_user_prompt(
            user_request=user_request,
            kb_context=kb_context,
            field_usage_summary=field_usage_summary,
            min_categories=min_categories,
            min_modifications=min_modifications,
            max_modifications=max_modifications,
            enable_novelty_constraints=enable_novelty_constraints,
            base_novelty_directive=base_novelty_directive,
            optimization_mode=self.optimization_mode,
        )
        
        try:
            rejected_reasoning_seen = set()
            plan = self._request_plan_from_llm(system_prompt, user_prompt)
            if not plan:
                return None

            max_repair_attempts = max(2, min(3, len(kb_context.get('candidates', [])) // 3 if isinstance(kb_context, dict) else 2))

            # 不做“低频补充/反重复”增强，避免形成功能性限制

            category_count = self._count_plan_categories(plan)
            category_attempt = 0
            while category_count < min_categories and category_attempt < max_repair_attempts:
                category_attempt += 1
                start_reason = f"当前覆盖{category_count}/{min_categories}，对象类别不足"
                self._log_repair_step("类别覆盖校验", category_attempt, "start", reason=start_reason)
                self._log_rejected_plan_reasoning(
                    "类别覆盖触发纠偏",
                    plan,
                    rejected_reasoning_seen,
                    reason=f"对象类别覆盖不足：当前{category_count}，要求至少{min_categories}",
                    attempt_label=f"第{category_attempt}次纠偏",
                    include_reasoning=True,
                    include_reason=False,
                    stage_suffix=f"第{category_attempt}次纠偏前失败候选（类别覆盖）"
                )
                repair_prompt = user_prompt + f"""

【纠偏重生成（必须遵守）】
你上一版仅覆盖{category_count}个优化方面，未达到要求。
请重新生成JSON，并满足：
1) modifications 至少覆盖{min_categories}个不同对象类别（优化方面）
2) 优先扩大对象与字段组合覆盖，并优先选择预期收益更高的组合
3) 优先扩大对象和字段覆盖，避免无效重复尝试
4) 若提到“阈值/上下限/限制/最大/最小”，可修改IdealLoads阈值字段；否则优先修改Sizing:Zone设计温度字段
5) 不得修改特殊关键字字段（autosize/autocalculate等）
"""
                repaired_plan = self._request_plan_from_llm(system_prompt, repair_prompt, temperature=min(0.35, 0.12 + 0.06 * category_attempt))
                if repaired_plan:
                    self._log_repair_step("类别覆盖校验", category_attempt, "end", "已收到LLM返回")
                    repaired_augmented_plan = self._force_plan_diversity(
                        repaired_plan,
                        kb_context,
                        target_min_categories=min_categories,
                        enforce_novelty=False
                    ) if enable_novelty_constraints else None
                    candidate_plan = repaired_augmented_plan if repaired_augmented_plan else repaired_plan
                    repaired_count = self._count_plan_categories(candidate_plan)
                    if repaired_count >= category_count:
                        plan = candidate_plan
                        category_count = repaired_count
                        self._log_repair_step("类别覆盖校验", category_attempt, "passed", result=f"覆盖提升至{repaired_count}/{min_categories}")
                    else:
                        self._log_repair_step("类别覆盖校验", category_attempt, "failed", reason=f"重生成后覆盖{repaired_count}/{min_categories}")
                        self._log_rejected_plan_reasoning(
                            "类别覆盖纠偏后仍不足",
                            candidate_plan,
                            rejected_reasoning_seen,
                            reason=f"重生成后类别仍不足：当前{repaired_count}，目标至少{min_categories}",
                            attempt_label=f"第{category_attempt}次纠偏",
                            stage_suffix=f"第{category_attempt}次纠偏返回候选（类别覆盖）",
                            include_reason=False
                        )
                else:
                    self._log_repair_step("类别覆盖校验", category_attempt, "end", "LLM未返回有效方案")

            if category_count < min_categories:
                self.logger.warning(
                    f"LLM纠偏后类别覆盖仍不足（{category_count}/{min_categories}），启动自动字段补全提升覆盖度"
                )
                forced_category_plan = self._force_plan_diversity(
                    plan,
                    kb_context,
                    target_min_categories=min_categories,
                    enforce_novelty=False
                )
                if forced_category_plan:
                    forced_category_count = self._count_plan_categories(forced_category_plan)
                    if forced_category_count > category_count:
                        plan = forced_category_plan
                        category_count = forced_category_count
                        self.logger.info(f"✓ 自动补全后类别覆盖提升至{category_count}个优化方面")

            if category_count < min_categories:
                self.logger.warning(
                    f"最终类别覆盖仍为{category_count}/{min_categories}。已达到纠偏与补全上限，将使用当前最优可行方案继续运行"
                )

            temp_issue = self._get_temperature_mapping_issue(plan, user_request)
            if temp_issue:
                self.logger.warning(f"温度字段映射检查未通过：{temp_issue}，触发一次纠偏重生成")
                self._log_repair_step("温度映射校验", 1, "start", reason=temp_issue)
                self._log_rejected_plan_reasoning(
                    "温度映射触发纠偏",
                    plan,
                    rejected_reasoning_seen,
                    reason=temp_issue,
                    attempt_label="第1次纠偏",
                    include_reasoning=True,
                    include_reason=False,
                    stage_suffix="第1次纠偏前失败候选（温度映射）"
                )
                temp_repair_prompt = user_prompt + f"""

【温度映射纠偏（必须遵守）】
{temp_issue}

规则：
1) 如果文本没有“阈值/上下限/限制/最大/最小”等语义，禁止修改 IdealLoads 的
   Minimum_Cooling_Supply_Air_Temperature / Maximum_Heating_Supply_Air_Temperature。
2) 此时应优先修改 Sizing:Zone 的
   Zone_Cooling_Design_Supply_Air_Temperature / Zone_Heating_Design_Supply_Air_Temperature。
3) 如果文本出现阈值语义，允许修改 IdealLoads 阈值字段；并鼓励同时保留设计温度优化。
4) 可自由组合对象字段，优先保证物理合理与可执行。
请重新生成严格JSON。
"""
                temp_repaired_plan = self._request_plan_from_llm(system_prompt, temp_repair_prompt, temperature=0.18)
                if temp_repaired_plan:
                    self._log_repair_step("温度映射校验", 1, "end", "已收到LLM返回")
                    repaired_issue = self._get_temperature_mapping_issue(temp_repaired_plan, user_request)
                    if not repaired_issue:
                        plan = temp_repaired_plan
                        self._log_repair_step("温度映射校验", 1, "passed", result="返回方案满足映射规则")
                    else:
                        self._log_repair_step("温度映射校验", 1, "failed", reason=repaired_issue)
                        self._log_rejected_plan_reasoning(
                            "温度映射纠偏后仍不满足",
                            temp_repaired_plan,
                            rejected_reasoning_seen,
                            reason=repaired_issue,
                            attempt_label="第1次纠偏",
                            stage_suffix="第1次纠偏返回候选（温度映射）",
                            include_reason=False
                        )
                        self.logger.warning(f"温度字段映射纠偏后仍未完全满足：{repaired_issue}，将继续执行当前最优可行方案")
                else:
                    self._log_repair_step("温度映射校验", 1, "end", "LLM未返回有效方案")
            
            # ========== 字段多样性检查 ==========
            is_diverse, diversity_issue = self._check_field_diversity(plan)
            diversity_attempt = 0
            while not is_diverse and diversity_issue and diversity_attempt < max_repair_attempts:
                diversity_attempt += 1
                self._log_repair_step("字段多样性校验", diversity_attempt, "start", reason=diversity_issue)
                self._log_rejected_plan_reasoning(
                    "字段多样性触发纠偏",
                    plan,
                    rejected_reasoning_seen,
                    reason=diversity_issue,
                    attempt_label=f"第{diversity_attempt}次纠偏",
                    include_reasoning=True,
                    include_reason=False,
                    stage_suffix=f"第{diversity_attempt}次纠偏前失败候选（字段多样性）"
                )
                diversity_repair_prompt = user_prompt + f"""

【字段多样性纠偏（必须遵守）】
{diversity_issue}

要求：
1) 避免过度集中于少数字段，保持对象与字段覆盖度
2) 在保证可执行和物理合理前提下，优先选择预期节能贡献更高的字段组合
3) 至少覆盖多个对象类别（建议>=3）
4) 参考【历史字段修改频率统计】，用于观察分布，不作为硬性选择限制
5) 对象与字段组合应体现清晰的收益导向，避免低收益试探
请重新生成包含更多样化字段的JSON方案。
"""
                diversity_repaired_plan = self._request_plan_from_llm(system_prompt, diversity_repair_prompt, temperature=min(0.4, 0.16 + 0.08 * diversity_attempt))
                if diversity_repaired_plan:
                    self._log_repair_step("字段多样性校验", diversity_attempt, "end", "已收到LLM返回")
                    repaired_augmented_plan = self._force_plan_diversity(
                        diversity_repaired_plan,
                        kb_context,
                        target_min_categories=min_categories,
                        enforce_novelty=False
                    ) if enable_novelty_constraints else None
                    candidate_plan = repaired_augmented_plan if repaired_augmented_plan else diversity_repaired_plan
                    repaired_is_diverse, repaired_issue = self._check_field_diversity(candidate_plan)
                    if repaired_is_diverse:
                        plan = candidate_plan
                        self._log_repair_step("字段多样性校验", diversity_attempt, "passed", result="返回方案通过多样性校验")
                        self.logger.info("✓ 多样性纠偏成功，已采用新方案")
                        is_diverse = True
                        diversity_issue = None
                    else:
                        self._log_repair_step("字段多样性校验", diversity_attempt, "failed", reason=repaired_issue)
                        self._log_rejected_plan_reasoning(
                            "多样性纠偏后仍不满足",
                            candidate_plan,
                            rejected_reasoning_seen,
                            reason=repaired_issue,
                            attempt_label=f"第{diversity_attempt}次纠偏",
                            stage_suffix=f"第{diversity_attempt}次纠偏返回候选（字段多样性）",
                            include_reason=False
                        )
                        plan = candidate_plan
                        is_diverse = False
                        diversity_issue = repaired_issue
                else:
                    self._log_repair_step("字段多样性校验", diversity_attempt, "end", "LLM未返回有效方案")

            if not is_diverse and diversity_issue:
                # 多样性纠偏LLM仍未完全满足时，执行系统自动多样性重排
                self.logger.warning("多样性纠偏后仍未完全满足，启动自动多样性重排补救")
                diversity_forced_plan = self._force_plan_diversity(
                    plan,
                    kb_context,
                    target_min_categories=min_categories,
                    enforce_novelty=False
                ) if enable_novelty_constraints else None
                if diversity_forced_plan:
                    forced_is_diverse, forced_issue = self._check_field_diversity(diversity_forced_plan)
                    if forced_is_diverse:
                        plan = diversity_forced_plan
                        self.logger.info("✓ 自动多样性重排已完成，已采用重排方案")
                    else:
                        if diversity_forced_plan:
                            plan = diversity_forced_plan
                        self.logger.warning(f"自动多样性重排后仍未完全满足：{forced_issue}，将继续执行当前最优可行方案")

            return plan
        except Exception as e:
            self.logger.error(f"LLM 调用失败: {e}")
            return None

    def _force_plan_diversity(self, origin_plan, kb_context, target_min_categories=4, enforce_novelty=True):
        """强制执行多样性重排：当LLM纠偏仍失败时的兜底方案。
        
        策略：
        1. 收集原方案中已使用字段，标记为已占用
        2. 从知识库候选对象中补充“历史低频/未出现”的对象字段
        3. 尽可能将对象类别覆盖补齐到 target_min_categories
        4. 使用保守且物理合理的表达式（避免反优化）
        """
        if not isinstance(origin_plan, dict):
            return None
        
        try:
            used_fields = set()
            obj_field_count = {}
            
            for mod in origin_plan.get('modifications', []):
                obj_type = str(mod.get('object_type', '')).upper().strip()
                for field_name in mod.get('fields', {}).keys():
                    used_fields.add(f"{obj_type}.{str(field_name).upper().strip()}")
                    obj_field_count[obj_type] = obj_field_count.get(obj_type, 0) + 1
            
            origin_categories = set(obj_field_count.keys())
            origin_fields = self._extract_plan_field_keys(origin_plan)
            
            forced_plan = {
                "reasoning": origin_plan.get("reasoning", ""),
                "confidence": origin_plan.get("confidence", "medium"),
                "modifications": list(origin_plan.get("modifications", []))
            }

            candidates = []
            if isinstance(kb_context, dict):
                candidates = kb_context.get('candidates', []) or []

            last_round_fields = set(getattr(self, 'last_round_fields', set()) or set())

            # 收集可补充候选（仅数值且非特殊关键字）
            supplement_pool = []
            for cand in candidates:
                obj_type = str(cand.get('object_type', '')).upper().strip()
                if not obj_type:
                    continue
                for field_info in cand.get('field_semantics', []):
                    field_name = str(field_info.get('field_name', '')).strip()
                    if not field_name:
                        continue
                    current_val = cand.get('current_sample_values', {}).get(field_name, '')
                    if self._is_special_value(current_val) or (not self._is_numeric_value(current_val)):
                        continue

                    field_key = f"{obj_type}.{field_name.upper()}"
                    if field_key in used_fields:
                        continue

                    is_new_object = 0 if obj_type in origin_categories else 1
                    not_in_last_round = 1 if field_key not in last_round_fields else 0

                    # 按“优先补齐对象类别 + 本轮未用 + 稳定字典序”排序，不做低频/高频偏置
                    sort_key = (
                        -is_new_object,
                        -not_in_last_round,
                        obj_type,
                        field_name.upper()
                    )
                    supplement_pool.append((sort_key, obj_type, field_name, field_key))

            supplement_pool.sort(key=lambda x: x[0])

            target_new_categories = max(0, int(target_min_categories) - len(origin_categories))
            max_additions = max(2, min(10, target_new_categories + 4))

            # 仅根据覆盖度控制补充数量，不做“低频补充”要求
            if last_round_fields and origin_fields:
                max_additions = min(12, max(max_additions, 4))

            added_count = 0
            covered_categories = set(origin_categories)
            for _, target_type, field_name, field_key in supplement_pool:
                if added_count >= max_additions:
                    break

                expr = self._build_balanced_expression_for_field(target_type, field_name)
                forced_plan['modifications'].append({
                    "object_type": target_type,
                    "name_filter": None,
                    "apply_to_all": True,
                    "reasoning": f"补充{target_type}的{field_name}优化以提升多样性与覆盖度",
                    "fields": {field_name: expr}
                })
                used_fields.add(field_key)
                covered_categories.add(target_type)
                added_count += 1

                if len(covered_categories) >= int(target_min_categories) and added_count >= 2:
                    break

            if added_count == 0:
                # 这是可预期场景：候选可能已被用尽或均不可修改，不应视为错误告警
                total_candidates = len(candidates)
                self.logger.info(
                    f"自动多样性重排未补充新字段：候选对象数={total_candidates}，"
                    f"可能原因包括字段已使用、字段非数值或字段为特殊关键字（如autosize）"
                )
                return None

            if len(covered_categories) > len(origin_categories):
                self.logger.info(
                    f"自动多样性重排：补充了{added_count}项字段（覆盖度优先）；对象类别覆盖由{len(origin_categories)}提升到{len(covered_categories)}"
                )
                if len(origin_categories) == 0:
                    self.logger.info("说明：原方案缺少有效对象类别（通常是modifications为空或字段无效），重排后已补入可执行对象类别")
            else:
                self.logger.info(
                    f"自动多样性重排：补充了{added_count}项字段（覆盖度优先）；对象类别保持{len(covered_categories)}"
                )
            return self._deduplicate_plan_modifications(forced_plan, context_tag="自动多样性重排")
        
        except Exception as e:
            self.logger.error(f"自动多样性重排失败: {e}")
            return None

    def _log_rejected_plan_reasoning(
        self,
        title,
        candidate_plan,
        dedup_cache=None,
        reason=None,
        attempt_label=None,
        include_reasoning=True,
        stage_suffix=None,
        include_reason=True
    ):
        """在告警场景打印不满足要求方案的原因；可按需附带推理文本。"""
        reasoning = ""
        if isinstance(candidate_plan, dict):
            reasoning = str(candidate_plan.get("reasoning", "") or "").strip()

        field_keys = self._extract_plan_field_keys(candidate_plan)
        fingerprint = f"{reasoning}|{'|'.join(sorted(field_keys))}"
        if dedup_cache is not None:
            if fingerprint in dedup_cache:
                return
            dedup_cache.add(fingerprint)

        if include_reason:
            reason_text = str(reason or "未提供失败原因").strip()
            label_prefix = f"[{attempt_label}] " if attempt_label else ""
            self.logger.warning(f"【{title}】{label_prefix}原因：{reason_text}")

        if include_reasoning:
            stage = stage_suffix if stage_suffix else f"不可取候选方案{f' - {attempt_label}' if attempt_label else ''}"
            self._log_plan_reasoning(
                stage=stage,
                plan=candidate_plan,
                level="warning"
            )

    def _log_repair_step(self, check_name, attempt, phase, result=None, reason=None):
        """统一记录纠偏步骤，保证“启动-结束-结果”语义一致。"""
        if phase == "start":
            tail = f"：{reason}" if reason else ""
            self.logger.info(f"【{check_name}】启动第{attempt}次纠偏{tail}")
            return

        if phase == "failed":
            tail = f"：{reason}" if reason else ""
            self.logger.warning(f"【{check_name}】第{attempt}次纠偏结果未通过{tail}")
            return

        if phase == "passed":
            tail = f"：{result}" if result else ""
            self.logger.info(f"【{check_name}】第{attempt}次纠偏结果通过{tail}")
            return

        tail = f"：{result}" if result else ""
        self.logger.info(f"【{check_name}】第{attempt}次纠偏结束{tail}")

    def _format_reasoning_numbered(self, reasoning_text):
        """把长推理文本格式化为序号列表，便于阅读与排查。"""
        text = str(reasoning_text or "").strip()
        if not text:
            return "(无推理文本)"

        raw_parts = re.split(r"[\n\r]+|[。；;]", text)
        parts = []
        for part in raw_parts:
            p = str(part).strip()
            if not p:
                continue
            p = re.sub(r"^\d+[\.|、|\)]\s*", "", p)
            parts.append(p)

        if not parts:
            return text

        def _ensure_period(s):
            """若句末没有标点，补充句号。"""
            if s and s[-1] not in "。！？!?":
                return s + "。"
            return s

        return "\n".join([f"{idx}. {_ensure_period(item)}" for idx, item in enumerate(parts, start=1)])

    def _log_plan_reasoning(self, stage, plan, level="info"):
        """统一输出推理日志：标识来源阶段，并用序号格式化。"""
        plan = self._deduplicate_plan_modifications(plan, context_tag=f"日志:{stage}")

        reasoning = ""
        if isinstance(plan, dict):
            reasoning = str(plan.get("reasoning", "") or "").strip()

        # 在输出推理前，计算并记录建议的丰富度与相似度指标，便于直观对比
        try:
            mods = []
            if isinstance(plan, dict):
                mods = plan.get('modifications', []) or []
            unique_fields = set()
            for m in mods:
                obj_type = str(m.get('object_type', '')).upper().strip()
                fields = m.get('fields', {}) if isinstance(m.get('fields', {}), dict) else {}
                for f_name in fields.keys():
                    unique_fields.add(f"{obj_type}.{str(f_name).upper().strip()}")

            # 丰富度（统一口径）：对象.字段 去重后的字段数量
            num_unique_fields = len(unique_fields)
            # 对象类别数
            num_categories = len({str(m.get('object_type', '')).upper().strip() for m in mods if m.get('object_type')})

            # 相似度（统一口径）：
            # 分子=与上一轮重复的对象.字段数量（去重）
            # 分母=本轮对象.字段数量（去重）
            try:
                last_round = set([f.upper() for f in (getattr(self, 'last_round_fields', set()) or set())])
            except Exception:
                last_round = set()
            overlap_ratio = 0.0
            overlap_count = 0
            if num_unique_fields > 0 and last_round:
                overlap_count = len(unique_fields & last_round)
                overlap_ratio = overlap_count / float(num_unique_fields)

            metrics_line = (
                f"【建议指标】丰富度: 字段类别 {num_unique_fields}项（对象.字段去重）；"
                f"对象类别: {num_categories}个；相似度: 与上一轮字段重复率 {overlap_ratio:.1%} ({overlap_count}/{num_unique_fields})"
            )
            # 先以 info 级别打印指标，确保可见性（后续的reasoning仍按level输出）
            self.logger.info(metrics_line)
        except Exception as _e:
            self.logger.debug(f"计算建议指标失败: {_e}")

        header = f"【LLM推理过程 - {stage}】"
        body = self._format_reasoning_numbered(reasoning)

        if str(level).lower() == "warning":
            self.logger.warning(f"{header}\n{body}")
        else:
            self.logger.info(f"{header}\n{body}")

    def _extract_plan_field_keys(self, plan):
        """提取计划中的对象.字段键集合，用于去重与提示增强。"""
        keys = set()
        if not isinstance(plan, dict):
            return keys

        for mod in plan.get("modifications", []):
            obj_type = str(mod.get("object_type", "")).upper().strip()
            fields = mod.get("fields", {})
            if not obj_type or not isinstance(fields, dict):
                continue
            for field_name in fields.keys():
                keys.add(f"{obj_type}.{str(field_name).upper().strip()}")

        return keys

    def _deduplicate_plan_modifications(self, plan, context_tag=""):
        """按对象分组合并并去重重复字段，保证同轮建议字段唯一。"""
        if not isinstance(plan, dict):
            return plan

        modifications = plan.get("modifications", [])
        if not isinstance(modifications, list) or not modifications:
            return plan

        bucket_order = []
        bucket_map = {}
        total_before = 0

        for mod in modifications:
            if not isinstance(mod, dict):
                continue
            object_type = str(mod.get("object_type", "")).strip()
            if not object_type:
                continue

            name_filter = mod.get("name_filter", None)
            apply_to_all = bool(mod.get("apply_to_all", True))
            bucket_key = (
                object_type.upper(),
                str(name_filter).upper() if name_filter is not None else None,
                apply_to_all,
            )

            if bucket_key not in bucket_map:
                bucket_map[bucket_key] = {
                    "object_type": object_type,
                    "name_filter": name_filter,
                    "apply_to_all": apply_to_all,
                    "fields": {},
                }
                bucket_order.append(bucket_key)

            fields = mod.get("fields", {})
            if not isinstance(fields, dict):
                continue

            for field_name, expr in fields.items():
                total_before += 1
                field_norm = str(field_name).upper().strip()
                # 后出现的同字段覆盖前者，避免重复建议
                bucket_map[bucket_key]["fields"][field_norm] = (str(field_name).strip(), expr)

        merged_mods = []
        total_after = 0
        for bucket_key in bucket_order:
            bucket = bucket_map[bucket_key]
            raw_fields = bucket.pop("fields", {})
            if not raw_fields:
                continue

            bucket["fields"] = {orig_name: expr for _, (orig_name, expr) in raw_fields.items()}
            total_after += len(bucket["fields"])
            merged_mods.append(bucket)

        if not merged_mods:
            return plan

        new_plan = dict(plan)
        new_plan["modifications"] = merged_mods

        removed = max(0, total_before - total_after)
        if removed > 0:
            tag = f"[{context_tag}] " if context_tag else ""
            self.logger.info(f"{tag}建议去重：移除{removed}项重复字段，保留{total_after}项字段")

        return new_plan

    def _build_novelty_directive(self, rejected_plan=None, max_items=10):
        """构建给LLM的低频/未出现字段约束，减少重复提案。"""
        rejected_keys = self.knowledge_base.extract_plan_field_keys(rejected_plan) if rejected_plan else set()
        return self.knowledge_base.build_novelty_directive(
            last_round_fields=getattr(self, "last_round_fields", set()) or set(),
            field_modification_history=getattr(self, "field_modification_history", {}) or {},
            rejected_plan_keys=rejected_keys,
            max_items=max_items,
        )

    def _build_retry_anti_repeat_directive(self, rejected_plan=None, max_items=12):
        """构建重试时的反重复约束，明确禁止原样返回同一字段集合。"""
        rejected_keys = self.knowledge_base.extract_plan_field_keys(rejected_plan) if rejected_plan else set()
        return self.knowledge_base.build_retry_anti_repeat_directive(
            last_round_fields=getattr(self, "last_round_fields", set()) or set(),
            rejected_plan_keys=rejected_keys,
            max_items=max_items,
        )

    def _build_balanced_expression_for_field(self, object_type, field_name):
        """为指定字段构造保守平衡的表达式（用于多样性补充）。"""
        return self.knowledge_base.build_balanced_expression_for_field(object_type, field_name)

    def _request_plan_from_llm(self, system_prompt, user_prompt, temperature=0.0):
        """统一的LLM请求入口，负责调用与token日志和详细token统计。"""
        with self.workflows_lock:
            self.llm_calls_count += 1
            call_index = self.llm_calls_count

        workflow_id = getattr(self._log_context, 'workflow_id', None) or getattr(self, 'current_workflow_id', None)
        iteration_in_context = getattr(self._log_context, 'iteration', None)
        llm_start = perf_counter()
        self.logger.info(f"\n🤖 【调用LLM】第{call_index}次调用 - 模型: gpt-5.4")

        try:
            response = self.client.chat.completions.create(
                model="gpt-5.4",
                temperature=temperature,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                response_format={"type": "json_object"}
            )
            plan = json.loads(response.choices[0].message.content)
            plan = self._deduplicate_plan_modifications(plan, context_tag=f"LLM返回#{call_index}")
            usage = response.usage
        finally:
            llm_elapsed = perf_counter() - llm_start
            self._record_workflow_timing(
                workflow_id,
                "llm",
                llm_elapsed,
                call_label=f"llm_call_{call_index}",
                extra={
                    'global_call_index': call_index,
                    'temperature': temperature,
                    'iteration': iteration_in_context
                }
            )
            if workflow_id:
                iter_label = f"第{iteration_in_context}轮" if iteration_in_context else "未知轮次"
                self.logger.info(
                    f"【计时】[{workflow_id}] LLM调用 #{call_index} ({iter_label}) 耗时: {llm_elapsed:.2f}s"
                )

        # 详细token统计
        input_tokens = getattr(usage, 'prompt_tokens', 0)
        output_tokens = getattr(usage, 'completion_tokens', 0)
        cached_input_tokens = getattr(usage, 'cached_prompt_tokens', 0) if hasattr(usage, 'cached_prompt_tokens') else 0
        total_tokens = getattr(usage, 'total_tokens', input_tokens + output_tokens)

        # 分别累计
        self.total_input_tokens += input_tokens
        self.total_output_tokens += output_tokens
        self.total_cached_input_tokens += cached_input_tokens
        self.total_tokens_used = getattr(self, 'total_tokens_used', 0) + total_tokens

        # 记录到对应工作流，便于按轮次导出 token 明细
        if workflow_id and workflow_id in self.workflows:
            with self.workflows_lock:
                wf = self.workflows.get(workflow_id)
                if wf is not None:
                    wf.setdefault('llm_token_records', []).append({
                        'call_label': f"llm_call_{call_index}",
                        'iteration': iteration_in_context,
                        'input_tokens': int(input_tokens or 0),
                        'output_tokens': int(output_tokens or 0),
                        'cached_input_tokens': int(cached_input_tokens or 0),
                        'total_tokens': int(total_tokens or 0),
                        'temperature': temperature,
                    })

        self.logger.info("✓ LLM分析完成")
        self.logger.info(f"  - Input Tokens: {input_tokens:,}")
        self.logger.info(f"  - Output Tokens: {output_tokens:,}")
        self.logger.info(f"  - Cached Input Tokens: {cached_input_tokens:,}")
        self.logger.info(f"  - Temperature: {temperature}")
        self.logger.info(f"  - 本次总计: {total_tokens:,} tokens")
        self.logger.info(f"  - 累计 Input: {self.total_input_tokens:,} tokens")
        self.logger.info(f"  - 累计 Output: {self.total_output_tokens:,} tokens")
        self.logger.info(f"  - 累计 Cached Input: {self.total_cached_input_tokens:,} tokens")
        self.logger.info(f"  - 累计总计: {self.total_tokens_used:,} tokens")
        return plan

    def _count_plan_categories(self, plan):
        """统计计划中涉及的对象类别数量。"""
        if not isinstance(plan, dict):
            return 0

        categories = set()
        for mod in plan.get("modifications", []):
            object_type = str(mod.get("object_type", "")).strip()
            fields = mod.get("fields", {})
            if not object_type or not isinstance(fields, dict) or not fields:
                continue
            categories.add(object_type.upper())

        return len(categories)

    def _contains_threshold_intent(self, text):
        """判断文本是否包含阈值/上下限语义。"""
        return self.knowledge_base.contains_threshold_intent(text)
    
    def _print_modification_statistics(self, target_updates):
        """打印本轮修改的统计信息：修改了多少个object，每个object修改了多少个field"""
        if not target_updates:
            self.logger.info("\n【本轮修改统计】无修改")
            return
        
        # 按对象类型和名称分组
        objects_modified = {}
        for update in target_updates:
            obj_key = f"{update['type']} ({update['name']})"
            if obj_key not in objects_modified:
                objects_modified[obj_key] = []
            objects_modified[obj_key].append(update['field'])
        
        total_objects = len(objects_modified)
        total_fields = len(target_updates)
        
        self.logger.info("\n" + "="*100)
        self.logger.info("【本轮修改统计】")
        self.logger.info("="*100)
        self.logger.info(f"修改对象总数: {total_objects}")
        self.logger.info(f"修改字段总数: {total_fields}")
        self.logger.info("")
        
        for obj_key, fields in sorted(objects_modified.items()):
            self.logger.info(f"  ▶ {obj_key}: {len(fields)} 个字段")
            for field in fields:
                self.logger.info(f"      • {field}")
        
        self.logger.info("="*100 + "\n")
    
    def _update_field_modification_history(self, target_updates):
        """更新字段修改频率历史记录，并保存本轮字段列表供下轮差异性检查"""
        # 保存本轮修改的字段（用于下一轮的差异性检查）
        current_round_fields = set()
        
        for update in target_updates:
            field_key = f"{update['type']}.{update['field']}"
            
            # 更新频率统计
            if field_key not in self.field_modification_history:
                self.field_modification_history[field_key] = 0
            self.field_modification_history[field_key] += 1
            
            # 记录本轮字段
            current_round_fields.add(field_key.upper())
        
        # 更新上一轮字段列表（供下一轮对比）
        self.last_round_fields = current_round_fields

    def _update_effectiveness_history(self, workflow_id, delta_total_saved_kwh):
        """记录本轮字段/对象的实际节能效果（相对上一轮）。"""
        if not workflow_id or workflow_id not in self.workflows:
            return

        try:
            delta = float(delta_total_saved_kwh)
        except Exception:
            return

        round_fields = set(self.last_round_fields or set())
        if not round_fields:
            return

        with self.workflows_lock:
            wf = self.workflows.get(workflow_id)
            if not wf:
                return

            field_eff = wf.get('field_effectiveness')
            if not isinstance(field_eff, dict):
                field_eff = {}

            object_eff = wf.get('object_effectiveness')
            if not isinstance(object_eff, dict):
                object_eff = {}

            for field_key in round_fields:
                fk = str(field_key).upper().strip()
                rec = field_eff.get(fk, {'uses': 0, 'total_delta_kwh': 0.0})
                rec['uses'] = int(rec.get('uses', 0)) + 1
                rec['total_delta_kwh'] = float(rec.get('total_delta_kwh', 0.0)) + delta
                field_eff[fk] = rec

                obj_type = fk.split('.', 1)[0] if '.' in fk else fk
                orec = object_eff.get(obj_type, {'uses': 0, 'total_delta_kwh': 0.0})
                orec['uses'] = int(orec.get('uses', 0)) + 1
                orec['total_delta_kwh'] = float(orec.get('total_delta_kwh', 0.0)) + delta
                object_eff[obj_type] = orec

            wf['field_effectiveness'] = field_eff
            wf['object_effectiveness'] = object_eff

    def _update_suggestion_frequency_for_workflow(self, workflow_id, plan):
        """统计每轮最终执行建议中的对象/字段出现频率（按工作流独立记录）。"""
        if not workflow_id or workflow_id not in self.workflows:
            return
        if not isinstance(plan, dict):
            return

        modifications = plan.get('modifications', []) or []
        if not isinstance(modifications, list) or not modifications:
            return

        with self.workflows_lock:
            wf = self.workflows.get(workflow_id)
            if not wf:
                return

            obj_freq = wf.get('suggestion_object_frequency')
            field_freq = wf.get('suggestion_field_frequency')
            obj_freq_by_iter = wf.get('suggestion_object_frequency_by_iteration')
            field_freq_by_iter = wf.get('suggestion_field_frequency_by_iteration')
            if not isinstance(obj_freq, dict):
                obj_freq = {}
            if not isinstance(field_freq, dict):
                field_freq = {}
            if not isinstance(obj_freq_by_iter, dict):
                obj_freq_by_iter = {}
            if not isinstance(field_freq_by_iter, dict):
                field_freq_by_iter = {}

            iteration_no = getattr(self._log_context, 'iteration', None)
            try:
                iteration_no = int(iteration_no) if iteration_no is not None else None
            except Exception:
                iteration_no = None

            if iteration_no is not None:
                iter_key = str(iteration_no)
                if iter_key not in obj_freq_by_iter or not isinstance(obj_freq_by_iter.get(iter_key), dict):
                    obj_freq_by_iter[iter_key] = {}
                if iter_key not in field_freq_by_iter or not isinstance(field_freq_by_iter.get(iter_key), dict):
                    field_freq_by_iter[iter_key] = {}

            for mod in modifications:
                if not isinstance(mod, dict):
                    continue
                obj_type = str(mod.get('object_type', '')).strip()
                if not obj_type:
                    continue
                obj_key = obj_type.upper()
                obj_freq[obj_key] = int(obj_freq.get(obj_key, 0)) + 1
                if iteration_no is not None:
                    iter_key = str(iteration_no)
                    obj_freq_by_iter[iter_key][obj_key] = int(obj_freq_by_iter[iter_key].get(obj_key, 0)) + 1

                fields = mod.get('fields', {})
                if not isinstance(fields, dict):
                    continue
                for field_name in fields.keys():
                    field_key = f"{obj_key}.{str(field_name).strip().upper()}"
                    field_freq[field_key] = int(field_freq.get(field_key, 0)) + 1
                    if iteration_no is not None:
                        iter_key = str(iteration_no)
                        field_freq_by_iter[iter_key][field_key] = int(field_freq_by_iter[iter_key].get(field_key, 0)) + 1

            wf['suggestion_object_frequency'] = obj_freq
            wf['suggestion_field_frequency'] = field_freq
            wf['suggestion_object_frequency_by_iteration'] = obj_freq_by_iter
            wf['suggestion_field_frequency_by_iteration'] = field_freq_by_iter
    
    def _get_field_usage_summary(self, max_high_freq=10, max_low_freq=10):
        """生成字段使用频率摘要，用于LLM prompt"""
        return self.knowledge_base.get_field_usage_summary(
            field_modification_history=getattr(self, "field_modification_history", {}) or {},
            max_high_freq=max_high_freq,
            max_low_freq=max_low_freq,
        )
    
    def _check_field_diversity(self, plan):
        """检查优化方案的字段多样性。"""
        return self.knowledge_base.check_field_diversity(
            plan=plan,
            last_round_fields=getattr(self, "last_round_fields", set()) or set(),
            field_modification_history=getattr(self, "field_modification_history", {}) or {},
        )

    def _get_temperature_mapping_issue(self, plan, user_request):
        """校验温度建议是否符合“设计温度优先、阈值按语义启用”的规则。"""
        return self.knowledge_base.get_temperature_mapping_issue(plan, user_request)

    def _filter_fields_by_method(self, object_type, sample_obj, candidate_fields):
        """
        根据对象的 Calculation Method 字段过滤候选字段，避免选错计算方式。
        仅在能明确匹配时收缩字段，否则返回原候选列表。
        """
        if not candidate_fields:
            return candidate_fields

        target_field = self._get_method_target_field(object_type, sample_obj)
        if not target_field:
            return candidate_fields

        if target_field in candidate_fields:
            return [target_field]
        return candidate_fields

    def _get_active_method_fields_for_object_type(self, object_type, max_samples=200):
        """返回对象类型内按Calculation Method实际激活过的字段集合。"""
        active_fields = set()
        if not self._has_method_mapping(object_type):
            return active_fields

        objs = list(self.base_idf.idfobjects.get(object_type, []) or [])
        if not objs:
            return active_fields

        for obj in objs[:max_samples]:
            try:
                target_field = self._get_method_target_field(object_type, obj)
            except Exception:
                target_field = None
            if target_field:
                active_fields.add(target_field)

        return active_fields

    def _pick_representative_field_value(self, object_type, field_name, max_samples=200):
        """为提示词选取更可靠字段样本值：优先数值，退化到首个非空值。"""
        objs = list(self.base_idf.idfobjects.get(object_type, []) or [])
        if not objs:
            return "未设置"

        fallback = None
        for obj in objs[:max_samples]:
            try:
                val = getattr(obj, field_name, None)
            except Exception:
                continue

            if val is None:
                continue

            text = str(val).strip()
            if not text:
                continue

            if fallback is None:
                fallback = text

            if self._is_numeric_value(val):
                return text

        return fallback if fallback is not None else "未设置"

    def _get_method_field_map(self):
        """返回按对象类型定义的 Calculation Method → 有效字段映射。"""
        return {
            "Lights": ("Design_Level_Calculation_Method", {
                "WATTS/AREA": "Watts_per_Floor_Area",
                "WATTS/PERSON": "Watts_per_Person",
                "LIGHTINGLEVEL": "Lighting_Level",
            }),
            "ElectricEquipment": ("Design_Level_Calculation_Method", {
                "WATTS/AREA": "Watts_per_Floor_Area",
                "WATTS/PERSON": "Watts_per_Person",
                "EQUIPMENTLEVEL": "Design_Level",
            }),
            "ZoneInfiltration:DesignFlowRate": ("Design_Flow_Rate_Calculation_Method", {
                "FLOW/EXTERIORAREA": "Flow_Rate_per_Exterior_Surface_Area",
                "FLOW/EXTERIORWALLAREA": "Flow_Rate_per_Exterior_Surface_Area",
                "FLOW/AREA": "Flow_Rate_per_Floor_Area",
                "FLOW/ZONE": "Design_Flow_Rate",
                "AIRCHANGES/HOUR": "Air_Changes_per_Hour",
            }),
            "DesignSpecification:OutdoorAir": ("Outdoor_Air_Method", {
                "FLOW/PERSON": "Outdoor_Air_Flow_per_Person",
                "FLOW/AREA": "Outdoor_Air_Flow_per_Zone_Floor_Area",
                "FLOW/ZONE": "Outdoor_Air_Flow_per_Zone",
                "AIRCHANGES/HOUR": "Outdoor_Air_Flow_Air_Changes_per_Hour",
                # Note: methods like SUM or MAXIMUM are ambiguous (may combine fields),
                # so we do not map them to a single target field here to avoid wrong
                # forced replacements. In such cases callers should treat method as
                # non-deterministic and allow LLM-specified fields to be used.
            }),
        }

    def _has_method_mapping(self, object_type):
        return object_type in self._get_method_field_map()

    def _get_method_field_name(self, object_type):
        method_map = self._get_method_field_map()
        if object_type not in method_map:
            return None
        return method_map[object_type][0]

    def _get_method_target_field(self, object_type, sample_obj):
        """根据对象的 Calculation Method 解析当前生效字段名，无法解析时返回 None。"""
        method_field_map = self._get_method_field_map()

        if object_type not in method_field_map:
            return None

        method_field, value_map = method_field_map[object_type]
        method_val = getattr(sample_obj, method_field, None)
        if not method_val:
            return None

        key = str(method_val).upper().replace(" ", "")
        return value_map.get(key)

    def _get_valid_fields_for_method(self, object_type, sample_obj):
        """获取某个对象当前Calculation Method对应的所有有效字段集合。"""
        method_field_map = self._get_method_field_map()

        if object_type not in method_field_map:
            return set()

        method_field, value_map = method_field_map[object_type]
        return set(value_map.values())

    def _is_field_for_method(self, object_type, sample_obj, target_field):
        """检查target_field是否与该对象的当前Calculation Method相匹配。"""
        valid_fields = self._get_valid_fields_for_method(object_type, sample_obj)
        if not valid_fields:
            # 没有method定义则无法验证，返回True（允许修改）
            return True
        return target_field in valid_fields

    def _is_special_value(self, value):
        """检测字段值是否为EnergyPlus特殊关键字（不应修改）。"""
        return self.knowledge_base.is_special_value(value)

    def _is_numeric_value(self, value):
        """判断字段值是否为可计算的数值"""
        return self.knowledge_base.is_numeric_value(value)

    def _filter_conflicting_parameter_modifications(self, target_updates):
        """保留输入修改项，不再对字段组合做硬绑定过滤。

        说明：
        - 字段组合由 LLM 与候选字段动态决定，避免固定搭配导致建议重复。
        - 反优化方向由 `_enforce_no_reverse_energy_updates` 负责修正，不在此处做组合层面的硬约束。
        """
        if not target_updates:
            return target_updates

        return target_updates

    def _check_parameter_coherence(self, object_type, field_name, old_value, new_value, coefficient):
        """参数相关性检查（轻量模式）。

        当前不再对字段之间做硬绑定约束，保持 LLM 字段组合灵活性；
        反优化方向由后续统一物理约束函数修正。
        """
        return None

    def _validate_parameter_value(self, object_type, field_name, value):
        """前置验证：检查参数值是否符合基本有效范围，防止负值或非法值。
        
        这是在修改前的第一道防线，防止明显的物理违规参数进入约束处理。
        """
        try:
            val_num = float(value)
        except (ValueError, TypeError):
            # 非数值，允许通过（后续检查会处理）
            return True
        
        obj_type_u = str(object_type or "").upper()
        field_u = str(field_name or "").upper()
        
        # Material 只保留最基础的正值保护，避免过度限制可优化空间
        if "MATERIAL" in obj_type_u:
            if any(key in field_u for key in ('THICKNESS', 'CONDUCTIVITY', 'DENSITY', 'SPECIFIC_HEAT', 'THERMAL_RESISTANCE')):
                if val_num <= 0:
                    self.logger.warning(
                        f"  [参数验证] {object_type}.{field_name}: 值={val_num} <= 0，非法"
                    )
                    return False
        
        # 光学属性必须在 [0, 1] 范围
        if "GLAZING" in obj_type_u or "GLASS" in obj_type_u:
            optical_fields = [
                'SOLAR_TRANSMITTANCE', 'SOLAR_REFLECTANCE', 'VISIBLE_TRANSMITTANCE',
                'VISIBLE_REFLECTANCE', 'INFRARED_TRANSMITTANCE', 'EMISSIVITY',
                'TRANSMITTANCE', 'REFLECTANCE'
            ]
            for of in optical_fields:
                if of in field_u:
                    if val_num < 0 or val_num > 1:
                        self.logger.warning(
                            f"  [参数验证] {object_type}.{field_name}: 值={val_num}，应在 [0,1]"
                        )
                        return False
                    break
        
        # 厚度只做正值检查，不再限制上限，减少对材料优化的过度收缩
        if "THICKNESS" in field_u:
            if val_num <= 0:
                self.logger.warning(
                    f"  [参数验证] {object_type}.{field_name}: 厚度={val_num}，应大于 0"
                )
                return False
        # Fraction 类型字段（如 Fraction_Lost）必须在 [0,1]
        if 'FRACTION' in field_u:
            try:
                if val_num < 0.0 or val_num > 1.0:
                    self.logger.warning(
                        f"  [参数验证] {object_type}.{field_name}: 值={val_num}，Fraction 字段应在 [0,1]"
                    )
                    return False
            except Exception:
                return False
        
        # 效率参数必须在 [0,1] 范围（包括电机效率、风机效率等）
        if 'EFFICIENCY' in field_u:
            if val_num < 0 or val_num > 1:
                self.logger.warning(
                    f"  [参数验证] {object_type}.{field_name}: 值={val_num}，效率参数应在 [0,1]"
                )
                return False

        # ========== Coil:Heating:Water / Coil:Cooling:Water 流量与容量必须为正 ==========
        if "COIL" in obj_type_u and ("HEATING" in obj_type_u or "COOLING" in obj_type_u) and "WATER" in obj_type_u:
            # 流量字段必须为正
            flow_rate_fields = [
                'MAXIMUM_WATER_FLOW_RATE', 'DESIGN_WATER_FLOW_RATE', 'DESIGN_AIR_FLOW_RATE'
            ]
            for frf in flow_rate_fields:
                if frf in field_u:
                    if val_num <= 0:
                        self.logger.warning(
                            f"  [参数验证] {object_type}.{field_name}: 流量={val_num} <= 0，非法"
                        )
                        return False
                    break
            
            # 容量必须为正
            if 'RATED_CAPACITY' in field_u:
                if val_num <= 0.1:  # 最少0.1W，避免过小的容量
                    self.logger.warning(
                        f"  [参数验证] {object_type}.{field_name}: 容量={val_num} <= 0.1W，非法"
                    )
                    return False
            
            # 温差必须为正
            if 'TEMPERATURE_DIFFERENCE' in field_u:
                if val_num <= 0:
                    self.logger.warning(
                        f"  [参数验证] {object_type}.{field_name}: 温差={val_num} <= 0，非法"
                    )
                    return False
            
            # UA值必须为正
            if 'UFACTOR' in field_u or 'U-FACTOR' in field_u or 'U_FACTOR' in field_u:
                if val_num <= 0.01:  # 最少0.01W/K，避免过小的UA值
                    self.logger.warning(
                        f"  [参数验证] {object_type}.{field_name}: UA值={val_num} <= 0.01W/K，非法"
                    )
                    return False

        return True

    def _enforce_no_reverse_energy_updates(self, target_updates):
        """强制纠正会导致反优化方向的数值修改，确保关键负荷参数不被增大。

        规则（遵循物理节能常识）：
        - 不允许增大：人员/照明/设备功率密度、渗透率、导热系数、SHGC、新风量参数
        - 若检测到增大，自动改为“小幅下降”而非直接丢弃，减少空计划风险
        """
        if not target_updates:
            return target_updates

        def _to_float(v):
            try:
                return float(v)
            except Exception:
                return None

        def _norm(s):
            return str(s or "").upper().replace(" ", "").replace("_", "")

        def _is_forbidden_increase(obj_type, field_name, obj_name=None):
            obj_u = str(obj_type or "").upper()
            fld_n = _norm(field_name)

            # 新风两参数：必须下降或保持，不允许上升
            if "OUTDOORAIR" in obj_u or "DESIGNSPECIFICATION:OUTDOORAIR" in obj_u:
                try:
                    sample_obj = None
                    if isinstance(obj_name, str) and obj_name:
                        sample_obj = base_obj_lookup.get((obj_u, str(obj_name).upper()))
                except Exception:
                    sample_obj = None

                # 若能找到实例并解析出 method 对应的生效字段，则仅当当前修改字段
                # 等于该生效字段时，才认定为“禁止增大”的关键字段；否则不视为该约束范围。
                if sample_obj is not None:
                    method_target = None
                    try:
                        method_target = self._get_method_target_field(obj_type, sample_obj)
                    except Exception:
                        method_target = None

                    if method_target:
                        # 比较规范化后字段名
                        norm_method_target = _norm(method_target)
                        if norm_method_target and norm_method_target == fld_n:
                            return True
                        return False

                # 无法基于实例判断时退回到宽松的字段名子串匹配，保证向后兼容
                if "PERPERSON" in fld_n or ("PERZONE" in fld_n and "AREA" in fld_n):
                    return True

            # 人员密度/照明/设备功率不应上升
            if "PEOPLE" in obj_u and "PEOPLE" in fld_n:
                return True
            if "LIGHTS" in obj_u and ("WATTS" in fld_n or "LIGHTINGLEVEL" in fld_n):
                return True
            if ("ELECTRICEQUIPMENT" in obj_u or "EQUIPMENT" in obj_u) and ("WATTS" in fld_n or "DESIGNLEVEL" in fld_n or "POWER" in fld_n):
                return True

            # 围护与渗透关键参数不应上升
            if "INFILTRATION" in obj_u and ("FLOW" in fld_n or "AIRCHANGES" in fld_n):
                return True
            if ("WINDOW" in obj_u or "GLAZING" in obj_u) and ("SHGC" in fld_n or "SOLARHEATGAIN" in fld_n):
                return True

            return False

        corrected = 0
        # 先构建对象实例查找表，按 (OBJTYPE, OBJNAME) -> instance
        base_obj_lookup = {}
        try:
            for ot, objs in self.base_idf.idfobjects.items():
                ot_u = str(ot).upper()
                for obj in objs:
                    try:
                        oname = self._get_object_identifier(obj).upper()
                    except Exception:
                        oname = ""
                    base_obj_lookup[(ot_u, oname)] = obj
        except Exception:
            base_obj_lookup = {}

        for upd in target_updates:
            coef = upd.get('coefficient')
            old_num = _to_float(upd.get('old_value'))
            new_num = _to_float(upd.get('value'))

            if coef is None or old_num is None or new_num is None:
                continue
            if coef <= 1.0:
                continue
            # 传入对象名以便按实例的 Method 做精确判断
            obj_name_for_check = str(upd.get('name', '')).upper()
            if not _is_forbidden_increase(upd.get('type', ''), upd.get('field', '' ), obj_name_for_check):
                continue

            # 动态回调：增幅越大，回调下降幅度越大（2%~15%）
            proposed_drop = min(0.15, max(0.02, (coef - 1.0) * 0.5))
            fixed_new = old_num * (1.0 - proposed_drop)
            upd['value'] = round(fixed_new, 6)
            upd['coefficient'] = (upd['value'] / old_num) if old_num != 0 else None
            upd['expression'] = f"{upd.get('expression', '')} | auto_non_reverse_fix".strip()
            corrected += 1

            self.logger.info(
                f"  [物理约束修正] {upd.get('type')} ({upd.get('name')}): {upd.get('field')} "
                f"检测到增大({coef:.1%})，已自动修正为下降({proposed_drop:.1%})"
            )

        if corrected > 0:
            self.logger.info(f"[物理约束修正汇总] 共修正 {corrected} 项潜在反优化增大修改")

        return target_updates

    def _enforce_physical_constraints(self, target_updates):
        """对计划修改进行物理约束修正，避免生成非法 IDF。"""
        if not target_updates:
            return target_updates

        def _to_float(v):
            try:
                return float(v)
            except Exception:
                return None

        def _clamp(v, lo, hi):
            return max(lo, min(hi, v))

        def _norm(s):
            return str(s).upper().replace(" ", "")

        # 基础对象索引：用于读取未被修改字段的现值
        base_obj_lookup = {}
        for obj_type, objs in self.base_idf.idfobjects.items():
            obj_type_u = str(obj_type).upper()
            for obj in objs:
                obj_name_u = self._get_object_identifier(obj).upper()
                base_obj_lookup[(obj_type_u, obj_name_u)] = obj

        updates_by_key = {}
        for upd in target_updates:
            key = (str(upd.get('type', '')).upper(), str(upd.get('name', '')).upper(), str(upd.get('field', '')).upper())
            updates_by_key[key] = upd

        # ========== 预扫描：过滤零功率 ElectricEquipment 的无效 fraction 字段（避免被纳入优化候选） ==========
        try:
            ee_zero_blacklist = set()
            for (obj_type_u, obj_name_u), base_obj in list(base_obj_lookup.items()):
                if not obj_type_u.startswith('ELECTRICEQUIPMENT'):
                    continue
                # 读取关键功率字段，优先使用基准对象值
                def _read_base_field(o, fld):
                    fn = _find_field_name(o, fld)
                    return getattr(o, fn, None)

                dl = _read_base_field(base_obj, 'Design_Level')
                warea = _read_base_field(base_obj, 'Watts_per_Floor_Area')
                wperson = _read_base_field(base_obj, 'Watts_per_Person')

                try:
                    dlv = _to_float(dl) if dl is not None else None
                    warea_v = _to_float(warea) if warea is not None else None
                    wperson_v = _to_float(wperson) if wperson is not None else None
                except Exception:
                    dlv = warea_v = wperson_v = None

                if (dlv == 0.0 or dlv is None) and (warea_v == 0.0 or warea_v is None) and (wperson_v == 0.0 or wperson_v is None):
                    # 将常见的非功率 Fraction 字段加入黑名单
                    for fld in ('Fraction_Radiant', 'Fraction_Latent', 'Fraction_Lost'):
                        ee_zero_blacklist.add((obj_type_u, obj_name_u, fld.upper()))

            if ee_zero_blacklist:
                new_target_updates = []
                for upd in target_updates:
                    keyt = (str(upd.get('type', '')).upper(), str(upd.get('name', '')).upper(), str(upd.get('field', '')).upper())
                    if keyt in ee_zero_blacklist:
                        self.logger.info(f"  [过滤无效字段] {keyt[0]} ({keyt[1]}): {keyt[2]} - 设备为零功率，排除优化候选")
                        # 从 updates_by_key 中删除，以免后续约束误处理
                        if keyt in updates_by_key:
                            updates_by_key.pop(keyt, None)
                        continue
                    new_target_updates.append(upd)
                target_updates = new_target_updates
        except Exception:
            # 预扫描非关键，不阻塞主流程
            pass

        # 提前定义辅助函数，避免前向引用问题
        def _find_field_name(obj, candidate):
            candidate_norm = _norm(candidate)
            for fn in getattr(obj, 'fieldnames', []):
                if _norm(fn) == candidate_norm:
                    return fn
            return candidate

        def _get_value(obj_type_u, obj_name_u, field_name):
            key = (obj_type_u, obj_name_u, field_name.upper())
            if key in updates_by_key:
                return updates_by_key[key].get('value'), True

            obj = base_obj_lookup.get((obj_type_u, obj_name_u))
            if obj is None:
                return None, False

            resolved = _find_field_name(obj, field_name)
            return getattr(obj, resolved, None), False

        def _set_value(obj_type_u, obj_name_u, field_name, new_value, reason):
            key = (obj_type_u, obj_name_u, field_name.upper())
            if key in updates_by_key:
                upd = updates_by_key[key]
                old_plan_val = upd.get('value')
                upd['value'] = new_value
                old_num = _to_float(upd.get('old_value'))
                new_num = _to_float(new_value)
                upd['coefficient'] = (new_num / old_num) if (old_num not in (None, 0.0) and new_num is not None) else None
                upd['expression'] = f"{upd.get('expression', '')} | auto_constraint: {reason}".strip()
                self.logger.debug(
                    f"  [约束修正] {obj_type_u} ({obj_name_u}) {field_name}: {old_plan_val} -> {new_value} ({reason})"
                )
                return

            # 未在计划中但需要补充修正，追加一条自动修正更新
            base_obj = base_obj_lookup.get((obj_type_u, obj_name_u))
            if base_obj is None:
                return
            resolved = _find_field_name(base_obj, field_name)
            old_value = getattr(base_obj, resolved, None)
            old_num = _to_float(old_value)
            new_num = _to_float(new_value)
            coefficient = (new_num / old_num) if (old_num not in (None, 0.0) and new_num is not None) else None
            upd = {
                'type': obj_type_u,
                'name': obj_name_u,
                'field': resolved,
                'old_value': old_value,
                'value': new_value,
                'coefficient': coefficient,
                'expression': f"auto_constraint: {reason}"
            }
            target_updates.append(upd)
            updates_by_key[(obj_type_u, obj_name_u, resolved.upper())] = upd
            self.logger.debug(
                f"  [约束补充] {obj_type_u} ({obj_name_u}) {resolved}: {old_value} -> {new_value} ({reason})"
            )

        # ========== 新增约束：区域豁免与渗透率/材料单轮与累计修改上限 ==========
        try:
            # 载入第0轮基准IDF以获取累计基准值（如果存在）
            baseline_obj_lookup = {}
            if getattr(self, 'iteration_history', None) and len(self.iteration_history) > 0:
                baseline_path = self.iteration_history[0].get('idf_path')
                if baseline_path and os.path.exists(baseline_path):
                    try:
                        IDF.setiddname(self.idd_path)
                        baseline_idf = IDF(baseline_path)
                        for ot, objs in baseline_idf.idfobjects.items():
                            ot_u = str(ot).upper()
                            for obj in objs:
                                try:
                                    oname = self._get_object_identifier(obj).upper()
                                except Exception:
                                    oname = ""
                                baseline_obj_lookup[(ot_u, oname)] = obj
                    except Exception:
                        baseline_obj_lookup = {}
        except Exception:
            baseline_obj_lookup = {}

        # 豁免关键词（匹配区域名称，命中则跳过渗透率修改）
        exempt_zone_keywords = [
            'ELEVATOR', 'ELECTRICAL', 'IT ROOM', 'IT HALL', 'IT', 'MRI', 'MECHANICAL', 'PUMP ROOM', 'PUMP'
        ]

        def _is_exempt_zone(zone_name_u: str) -> bool:
            if not zone_name_u:
                return False
            for kw in exempt_zone_keywords:
                # 宽松匹配：关键词出现在区域名中即视为命中
                if kw.replace(' ', '') in zone_name_u.replace(' ', ''):
                    return True
                if kw in zone_name_u:
                    return True
            return False

        # 对已经被锁定的字段，强制保持原值
        for upd in list(target_updates):
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            field_u = str(upd.get('field', '')).upper()
            lock_key = f"{obj_type_u}.{obj_name_u}.{field_u}"
            if lock_key in (getattr(self, 'field_locks', {}) or {}):
                # 恢复为旧值并标记原因
                _set_value(obj_type_u, obj_name_u, upd.get('field'), upd.get('old_value'), 'locked_field_no_further_changes')

        # 处理 ZoneInfiltration 相关累计与豁免约束
        infiltration_fields = set([
            'FLOW_RATE_PER_EXTERIOR_SURFACE_AREA',
            'AIR_CHANGES_PER_HOUR',
            'FLOW_RATE_PER_FLOOR_AREA',
            'FLOW_RATE_PER_EXTERIOR_SURFACE_AREA'.replace('_', ''),
        ])

        for upd in list(target_updates):
            try:
                obj_type_u = str(upd.get('type', '')).upper()
                obj_name_u = str(upd.get('name', '')).upper()
                field_name = upd.get('field', '')
                field_u = str(field_name).upper()
                if obj_type_u == 'ZONEINFILTRATION:DESIGNFLOWRATE':
                    # 豁免区域检查：若命中关键词，则禁止修改渗透率相关字段
                    if _is_exempt_zone(obj_name_u):
                        _set_value(obj_type_u, obj_name_u, field_name, upd.get('old_value'), 'exempt_zone_skip_infiltration')
                        continue

                    # 对关键渗透率字段执行累计下限检查（相对第0轮基准值）
                    # 支持几种常见字段名形式
                    candidate_field_names = [
                        'Flow_Rate_per_Exterior_Surface_Area',
                        'Air_Changes_per_Hour',
                        'Flow_Rate_per_Floor_Area'
                    ]
                    if any(cf.upper() == field_u or cf.upper().replace('_','') == field_u.replace('_','') for cf in candidate_field_names):
                        # 获取基准值
                        base_val = None
                        try:
                            bobj = baseline_obj_lookup.get((obj_type_u, obj_name_u))
                            if bobj is not None:
                                # 尝试解析基准对象的字段名
                                for fn in getattr(bobj, 'fieldnames', []):
                                    if str(fn).upper().replace(' ', '').replace('_','') == field_u.replace(' ', '').replace('_',''):
                                        base_val = getattr(bobj, fn, None)
                                        break
                        except Exception:
                            base_val = None

                        try:
                            base_num = float(base_val) if base_val is not None else None
                        except Exception:
                            base_num = None

                        # 若能获取到基准值，则计算累计下限（>= 基准 * 0.40）
                        if base_num is not None:
                            min_allowed = base_num * 0.40
                            new_num = None
                            try:
                                new_num = float(upd.get('value'))
                            except Exception:
                                new_num = None

                            if new_num is not None and new_num < min_allowed:
                                # 设置为累计下限并锁定该字段以防后续轮次继续降低
                                _set_value(obj_type_u, obj_name_u, field_name, round(min_allowed, 8), 'infiltration_cumulative_min_40pct')
                                # 记录字段锁
                                if not hasattr(self, 'field_locks'):
                                    self.field_locks = {}
                                lock_key = f"{obj_type_u}.{obj_name_u}.{str(field_name).upper()}"
                                self.field_locks[lock_key] = 'cumulative_reduction_exceeded_60%_locked'
            except Exception:
                continue
        # ========== 结束新增约束 ==========

        # 自动修正：对所有包含 'FRACTION' 的字段进行强制 [0,1] 限制，防止 EnergyPlus 报错
        for upd in list(target_updates):
            try:
                fld_norm = _norm(upd.get('field', ''))
                if 'FRACTION' in fld_norm:
                    val = _to_float(upd.get('value'))
                    if val is None:
                        continue
                    clamped = _clamp(val, 0.0, 1.0)
                    if clamped != val:
                        # 使用约束设置函数统一记录修改来源
                        _set_value(str(upd.get('type', '')).upper(), str(upd.get('name', '')).upper(), upd.get('field', ''), clamped, 'auto_clamp_fraction_[0,1]')
            except Exception:
                continue

        # 仅处理本次涉及的 WindowMaterial:Glazing 对象
        glazing_keys = set()
        for upd in target_updates:
            if str(upd.get('type', '')).upper() == 'WINDOWMATERIAL:GLAZING':
                glazing_keys.add((str(upd.get('type', '')).upper(), str(upd.get('name', '')).upper()))

        for obj_type_u, obj_name_u in glazing_keys:
            # 针对玻璃材料执行完整物理约束，避免 GetMaterialData 报错导致模拟终止。
            field_defs = {
                'SOLAR_T': 'Solar_Transmittance_at_Normal_Incidence',
                'SOLAR_RF': 'Front_Side_Solar_Reflectance_at_Normal_Incidence',
                'SOLAR_RB': 'Back_Side_Solar_Reflectance_at_Normal_Incidence',
                'VIS_T': 'Visible_Transmittance_at_Normal_Incidence',
                'VIS_RF': 'Front_Side_Visible_Reflectance_at_Normal_Incidence',
                'VIS_RB': 'Back_Side_Visible_Reflectance_at_Normal_Incidence',
                'IR_T': 'Infrared_Transmittance_at_Normal_Incidence',
                'IR_EF': 'Front_Side_Infrared_Hemispherical_Emissivity',
                'IR_EB': 'Back_Side_Infrared_Hemispherical_Emissivity',
                'DIRT': 'Dirt_Correction_Factor_for_Solar_and_Visible_Transmittance',
                'THICKNESS': 'Thickness',
                'COND': 'Conductivity',
            }

            values = {}
            modified = {}
            for key, f_name in field_defs.items():
                val, was_modified = _get_value(obj_type_u, obj_name_u, f_name)
                values[key] = _to_float(val)
                modified[key] = was_modified

            # 如果关键光学字段读取失败，则跳过该对象修正，避免误改。
            if values['SOLAR_T'] is None or values['SOLAR_RF'] is None or values['SOLAR_RB'] is None:
                continue

            # 单字段取值约束
            for key in ['SOLAR_T', 'SOLAR_RF', 'SOLAR_RB', 'VIS_T', 'VIS_RF', 'VIS_RB', 'IR_T', 'IR_EF', 'IR_EB', 'DIRT']:
                if values[key] is None:
                    continue
                clamped = _clamp(values[key], 0.0, 1.0)
                if clamped != values[key]:
                    _set_value(obj_type_u, obj_name_u, field_defs[key], clamped, f'{field_defs[key]}_clamp_[0,1]')
                    values[key] = clamped

            # 厚度和导热系数必须为正值
            if values['THICKNESS'] is not None and values['THICKNESS'] <= 0:
                new_thickness = 0.001
                _set_value(obj_type_u, obj_name_u, field_defs['THICKNESS'], new_thickness, 'Thickness_must_be_positive')
                values['THICKNESS'] = new_thickness

            if values['COND'] is not None and values['COND'] <= 0:
                new_cond = 0.01
                _set_value(obj_type_u, obj_name_u, field_defs['COND'], new_cond, 'Conductivity_must_be_positive')
                values['COND'] = new_cond

            max_sum = 0.999

            def _enforce_pair_sum(lhs_key, rhs_key, reason):
                lhs = values.get(lhs_key)
                rhs = values.get(rhs_key)
                if lhs is None or rhs is None:
                    return
                if (lhs + rhs) <= max_sum:
                    return

                # 若 lhs 是本次主动改动而 rhs 不是，则优先调 lhs；否则调 rhs。
                if modified.get(lhs_key, False) and (not modified.get(rhs_key, False)):
                    new_lhs = _clamp(max_sum - rhs, 0.0, 1.0)
                    _set_value(obj_type_u, obj_name_u, field_defs[lhs_key], new_lhs, reason)
                    values[lhs_key] = new_lhs
                else:
                    new_rhs = _clamp(max_sum - lhs, 0.0, 1.0)
                    _set_value(obj_type_u, obj_name_u, field_defs[rhs_key], new_rhs, reason)
                    values[rhs_key] = new_rhs

            # Solar 组合约束
            _enforce_pair_sum('SOLAR_T', 'SOLAR_RF', 'enforce Solar_T+Front_Solar_R<=1')
            _enforce_pair_sum('SOLAR_T', 'SOLAR_RB', 'enforce Solar_T+Back_Solar_R<=1')
            # Visible 组合约束（本次故障根因）
            _enforce_pair_sum('VIS_T', 'VIS_RF', 'enforce Visible_T+Front_Visible_R<=1')
            _enforce_pair_sum('VIS_T', 'VIS_RB', 'enforce Visible_T+Back_Visible_R<=1')
            # Infrared 组合约束
            _enforce_pair_sum('IR_T', 'IR_EF', 'enforce IR_T+Front_IR_Emissivity<=1')
            _enforce_pair_sum('IR_T', 'IR_EB', 'enforce IR_T+Back_IR_Emissivity<=1')

        # ========== 针对 ElectricEquipment 的 Fraction 字段总和约束（防止 Sum of Fractions > 1） ==========
        # ElectricEquipment 中常见的 fraction 字段：Fraction_Radiant, Fraction_Latent, Fraction_Lost
        # 这里必须在分支外先初始化，后面的通用 Fraction 约束也会复用它。
        max_sum = 0.999
        building_mode = str(getattr(self, 'current_building_mode', '冷热均衡') or '冷热均衡')
        ee_keys = set()
        for upd in target_updates:
            if str(upd.get('type', '')).upper() == 'ELECTRICEQUIPMENT':
                ee_keys.add((str(upd.get('type', '')).upper(), str(upd.get('name', '')).upper()))

        for obj_type_u, obj_name_u in ee_keys:
            for upd in list(target_updates):
                if str(upd.get('type', '')).upper() != obj_type_u or str(upd.get('name', '')).upper() != obj_name_u:
                    continue
                if self._normalize_field_label(upd.get('field', '')) != 'FRACTIONLOST':
                    continue
                proposed = _to_float(upd.get('value'))
                previous = _to_float(upd.get('old_value'))
                if proposed is None or previous is None:
                    continue
                if building_mode == '供暖主导' and proposed > previous:
                    _set_value(obj_type_u, obj_name_u, 'Fraction_Lost', previous, 'heating_dominant_fraction_lost_only_decrease')
                elif building_mode == '制冷主导' and proposed < previous:
                    _set_value(obj_type_u, obj_name_u, 'Fraction_Lost', previous, 'cooling_dominant_fraction_lost_only_increase')

            # 读取当前值（优先读取计划中的修改值）
            fr_val, fr_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Radiant')
            fl_val, fl_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Latent')
            fo_val, fo_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Lost')

            try:
                fr = _to_float(fr_val) if fr_val is not None else None
                fl = _to_float(fl_val) if fl_val is not None else None
                fo = _to_float(fo_val) if fo_val is not None else None
            except Exception:
                fr = fl = fo = None

            # 若任一字段缺失，则跳过（不可盲目补全）
            if fr is None and fl is None and fo is None:
                continue

            # 缺省为空的字段视为 0
            fr = 0.0 if fr is None else fr
            fl = 0.0 if fl is None else fl
            fo = 0.0 if fo is None else fo

            total = fr + fl + fo
            if total <= max_sum:
                continue

            # 计算未修改与已修改部分
            modified_flags = {
                'Fraction_Radiant': bool(fr_mod),
                'Fraction_Latent': bool(fl_mod),
                'Fraction_Lost': bool(fo_mod),
            }

            values = {
                'Fraction_Radiant': fr,
                'Fraction_Latent': fl,
                'Fraction_Lost': fo,
            }

            unmod_sum = sum(v for k, v in values.items() if not modified_flags.get(k, False))
            mod_keys = [k for k in values.keys() if modified_flags.get(k, False)]

            # 若存在被修改的字段，则优先调节被修改字段；否则对三者按比例缩放
            if mod_keys:
                allowed_for_mod = max(0.0, max_sum - unmod_sum)
                mod_sum = sum(values[k] for k in mod_keys)
                if mod_sum <= 0:
                    # 无法按比例调整时，将第一个被修改字段设置为 allowed_for_mod
                    k0 = mod_keys[0]
                    _set_value(obj_type_u, obj_name_u, k0, allowed_for_mod, 'enforce ElectricEquipment fractions sum<=1')
                else:
                    scale = allowed_for_mod / mod_sum if mod_sum > 0 else 0.0
                    for k in mod_keys:
                        newv = max(0.0, min(1.0, values[k] * scale))
                        _set_value(obj_type_u, obj_name_u, k, newv, 'enforce ElectricEquipment fractions sum<=1')
            else:
                # 全部未被修改：按比例缩放使总和不超过 max_sum
                scale = max_sum / total if total > 0 else 0.0
                for k, v in values.items():
                    newv = max(0.0, min(1.0, v * scale))
                    _set_value(obj_type_u, obj_name_u, k, newv, 'enforce ElectricEquipment fractions sum<=1')

        # ========== 通用 Fraction 总和约束：适用于 GasEquipment、OtherEquipment 等含 Fraction 字段的对象 ==========
        inspected_keys = set()
        # 遍历 base 对象，查找包含 Fraction 字段的实例并校验总和
        for (obj_type_u, obj_name_u), base_obj in base_obj_lookup.items():
            # 跳过已在 ElectricEquipment 中处理的对象
            if (obj_type_u, obj_name_u) in ee_keys:
                continue

            fr_val, fr_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Radiant')
            fl_val, fl_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Latent')
            fo_val, fo_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Lost')

            try:
                fr = _to_float(fr_val) if fr_val is not None else None
                fl = _to_float(fl_val) if fl_val is not None else None
                fo = _to_float(fo_val) if fo_val is not None else None
            except Exception:
                fr = fl = fo = None

            if fr is None and fl is None and fo is None:
                continue

            fr = 0.0 if fr is None else fr
            fl = 0.0 if fl is None else fl
            fo = 0.0 if fo is None else fo

            total = fr + fl + fo
            if total <= max_sum:
                continue

            if (obj_type_u, obj_name_u) in inspected_keys:
                continue
            inspected_keys.add((obj_type_u, obj_name_u))

            modified_flags = {
                'Fraction_Radiant': bool(fr_mod),
                'Fraction_Latent': bool(fl_mod),
                'Fraction_Lost': bool(fo_mod),
            }

            values = {
                'Fraction_Radiant': fr,
                'Fraction_Latent': fl,
                'Fraction_Lost': fo,
            }

            mod_keys = [k for k in values.keys() if modified_flags.get(k, False)]
            unmod_sum = sum(v for k, v in values.items() if not modified_flags.get(k, False))

            if mod_keys:
                allowed_for_mod = max(0.0, max_sum - unmod_sum)
                mod_sum = sum(values[k] for k in mod_keys)
                if mod_sum <= 0:
                    k0 = mod_keys[0]
                    _set_value(obj_type_u, obj_name_u, k0, allowed_for_mod, 'enforce fractions sum<=1 generic')
                else:
                    scale = allowed_for_mod / mod_sum if mod_sum > 0 else 0.0
                    for k in mod_keys:
                        newv = max(0.0, min(1.0, values[k] * scale))
                        _set_value(obj_type_u, obj_name_u, k, newv, 'enforce fractions sum<=1 generic')
            else:
                scale = max_sum / total if total > 0 else 0.0
                for k, v in values.items():
                    newv = max(0.0, min(1.0, v * scale))
                    _set_value(obj_type_u, obj_name_u, k, newv, 'enforce fractions sum<=1 generic')

        # ========== 恢复Material约束：防止CTF收敛失败 ==========
        # 问题：材料的热导系数等参数被过度修改导致CTF不收敛
        # 解决：恢复范围钳制和热扩散率稳定约束，以及基于物理属性的导热系数下限
        
        material_keys = set()
        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            if obj_type_u == 'MATERIAL':
                material_keys.add((obj_type_u, obj_name_u))

        for obj_type_u, obj_name_u in material_keys:
            # ========== 新增：Material 单轮/累计约束（导热系数 & Material:NoMass 热阻） ==========
            try:
                # 基准（第0轮）与当前基准对象（当前IDF）查找
                baseline_mat_val = None
                baseline_obj = baseline_obj_lookup.get((obj_type_u, obj_name_u)) if 'baseline_obj_lookup' in locals() else None
                if baseline_obj is not None:
                    for fn in getattr(baseline_obj, 'fieldnames', []):
                        if str(fn).upper().replace(' ', '') == 'CONDUCTIVITY':
                            try:
                                baseline_mat_val = float(getattr(baseline_obj, fn, None))
                            except Exception:
                                baseline_mat_val = None
                            break

                # 当前 IDF 的当前值（未被本轮计划修改前）
                current_mat_val = None
                base_obj = base_obj_lookup.get((obj_type_u, obj_name_u))
                if base_obj is not None:
                    for fn in getattr(base_obj, 'fieldnames', []):
                        if str(fn).upper().replace(' ', '') == 'CONDUCTIVITY':
                            try:
                                current_mat_val = float(getattr(base_obj, fn, None))
                            except Exception:
                                current_mat_val = None
                            break

                # 若计划中包含对 Conductivity 的修改，则施加单轮最大降幅 <=20% 以及累计降幅 <=40%
                key_cond = (obj_type_u, obj_name_u, 'CONDUCTIVITY')
                if key_cond in updates_by_key:
                    upd = updates_by_key[key_cond]
                    try:
                        new_num = float(upd.get('value'))
                    except Exception:
                        new_num = None

                    if current_mat_val is not None and new_num is not None:
                        # 为避免浮点精度导致的误报，增加相对容差（epsilon）用于比较
                        EPS = 1e-9
                        # 单轮降幅限制：新值 >= 当前值 * 0.8（带容差）
                        min_single = current_mat_val * 0.80
                        if new_num < min_single * (1 - EPS):
                            _set_value(obj_type_u, obj_name_u, upd.get('field'), round(min_single, 8), 'material_cond_single_step_max_20pct')
                            new_num = min_single

                        # 累计降幅限制：相对于第0轮基准不得低于基准 * 0.60（带相同容差）
                        if baseline_mat_val is not None:
                            min_cumulative = baseline_mat_val * 0.60
                            if new_num < min_cumulative * (1 - EPS):
                                _set_value(obj_type_u, obj_name_u, upd.get('field'), round(min_cumulative, 8), 'material_cond_cumulative_min_60pct')
                                # 锁定字段，防止后续轮次继续降低
                                if not hasattr(self, 'field_locks'):
                                    self.field_locks = {}
                                lock_key = f"{obj_type_u}.{obj_name_u}.CONDUCTIVITY"
                                self.field_locks[lock_key] = 'conductivity_cumulative_reduction_exceeded_40%_locked'

                # Material:NoMass 的 Thermal_Resistance 单轮与累计约束（只允许增幅受限）
                if obj_type_u == 'MATERIAL:NOMASS':
                    key_r = (obj_type_u, obj_name_u, 'THERMAL_RESISTANCE')
                    # 获取基准与当前值
                    baseline_r = None
                    current_r = None
                    if baseline_obj is not None:
                        for fn in getattr(baseline_obj, 'fieldnames', []):
                            if str(fn).upper().replace(' ', '') == 'THERMAL_RESISTANCE':
                                try:
                                    baseline_r = float(getattr(baseline_obj, fn, None))
                                except Exception:
                                    baseline_r = None
                                break
                    if base_obj is not None:
                        for fn in getattr(base_obj, 'fieldnames', []):
                            if str(fn).upper().replace(' ', '') == 'THERMAL_RESISTANCE':
                                try:
                                    current_r = float(getattr(base_obj, fn, None))
                                except Exception:
                                    current_r = None
                                break

                    if key_r in updates_by_key:
                        upd_r = updates_by_key[key_r]
                        try:
                            new_r = float(upd_r.get('value'))
                        except Exception:
                            new_r = None

                        if current_r is not None and new_r is not None:
                            # 单轮增幅 ≤20%：新值 <= 当前 * 1.20
                            max_single = current_r * 1.20
                            if new_r > max_single:
                                _set_value(obj_type_u, obj_name_u, upd_r.get('field'), round(max_single, 8), 'nomass_r_single_step_max_20pct')
                                new_r = max_single

                            # 累计增幅 ≤50%：相对于第0轮基准不得超过基准 * 1.50
                            if baseline_r is not None:
                                max_cumulative = baseline_r * 1.50
                                if new_r > max_cumulative:
                                    _set_value(obj_type_u, obj_name_u, upd_r.get('field'), round(max_cumulative, 8), 'nomass_r_cumulative_max_50pct')
                                    # 锁定字段，防止后续轮次继续增大
                                    if not hasattr(self, 'field_locks'):
                                        self.field_locks = {}
                                    lock_key = f"{obj_type_u}.{obj_name_u}.THERMAL_RESISTANCE"
                                    self.field_locks[lock_key] = 'nomass_r_cumulative_increase_exceeded_50%_locked'
            except Exception:
                pass
            # Material参数约束：基于EnergyPlus实际应用范围（非过度限制）
            # 基于全量Case IDF文件的实际参数范围统计
            # 约束范围已验证：Thickness[0.0001,0.2368], Conductivity[0.04,45.28], 
            #                 Density[265,7824], Specific_Heat[410,1460]
            field_ranges = {
                'Thickness': (0.00005, 0.5),        # 实际[0.0001, 0.2368]，预留2倍空间
                'Conductivity': (0.01, 100.0),      # 实际[0.04, 45.28]，预留充足空间
                'Density': (80.0, 10000.0),        # 实际[91, 7824]，完全覆盖
                'Specific_Heat': (200.0, 3000.0),   # 实际[410, 1460]，预留空间
            }

            for field_name, (lo, hi) in field_ranges.items():
                val, was_modified = _get_value(obj_type_u, obj_name_u, field_name)
                if val is None:
                    continue
                
                num_val = _to_float(val)
                if num_val is None:
                    continue
                
                # 仅在明显超出物理范围时才钳制（超过硬上限或为负数）
                if num_val < lo:
                    clamped = lo
                elif num_val > hi:
                    # 仅对非常极端的值进行钳制
                    clamped = hi
                else:
                    clamped = num_val
                
                if abs(clamped - num_val) > 1e-9:
                    _set_value(obj_type_u, obj_name_u, field_name, clamped, 
                              f'{field_name}_out_of_bounds_fix_[{lo},{hi}]')

            # 基于材料物理属性的导热系数下限约束
            # 仅防止过低导致CTF失败，不做过度限制
            k_val, k_mod = _get_value(obj_type_u, obj_name_u, 'Conductivity')
            k_num = _to_float(k_val)
            
            if k_num is not None and k_num > 0:
                # 根据材料名称判断物理属性，设置导热系数最低下限（仅防止CTF失败）
                mat_name_lower = obj_name_u.lower()
                k_min = 0.01  # 全局最低下限：防止导热系数过低到不物理
                
                # 仅针对特定材料设置更高的下限，以防止CTF收敛问题
                if 'gypsum' in mat_name_lower or 'drywall' in mat_name_lower:
                    k_min = 0.06  # 石膏：防止过低导致CTF失败
                elif 'concrete' in mat_name_lower or 'cement' in mat_name_lower:
                    k_min = 0.5   # 混凝土：防止过低导致CTF失败
                elif 'brick' in mat_name_lower or 'masonry' in mat_name_lower:
                    k_min = 0.3   # 砖：防止过低导致CTF失败
                # 仅在确为金属材料时设置极高下限；避免把包含 'steel' 但实际是保温或复合材料误判
                elif (('steel' in mat_name_lower or 'metal' in mat_name_lower)
                      and not any(x in mat_name_lower for x in ['insul', 'insulation', 'foam', 'fiber', 'wool', 'batts', 'glass'])):
                    k_min = 20.0  # 金属：防止过低导致CTF失败
                elif 'wood' in mat_name_lower or 'timber' in mat_name_lower:
                    k_min = 0.06  # 木材：防止过低导致CTF失败
                elif 'fiber' in mat_name_lower or 'wool' in mat_name_lower or 'insul' in mat_name_lower:
                    k_min = 0.02  # 保温：允许更低的导热系数（这是保温材料的特性）
                elif 'foam' in mat_name_lower or 'polystyrene' in mat_name_lower or 'polyurethane' in mat_name_lower:
                    k_min = 0.015 # 泡沫：允许更低的导热系数
                
                # 获取基准（原始）IDF中的导热系数，以便约束只对被LLM过度降低的情况生效
                base_obj = base_obj_lookup.get((obj_type_u, obj_name_u))
                orig_k_val = None
                if base_obj is not None:
                    resolved_name = _find_field_name(base_obj, 'Conductivity')
                    orig_k_val = getattr(base_obj, resolved_name, None)
                orig_k_num = _to_float(orig_k_val)

                # 保护策略：约束用于防止优化过程中把导热系数降得过低，而不是把原本就低的材料强制拉高。
                # - 当原始值 >= k_min：保持原有行为，若当前值低于 k_min 则提升到 k_min。
                # - 当原始值 < k_min：跳过将其拉高到绝对阈值；改为设置相对下限（例如不低于原始值的 50%），以防单轮或累计降幅过大。
                relative_floor = 0.5
                if orig_k_num is not None and orig_k_num < k_min:
                    # 原始值本来就低于阈值：不强制提升到 k_min
                    # 但若优化将其降得过低（低于 orig * relative_floor），则提升到相对下限
                    rel_min = max(orig_k_num * relative_floor, 0.0)
                    if k_num < rel_min:
                        _set_value(obj_type_u, obj_name_u, 'Conductivity', rel_min,
                                  f'conductivity_ctf_convergence_protection_relative_min_{relative_floor}')
                else:
                    # 原始值不存在或原始值 >= k_min：按绝对阈值保护（旧行为）
                    if k_num < k_min:
                        _set_value(obj_type_u, obj_name_u, 'Conductivity', k_min,
                                  f'conductivity_ctf_convergence_protection_k_min_{k_min}')

            # 热扩散率约束（仅防止明显错误，不做过度干预）
            # alpha = k / (rho * cp) 应在合理范围内
            # 仅在非常离谱的值才调整（超过范围2个数量级以上时）
            k_val, k_mod = _get_value(obj_type_u, obj_name_u, 'Conductivity')
            rho_val, _ = _get_value(obj_type_u, obj_name_u, 'Density')
            cp_val, _ = _get_value(obj_type_u, obj_name_u, 'Specific_Heat')

            k_num = _to_float(k_val)
            rho_num = _to_float(rho_val)
            cp_num = _to_float(cp_val)

            if k_num is not None and rho_num is not None and cp_num is not None:
                alpha = k_num / (rho_num * cp_num)
                # 宽松的热扩散率范围：[1e-7, 1e-3]
                # 只在明显错误时（超过范围太多）才调整
                if alpha < 1e-7 or alpha > 1e-3:
                    self.logger.debug(
                        f"    [注意] Material {obj_name_u} 热扩散率 α={alpha:.2e} 超出建议范围 [1e-7, 1e-3]")
                    # 仅当非常离谱时才修正（超过范围3个数量级）
                    if alpha < 1e-9 or alpha > 1e-1:
                        target_alpha = 1e-4  # 使用范围的合理中点
                        target_k = target_alpha * rho_num * cp_num
                        # 钳制到导热系数的允许范围内
                        target_k = _clamp(target_k, 0.01, 100.0)
                        if abs(target_k - k_num) > 1e-6:
                            _set_value(obj_type_u, obj_name_u, 'Conductivity', target_k,
                                      f'thermal_diffusivity_extreme_value_fix_alpha_{alpha:.2e}')

        # ========== 处理 Material:NoMass 约束（防止热阻过度修改） ==========
        # 基于全量Case IDF统计：Thermal_Resistance 实际范围 [0.001, 5.31] m²·K/W
        nomass_keys = set()
        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            if obj_type_u == 'MATERIAL:NOMASS':
                nomass_keys.add((obj_type_u, obj_name_u))

        for obj_type_u, obj_name_u in nomass_keys:
            # Thermal_Resistance 范围约束
            r_val, r_mod = _get_value(obj_type_u, obj_name_u, 'Thermal_Resistance')
            if r_val is not None:
                r_num = _to_float(r_val)
                if r_num is not None:
                    # 防止热阻过低（需要足够的隔热性）或过高（不物理）
                    # 实际范围 [0.001, 5.31]，设置约束范围 [0.0001, 20]
                    r_min, r_max = 0.0001, 20.0
                    if r_num < r_min:
                        _set_value(obj_type_u, obj_name_u, 'Thermal_Resistance', r_min,
                                  f'thermal_resistance_out_of_bounds_minimum')
                    elif r_num > r_max:
                        _set_value(obj_type_u, obj_name_u, 'Thermal_Resistance', r_max,
                                  f'thermal_resistance_out_of_bounds_maximum')

        # ========== 处理 Coil:Heating:Water 与 Coil:Cooling:Water 参数约束 ==========
        coil_heating_water_keys = set()
        coil_cooling_water_keys = set()
        
        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            
            if obj_type_u == 'COIL:HEATING:WATER':
                coil_heating_water_keys.add((obj_type_u, obj_name_u))
            elif obj_type_u == 'COIL:COOLING:WATER':
                coil_cooling_water_keys.add((obj_type_u, obj_name_u))

        # 对所有涉及修改的 Coil:Heating:Water 对象进行约束检查
        for obj_type_u, obj_name_u in coil_heating_water_keys:
            coil_constraints = {
                'Maximum_Water_Flow_Rate': (0.00001, 100.0, '水流量必须在 [0.00001, 100] m³/s'),
                'Rated_Capacity': (0.1, 10000000.0, '额定容量必须在 [0.1, 10M] W'),
                'U-Factor_Times_Area_Value': (0.01, 100000.0, 'UA值必须在 [0.01, 100k] W/K'),
                'Design_Water_Temperature_Difference': (0.1, 50.0, '设计水温差必须在 [0.1, 50] °C'),
            }

            for field_name, (lo, hi, reason) in coil_constraints.items():
                val, was_modified = _get_value(obj_type_u, obj_name_u, field_name)
                if val is None:
                    continue
                
                num_val = _to_float(val)
                if num_val is None:
                    continue
                
                clamped = _clamp(num_val, lo, hi)
                if abs(clamped - num_val) > 1e-9:
                    _set_value(obj_type_u, obj_name_u, field_name, clamped, reason)

            # 温度相关性约束：供暖时入口水温应 > 出口水温（热水冷却过程）
            inlet_t, inlet_modified = _get_value(obj_type_u, obj_name_u, 'Rated_Inlet_Water_Temperature')
            outlet_t, outlet_modified = _get_value(obj_type_u, obj_name_u, 'Rated_Outlet_Water_Temperature')
            
            inlet_num = _to_float(inlet_t)
            outlet_num = _to_float(outlet_t)
            
            if inlet_num is not None and outlet_num is not None:
                if inlet_num <= outlet_num:
                    # 供暖工况中入口应高于出口（热水进入盘管后被冷却）
                    # 若违反此关系，说明LLM可能搞错了方向，优先调低出口温度
                    if outlet_modified:
                        new_outlet = max(0.0, inlet_num - 0.5)
                        _set_value(obj_type_u, obj_name_u, 'Rated_Outlet_Water_Temperature',
                                  new_outlet, 'heating_coil_inlet_outlet_temp_fix')
                    else:
                        new_inlet = min(100.0, outlet_num + 0.5)
                        _set_value(obj_type_u, obj_name_u, 'Rated_Inlet_Water_Temperature',
                                  new_inlet, 'heating_coil_inlet_outlet_temp_fix')

        # 对所有涉及修改的 Coil:Cooling:Water 对象进行约束检查
        for obj_type_u, obj_name_u in coil_cooling_water_keys:
            coil_constraints = {
                'Design_Water_Flow_Rate': (0.00001, 100.0, '设计水流量必须在 [0.00001, 100] m³/s'),
                'Design_Air_Flow_Rate': (0.00001, 500.0, '设计风量必须在 [0.00001, 500] m³/s'),
                'Design_Water_Temperature_Difference': (0.1, 50.0, '设计水温差必须在 [0.1, 50] °C'),
            }

            for field_name, (lo, hi, reason) in coil_constraints.items():
                val, was_modified = _get_value(obj_type_u, obj_name_u, field_name)
                if val is None:
                    continue
                
                num_val = _to_float(val)
                if num_val is None:
                    continue
                
                clamped = _clamp(num_val, lo, hi)
                if abs(clamped - num_val) > 1e-9:
                    _set_value(obj_type_u, obj_name_u, field_name, clamped, reason)

            # 温度相关性约束：制冷时出口水温应 < 入口水温（冷冻水升温过程）
            inlet_t, inlet_modified = _get_value(obj_type_u, obj_name_u, 'Design_Inlet_Water_Temperature')
            outlet_t, outlet_modified = _get_value(obj_type_u, obj_name_u, 'Design_Outlet_Water_Temperature')
            
            inlet_num = _to_float(inlet_t)
            outlet_num = _to_float(outlet_t)
            
            if inlet_num is not None and outlet_num is not None:
                if outlet_num >= inlet_num:
                    # 制冷工况中出口应低于入口（冷冻水吸收热量后升温但仍低于入口）
                    if inlet_modified:
                        new_inlet = max(0.0, outlet_num + 0.5)
                        _set_value(obj_type_u, obj_name_u, 'Design_Inlet_Water_Temperature',
                                  new_inlet, 'cooling_coil_inlet_outlet_temp_fix')
                    else:
                        new_outlet = min(100.0, inlet_num - 0.5)
                        _set_value(obj_type_u, obj_name_u, 'Design_Outlet_Water_Temperature',
                                  new_outlet, 'cooling_coil_inlet_outlet_temp_fix')

        # ========== VAV末端装置参数约束（升级版）==========
        # 新规则要点：
        # - Constant_Minimum_Air_Flow_Fraction 绝对下限：>= 0.30（脆弱区域 >= 0.50）
        # - Rated_Outlet_Air_Temperature 绝对下限：>= 室内设计温度 + 8°C（下限至少 30°C）
        # - 供热能力指数（Supply_capacity_index）联动保护：
        #     Supply_capacity_index = min_flow_frac * (outlet_temp - T_room_design)
        #   若 Supply_capacity_index < 0.30 * baseline_supply_capacity_index 则回滚并锁定本轮修改
        
        vav_reheat_keys = set()
        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            if obj_type_u == 'AIRTERMINAL:SINGLEDUCT:VAV:REHEAT':
                vav_reheat_keys.add((obj_type_u, obj_name_u))

        vav_param_locks = {}

        for obj_type_u, obj_name_u in vav_reheat_keys:
            try:
                # 读取基准（第0轮）最小风量分数与出风温度，用于计算 baseline supply index
                baseline_const_min_flow_frac = None
                baseline_outlet_temp = None
                if (obj_type_u, obj_name_u) in baseline_obj_lookup:
                    baseline_obj = baseline_obj_lookup[(obj_type_u, obj_name_u)]
                    for fn in getattr(baseline_obj, 'fieldnames', []):
                        if str(fn).upper().replace(' ', '') == 'CONSTANTMINIMUMAIRFLOWFRACTION':
                            try:
                                baseline_const_min_flow_frac = float(getattr(baseline_obj, fn, None))
                            except Exception:
                                baseline_const_min_flow_frac = None
                        if str(fn).upper().replace(' ', '') == 'RATEDOUTLETAIRTEMPERATURE':
                            try:
                                baseline_outlet_temp = float(getattr(baseline_obj, fn, None))
                            except Exception:
                                baseline_outlet_temp = None

                # 判定所属 Zone（尝试基于 Reheat_Coil_Name 与 Sizing:Zone 名称关联）
                zone_candidate_name = None
                try:
                    reheat_coil_name, _ = _get_value(obj_type_u, obj_name_u, 'Reheat_Coil_Name')
                    if reheat_coil_name:
                        reheat_coil_str = str(reheat_coil_name).upper()
                        for (otype, oname), base_obj in base_obj_lookup.items():
                            if str(otype).upper() in ('SIZING:ZONE', 'ZONE'):
                                sizing_zone_name = str(oname).upper()
                                if any(part in reheat_coil_str for part in sizing_zone_name.split('_')):
                                    zone_candidate_name = sizing_zone_name
                                    break
                except Exception:
                    zone_candidate_name = None

                # 读取脆弱区域指标（优先使用基准对象）
                is_vulnerable = False
                try:
                    if zone_candidate_name:
                        # 尝试在 baseline_obj_lookup 中找到对应 Zone 对象
                        zobj = None
                        for (otype, oname), base_obj in base_obj_lookup.items():
                            if str(oname).upper() == zone_candidate_name and str(otype).upper() in ('ZONE', 'SIZING:ZONE'):
                                zobj = base_obj
                                break
                        if zobj is not None:
                            # 使用已有辅助函数读取 Watts_per_Floor_Area
                            def _read_base_field(o, fld):
                                fn = _find_field_name(o, fld)
                                return getattr(o, fn, None)

                            warea = _read_base_field(zobj, 'Watts_per_Floor_Area')
                            try:
                                warea_v = _to_float(warea) if warea is not None else None
                            except Exception:
                                warea_v = None

                            # 计算本 Zone 的 PEOPLE 对象数量（基准对象中查找）
                            people_count = 0
                            for (otype2, oname2), base_obj2 in baseline_obj_lookup.items():
                                if str(otype2).upper().startswith('PEOPLE'):
                                    # 试图读取其 Zone_or_ZoneList_Name 字段并匹配
                                    pzone_fn = _find_field_name(base_obj2, 'Zone_or_ZoneList_Name')
                                    try:
                                        pzone = getattr(base_obj2, pzone_fn, '')
                                    except Exception:
                                        pzone = ''
                                    if pzone and str(zone_candidate_name) in str(pzone).upper():
                                        people_count += 1

                            if (warea_v is not None and warea_v < 5.0) or (people_count == 0):
                                is_vulnerable = True
                except Exception:
                    is_vulnerable = False

                # ===== 检查/强制 Constant_Minimum_Air_Flow_Fraction 绝对下限 =====
                const_min_flow_frac_val, const_min_flow_frac_modified = _get_value(
                    obj_type_u, obj_name_u, 'Constant_Minimum_Air_Flow_Fraction'
                )
                const_min_flow_frac_num = _to_float(const_min_flow_frac_val)

                absolute_min_flow_frac = 0.5 if is_vulnerable else 0.3
                if const_min_flow_frac_num is not None and const_min_flow_frac_num < absolute_min_flow_frac:
                    _set_value(obj_type_u, obj_name_u, 'Constant_Minimum_Air_Flow_Fraction',
                              round(absolute_min_flow_frac, 6), 'vav_const_min_flow_frac_absolute_min')
                    self.logger.warning(
                        f"  ⚠️ VAV {obj_name_u}: Constant_Minimum_Air_Flow_Fraction 被强制为绝对下限 {absolute_min_flow_frac:.2f}"
                    )

                # ===== 检查/强制 Rated_Outlet_Air_Temperature 绝对下限 =====
                outlet_air_temp_val, outlet_air_temp_modified = _get_value(
                    obj_type_u, obj_name_u, 'Rated_Outlet_Air_Temperature'
                )
                outlet_air_temp_num = _to_float(outlet_air_temp_val)

                # 尝试获取室内设计温度（退化到 22°C）
                try:
                    room_temp = 22.0
                    # 若能从 Sizing:Zone 找到更接近的室内设计温度，可在此处扩展
                except Exception:
                    room_temp = 22.0

                absolute_min_temp = max(30.0, room_temp + 8.0)
                if outlet_air_temp_num is not None and outlet_air_temp_num < absolute_min_temp:
                    _set_value(obj_type_u, obj_name_u, 'Rated_Outlet_Air_Temperature',
                              absolute_min_temp, 'vav_outlet_temp_absolute_min')
                    self.logger.warning(
                        f"  ⚠️ VAV {obj_name_u}: Rated_Outlet_Air_Temperature 被强制为绝对下限 {absolute_min_temp:.1f}°C"
                    )

                # ===== 供热能力指数联动保护（Supply_capacity_index） =====
                # 计算 baseline_supply_index 和 current_supply_index，并进行 30% 下限保护
                try:
                    baseline_supply_index = None
                    if baseline_const_min_flow_frac is not None and baseline_outlet_temp is not None:
                        baseline_supply_index = baseline_const_min_flow_frac * (baseline_outlet_temp - room_temp)

                    # 读取当前值
                    cur_const_min_flow_frac, _ = _get_value(obj_type_u, obj_name_u, 'Constant_Minimum_Air_Flow_Fraction')
                    cur_outlet_temp, _ = _get_value(obj_type_u, obj_name_u, 'Rated_Outlet_Air_Temperature')
                    cur_const_min_flow_frac_n = _to_float(cur_const_min_flow_frac)
                    cur_outlet_temp_n = _to_float(cur_outlet_temp)

                    if baseline_supply_index is not None and cur_const_min_flow_frac_n is not None and cur_outlet_temp_n is not None:
                        cur_supply_index = cur_const_min_flow_frac_n * (cur_outlet_temp_n - room_temp)
                        # 若 baseline_supply_index 接近零则跳过此保护
                        if baseline_supply_index > 1e-6:
                            if cur_supply_index < 0.30 * baseline_supply_index:
                                # 触发联动保护：回滚本轮修改并锁定这两个参数
                                self.logger.warning(
                                    f"  ⚠️ VAV {obj_name_u}: 供热能力指数过低 ({cur_supply_index:.4f} < 0.30×基准 {baseline_supply_index:.4f})，本轮回滚并锁定参数。"
                                )
                                # 回滚到基准值
                                if baseline_const_min_flow_frac is not None:
                                    _set_value(obj_type_u, obj_name_u, 'Constant_Minimum_Air_Flow_Fraction',
                                              baseline_const_min_flow_frac, 'vav_supply_index_rollback')
                                if baseline_outlet_temp is not None:
                                    _set_value(obj_type_u, obj_name_u, 'Rated_Outlet_Air_Temperature',
                                              baseline_outlet_temp, 'vav_supply_index_rollback')

                                # 在 field_locks 中记录，防止本轮中其他逻辑再次修改
                                if not hasattr(self, 'field_locks'):
                                    self.field_locks = {}
                                self.field_locks[f"{obj_type_u}.{obj_name_u}.CONSTANTMINIMUMAIRFLOWFRACTION"] = \
                                    'vav_supply_index_locked'
                                self.field_locks[f"{obj_type_u}.{obj_name_u}.RATEDOUTLETAIRTEMPERATURE"] = \
                                    'vav_supply_index_locked'
                                # 记录在本次循环的锁定表中
                                vav_param_locks[(obj_type_u, obj_name_u)] = {'supply_index_locked': True}
                except Exception:
                    # 若计算失败，不阻塞主流程
                    pass

            except Exception as ex:
                self.logger.debug(f"  [VAV约束处理异常] {obj_type_u} {obj_name_u}: {ex}")
                continue

        # ========== 处理 Sizing:System 与 Sizing:Zone 供风温度硬边界（防止反优化） ==========
        sizing_system_keys = set()
        sizing_zone_keys = set()

        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            if obj_type_u == 'SIZING:SYSTEM':
                sizing_system_keys.add((obj_type_u, obj_name_u))
            elif obj_type_u == 'SIZING:ZONE':
                sizing_zone_keys.add((obj_type_u, obj_name_u))

        for obj_type_u, obj_name_u in sizing_system_keys:
            c_field = 'Central_Cooling_Design_Supply_Air_Temperature'
            h_field = 'Central_Heating_Design_Supply_Air_Temperature'

            # 记录修改前的值（用于回滚）
            c_val, c_modified = _get_value(obj_type_u, obj_name_u, c_field)
            h_val, h_modified = _get_value(obj_type_u, obj_name_u, h_field)
            c_num = _to_float(c_val)
            h_num = _to_float(h_val)

            if c_num is None or h_num is None:
                continue

            # 绝对边界：Central Cooling <= 14, Central Heating >= 14
            prev_c_val = c_val
            prev_h_val = h_val
            prev_c_num = c_num
            prev_h_num = h_num

            c_initial = self._get_initial_sizing_temperature_baseline(obj_type_u, obj_name_u, c_field)
            h_initial = self._get_initial_sizing_temperature_baseline(obj_type_u, obj_name_u, h_field)

            c_limit = 14.0
            if c_initial is not None:
                c_limit = min(c_limit, c_initial + 2.0)
            h_limit = 14.0
            if h_initial is not None:
                h_limit = max(h_limit, h_initial - 2.0)

            c_target = min(c_num, c_limit)
            h_target = max(h_num, h_limit)

            # 联动边界：Heating >= Cooling + 2；Cooling <= Heating - 2
            if h_target < c_target + 2.0:
                # 优先调整主动修改的一侧，避免不必要改动未修改字段
                if bool(h_modified) and (not bool(c_modified)):
                    h_target = c_target + 2.0
                else:
                    c_target = min(c_target, h_target - 2.0)

            # 如果检测到数据中心场景（含 ITE 设备），禁止升高冷却供风温度（只能降低或等于上一轮值）
            try:
                ite_present_local = any(ot.startswith('ELECTRICEQUIPMENT:ITE') for (ot, _) in base_obj_lookup.keys())
            except Exception:
                ite_present_local = False

            if ite_present_local:
                # 对 Central Cooling 只允许降低
                if c_target is not None and prev_c_num is not None and _to_float(c_target) is not None:
                    if _to_float(c_target) > prev_c_num:
                        c_target = prev_c_num
                        self.logger.info(f"  [数据中心约束] {obj_type_u} ({obj_name_u}) {c_field} 禁止升高，恢复至上一轮值 {prev_c_num}")

            if abs(c_target - c_num) > 1e-9:
                _set_value(
                    obj_type_u,
                    obj_name_u,
                    c_field,
                    c_target,
                    'sizing_system_cooling_hard_bound: cooling<=14 and cooling<=heating-2'
                )
            if abs(h_target - h_num) > 1e-9:
                _set_value(
                    obj_type_u,
                    obj_name_u,
                    h_field,
                    h_target,
                    'sizing_system_heating_hard_bound: heating>=14 and heating>=cooling+2'
                )

            # 应用后检查 CENTRAL_HEATING > CENTRAL_COOLING 且差值 ≥2°C
            c_after_val, _ = _get_value(obj_type_u, obj_name_u, c_field)
            h_after_val, _ = _get_value(obj_type_u, obj_name_u, h_field)
            c_after = _to_float(c_after_val)
            h_after = _to_float(h_after_val)

            if c_after is None or h_after is None:
                continue

            if (h_after <= c_after) or ((h_after - c_after) < 2.0):
                # 回滚到上一轮值并锁定这两个字段，阻止后续修改
                self.logger.warning(f"⚠️ Sizing:System {obj_name_u}: Central heating/cooling 越界或差值不足2°C，回滚至上一轮并锁定字段。")
                if prev_c_val is not None:
                    _set_value(obj_type_u, obj_name_u, c_field, prev_c_val, 'rollback_sizing_system_cooling_on_violation')
                if prev_h_val is not None:
                    _set_value(obj_type_u, obj_name_u, h_field, prev_h_val, 'rollback_sizing_system_heating_on_violation')
                # 锁定字段，避免被后续轮次修改
                try:
                    if not hasattr(self, 'field_locks') or self.field_locks is None:
                        self.field_locks = {}
                    lock_c = f"{obj_type_u}.{obj_name_u}.{c_field.upper()}"
                    lock_h = f"{obj_type_u}.{obj_name_u}.{h_field.upper()}"
                    self.field_locks[lock_c] = 'sizing_h_c_violation_locked'
                    self.field_locks[lock_h] = 'sizing_h_c_violation_locked'
                except Exception:
                    pass

        for obj_type_u, obj_name_u in sizing_zone_keys:
            zc_field = 'Zone_Cooling_Design_Supply_Air_Temperature'
            zh_field = 'Zone_Heating_Design_Supply_Air_Temperature'

            # 记录修改前值以便回滚
            zc_val, _ = _get_value(obj_type_u, obj_name_u, zc_field)
            zh_val, _ = _get_value(obj_type_u, obj_name_u, zh_field)
            zc_num = _to_float(zc_val)
            zh_num = _to_float(zh_val)

            zc_initial = self._get_initial_sizing_temperature_baseline(obj_type_u, obj_name_u, zc_field)
            zh_initial = self._get_initial_sizing_temperature_baseline(obj_type_u, obj_name_u, zh_field)

            # ZONE 级硬边界：Cooling <= 18（室内设计温度-4），Heating >= 30（室内设计温度+8）
            if zc_num is not None:
                prev_zc_num = zc_num
                zc_limit = 18.0
                if zc_initial is not None:
                    zc_limit = min(zc_limit, zc_initial + 2.0)
                zc_target = min(zc_num, zc_limit)
                # 若数据中心场景，禁止升高 Zone Cooling（只允许降低/保持）
                try:
                    ite_present_local = any(ot.startswith('ELECTRICEQUIPMENT:ITE') for (ot, _) in base_obj_lookup.keys())
                except Exception:
                    ite_present_local = False
                if ite_present_local and zc_target is not None and prev_zc_num is not None:
                    if _to_float(zc_target) > prev_zc_num:
                        zc_target = prev_zc_num
                        # 同步锁定，避免被进一步修改
                        try:
                            if not hasattr(self, 'field_locks') or self.field_locks is None:
                                self.field_locks = {}
                            lock_zc = f"{obj_type_u}.{obj_name_u}.{zc_field.upper()}"
                            self.field_locks[lock_zc] = 'data_center_cooling_no_increase_locked'
                        except Exception:
                            pass

                if abs(zc_target - zc_num) > 1e-9:
                    _set_value(
                        obj_type_u,
                        obj_name_u,
                        zc_field,
                        zc_target,
                        'sizing_zone_cooling_hard_bound: cooling<=18'
                    )

            if zh_num is not None:
                zh_limit = 30.0
                if zh_initial is not None:
                    zh_limit = max(zh_limit, zh_initial - 2.0)
                zh_target = max(zh_num, zh_limit)
                if abs(zh_target - zh_num) > 1e-9:
                    _set_value(
                        obj_type_u,
                        obj_name_u,
                        zh_field,
                        zh_target,
                        'sizing_zone_heating_hard_bound: heating>=30'
                    )

        # ========== 处理效率参数约束（防止效率超过 100%）==========
        # 所有包含 "Efficiency" 的字段必须在 [0, 1] 范围内
        for upd in list(target_updates):
            fld_norm = _norm(upd.get('field', ''))
            if 'EFFICIENCY' in fld_norm:
                val = _to_float(upd.get('value'))
                if val is None:
                    continue
                clamped = _clamp(val, 0.0, 1.0)
                if abs(clamped - val) > 1e-6:  # 只在实际修正时记录
                    upd['value'] = clamped
                    old_val = _to_float(upd.get('old_value'))
                    new_num = clamped
                    upd['coefficient'] = (new_num / old_val) if (old_val not in (None, 0.0) and new_num is not None) else None
                    upd['expression'] = f"{upd.get('expression', '')} | auto_constraint: efficiency_clamp_[0,1]".strip()
                    self.logger.info(
                        f"  [约束修正] {str(upd.get('type', '')).upper()} ({upd.get('name', '')}) {upd.get('field', '')}: {val} -> {clamped} (效率参数必须≤1.0)"
                    )

        return target_updates

    def _normalize_field_label(self, text):
        """标准化字段名/注释名，用于精确匹配（避免子串误匹配）。"""
        if text is None:
            return ""
        cleaned = str(text).upper()
        cleaned = re.sub(r"\{[^}]*\}", "", cleaned)
        cleaned = re.sub(r"[^A-Z0-9]", "", cleaned)
        return cleaned

    def _get_object_identifier(self, obj):
        """获取对象实例标识，优先 Name，不存在时回退到常见主键字段。"""
        candidate_attrs = [
            "Name",
            "Zone_or_ZoneList_Name",
            "Zone_Name",
            "Space_Name",
            "AirLoop_Name",
            "Availability_Schedule_Name",
        ]

        for attr in candidate_attrs:
            try:
                val = getattr(obj, attr)
                if val is not None and str(val).strip() != "":
                    return str(val)
            except Exception:
                pass

        return ""
    
    def _check_modification_allowed(self, object_type, field_name):
        """
        检查是否允许修改指定字段（基于关键词规则）。
        
        对于某些字段，需要建议文本中包含特定关键词才能修改。
        例如：ZoneHVAC:IdealLoadsAirSystem的最大/最小供风温度阈值，
        只有建议中明确提到"阈值"时才能修改。
        
        Args:
            object_type: 对象类型（如"ZoneHVAC:IdealLoadsAirSystem"）
            field_name: 字段名（如"Minimum_Cooling_Supply_Air_Temperature"）
        
        Returns:
            bool: True表示允许修改，False表示不允许
        """
        # 标准化对象类型和字段名（不区分大小写）
        obj_type_upper = object_type.upper()
        field_upper = field_name.upper()
        
        # 检查是否有针对此对象类型的规则
        if obj_type_upper not in self.field_keyword_rules:
            return True  # 没有规则限制，允许修改
        
        obj_rules = self.field_keyword_rules[obj_type_upper]
        
        # 检查是否有针对此字段的规则
        matched_rule_keywords = None
        for rule_field, keywords in obj_rules.items():
            if rule_field.upper() == field_upper:
                matched_rule_keywords = keywords
                break
        
        # 没有针对此字段的规则，允许修改
        if matched_rule_keywords is None:
            return True
        
        # 有规则，检查上下文文本中是否包含至少一个必需关键词
        # 优先使用包含LLM建议内容的上下文，避免“建议里有阈值但仍被过滤”
        context_text = self.current_plan_context if self.current_plan_context else self.current_user_request
        context_text_lower = str(context_text).lower()
        for keyword in matched_rule_keywords:
            if str(keyword).lower() in context_text_lower:
                return True  # 找到关键词，允许修改
        
        # 没有找到任何必需关键词，不允许修改
        return False

    def _build_plan_context_text(self, plan):
        """构建字段关键词过滤所需的上下文文本。"""
        parts = [self.current_user_request or ""]
        if isinstance(plan, dict):
            reasoning = plan.get("reasoning", "")
            if reasoning:
                parts.append(str(reasoning))
            modifications = plan.get("modifications", [])
            if modifications:
                parts.append(json.dumps(modifications, ensure_ascii=False))
        return "\n".join([p for p in parts if p])
    
    def _apply_coefficient_to_expr(self, expr, coef):
        """将外部系数应用到表达式"""
        if not isinstance(expr, str):
            return expr

        expr_stripped = expr.strip()

        if re.search(r"\bcoefficient\b", expr_stripped, flags=re.IGNORECASE):
            return re.sub(r"\bcoefficient\b", str(coef), expr_stripped, flags=re.IGNORECASE)

        if re.fullmatch(r"\{?existing_value\}?", expr_stripped, flags=re.IGNORECASE):
            return f"existing_value * {coef}"

        return expr_stripped

    def _evaluate_expression(self, value, old_value):
        """计算单个表达式"""
        if not isinstance(value, str):
            try:
                num = float(value)
                if abs(num - round(num)) < 1e-6:
                    return float(round(num))
                return round(num, 6)
            except (ValueError, TypeError):
                return value
        
        value_lower = value.lower()
        has_expr = any(var in value_lower for var in ['old_value', 'original_value', 'existing_value', 'current_value'])
        
        if not has_expr:
            try:
                num = float(value)
                if abs(num - round(num)) < 1e-6:
                    return float(round(num))
                return round(num, 6)
            except (ValueError, TypeError):
                return value
        
        try:
            if old_value is None or old_value == '' or (isinstance(old_value, str) and old_value.strip() == ''):
                old_val_num = 0.0
            else:
                try:
                    old_val_num = float(old_value)
                except (ValueError, TypeError):
                    self.logger.warning(f"无法将原值 '{old_value}' 转换为数值，使用 0")
                    old_val_num = 0.0
            
            expr = value
            expr = re.sub(r'\{?old_value\}?', str(old_val_num), expr, flags=re.IGNORECASE)
            expr = re.sub(r'\{?original_value\}?', str(old_val_num), expr, flags=re.IGNORECASE)
            expr = re.sub(r'\{?existing_value\}?', str(old_val_num), expr, flags=re.IGNORECASE)
            expr = re.sub(r'\{?current_value\}?', str(old_val_num), expr, flags=re.IGNORECASE)
            
            if any(dangerous in expr.lower() for dangerous in ['import', 'exec', 'eval', '__', 'open', 'os.']):
                self.logger.error(f"表达式包含不安全操作: {expr}")
                return value
            
            safe_globals = {"__builtins__": {}}
            safe_locals = {
                "min": min,
                "max": max,
                "abs": abs,
                "round": round,
                "pow": pow
            }
            result = eval(expr, safe_globals, safe_locals)
            try:
                num = float(result)
            except (ValueError, TypeError):
                return result
            if abs(num - round(num)) < 1e-6:
                return float(round(num))
            return round(num, 6)
        except Exception as e:
            self.logger.error(f"计算表达式 '{value}' 失败: {e}")
            return value

    def _do_modification_work(self, plan, output_idf_path, source_idf_path):
        """执行修改并保存，保留原始IDF格式。
        默认策略：同一对象类型下的同字段修改，应用到全部实例，避免漏改。
        """
        target_updates = []
        skipped_noop_count = 0

        current_workflow_id = getattr(self, 'current_workflow_id', None)
        if current_workflow_id and current_workflow_id in self.workflows:
            # 开始新一轮修改前清空缓存，避免沿用上一轮数据
            self.workflows[current_workflow_id]['last_parameter_detail_lines'] = []
            self.workflows[current_workflow_id]['last_parameter_updates'] = []

        def _values_equivalent(a, b):
            if a is None and b is None:
                return True
            if a is None or b is None:
                return False
            try:
                a_num = float(a)
                b_num = float(b)
                return abs(a_num - b_num) <= max(1e-9, 1e-9 * max(abs(a_num), abs(b_num), 1.0))
            except (ValueError, TypeError):
                return str(a).strip() == str(b).strip()
        
        for mod in plan["modifications"]:
            obj_type_input = mod.get("object_type")
            name_filter = mod.get("name_filter")
            apply_to_all = mod.get("apply_to_all", True)
            fields_to_mod = mod.get("fields", {})
            
            target_obj_type = None
            if obj_type_input in self.base_idf.idfobjects:
                target_obj_type = obj_type_input
            else:
                normalized_input = obj_type_input.lower().replace(":", "").replace("_", "").replace(" ", "")
                for available_type in self.base_idf.idfobjects.keys():
                    norm_avail = available_type.lower().replace(":", "").replace("_", "").replace(" ", "")
                    if norm_avail == normalized_input or (norm_avail.startswith(normalized_input) and len(normalized_input) >= 5):
                        target_obj_type = available_type
                        break
            
            if not target_obj_type:
                self.logger.warning(f"跳过: 找不到对象类型 '{obj_type_input}'")
                continue

            if name_filter and apply_to_all:
                self.logger.info(
                    f"  [批量应用] {target_obj_type} 提供了 name_filter='{name_filter}'，"
                    f"但当前策略为同字段批量修改，将应用到该对象类型全部实例。"
                )

            for obj in self.base_idf.idfobjects[target_obj_type]:
                obj_name = self._get_object_identifier(obj)
                if (not apply_to_all) and name_filter and obj_name != name_filter:
                    continue
                
                for field_input, value_expr in fields_to_mod.items():
                    clean_field = field_input.split('{')[0].strip()
                    valid_attrs = obj.fieldnames
                    target_attr = None
                    method_target = self._get_method_target_field(target_obj_type, obj)

                    # 对有 Method 约束的对象：
                    # - 不再强制覆盖为当前生效字段，允许探索同对象的其他数值字段；
                    # - 若字段无法匹配，才退化到当前生效字段，保持执行稳定性。
                    if self._has_method_mapping(target_obj_type):
                        method_field_name = self._get_method_field_name(target_obj_type)
                        method_value = getattr(obj, method_field_name, None)

                        norm_llm_field = clean_field.lower().replace("_", "").replace(" ", "")

                        # 先尝试按LLM建议字段精确匹配
                        if hasattr(obj, clean_field.replace(" ", "_")):
                            target_attr = clean_field.replace(" ", "_")
                        else:
                            for attr in valid_attrs:
                                if attr.lower().replace("_", "").replace(" ", "") == norm_llm_field:
                                    target_attr = attr
                                    break

                        # 无法匹配LLM字段时，才回退到当前Method生效字段
                        if not target_attr and method_target and method_target in valid_attrs:
                            target_attr = method_target
                            self.logger.info(
                                f"  [Method回退字段] {target_obj_type} ({obj_name}): "
                                f"LLM建议字段 '{clean_field}' 无法匹配，按当前Method('{method_value}')使用 '{target_attr}'"
                            )
                        elif target_attr and method_target and target_attr != method_target:
                            self.logger.info(
                                f"  [Method非生效字段] {target_obj_type} ({obj_name}): "
                                f"当前Method='{method_value}' 生效字段为 '{method_target}'，"
                                f"本次允许探索字段 '{target_attr}'"
                            )
                    else:
                        if hasattr(obj, clean_field.replace(" ", "_")):
                            target_attr = clean_field.replace(" ", "_")
                        else:
                            norm_field = clean_field.lower().replace("_", "").replace(" ", "")
                            for attr in valid_attrs:
                                if attr.lower().replace("_", "").replace(" ", "") == norm_field:
                                    target_attr = attr
                                    break

                    if not target_attr:
                        self.logger.warning(
                            f"  [跳过修改] {target_obj_type} ({obj_name}): "
                            f"无法匹配字段 '{clean_field}'，可用字段数={len(valid_attrs)}"
                        )
                        continue
                    # 读取当前实例的原值（先于可修改字段判断），以做更精确的逐实例判断
                    old_value = getattr(obj, target_attr, None)

                    # 如果知识库已分析出该对象类型的可修改字段集合，且目标字段不在集合中，
                    # 则仅当当前实例也没有可用数值时才跳过（避免因为同类型其他实例缺失字段而误跳过）。
                    try:
                        modifiable = self.knowledge_base._get_modifiable_fields(target_obj_type)
                    except Exception:
                        modifiable = set()

                    if modifiable and (target_attr not in modifiable):
                        if not self._is_numeric_value(old_value):
                            self.logger.info(
                                f"  [跳过修改] {target_obj_type} ({obj_name}): {target_attr} 未被标记为可修改字段，且当前实例无数值，跳过"
                            )
                            continue
                    
                    # 检查是否为EnergyPlus特殊关键字，如果是则跳过修改
                    # 这些关键字代表自动计算、特定行为等，不能被改成0或其他数值
                    if self._is_special_value(old_value):
                        self.logger.info(f"  [跳过修改] {target_obj_type} ({obj_name}): {target_attr} 原值为 '{old_value}'（特殊关键字），跳过")
                        continue

                    # 非数值字符串（如 None、DifferentialDryBulb 等枚举）不进行数值修改
                    if isinstance(old_value, str) and not self._is_numeric_value(old_value):
                        self.logger.info(f"  [跳过修改] {target_obj_type} ({obj_name}): {target_attr} 原值为 '{old_value}'（非数值字符串），跳过")
                        continue
                    
                    final_value = self._evaluate_expression(value_expr, old_value)
                    
                    # 【前置检查】关键参数必须符合基本约束，防止负值等非法参数导致CTF收敛问题
                    if not self._validate_parameter_value(target_obj_type, target_attr, final_value):
                        self.logger.warning(
                            f"  [参数验证失败] {target_obj_type} ({obj_name}): {target_attr}={final_value} "
                            f"不符合有效范围，已跳过修改"
                        )
                        continue
                    
                    # 计算修改系数
                    try:
                        old_num = float(old_value) if old_value else 0.0
                        new_num = float(final_value) if final_value else 0.0
                        if old_num != 0:
                            coefficient = new_num / old_num
                        else:
                            coefficient = None
                    except (ValueError, TypeError):
                        coefficient = None
                    
                    # 检查参数修改的相关性与一致性
                    coherence_warnings = self._check_parameter_coherence(
                        target_obj_type, target_attr, old_value, final_value, coefficient
                    )
                    if coherence_warnings:
                        self.logger.warning(f"  ⚠️  参数相关性警告 ({target_obj_type}.{target_attr}): {coherence_warnings}")
                    
                    target_updates.append({
                        "type": target_obj_type,
                        "name": obj_name,
                        "field": target_attr,
                        "old_value": old_value,
                        "value": final_value,
                        "coefficient": coefficient,
                        "expression": value_expr
                    })

        if not target_updates:
            self.logger.warning("没有产生有效的修改计划，跳过保存")
            return
        
        # ========== 【关键】先执行物理方向强约束，防止关键负荷参数被增大 ==========
        target_updates = self._enforce_no_reverse_energy_updates(target_updates)

        # ========== 再过滤相关参数反向修改 ==========
        target_updates = self._filter_conflicting_parameter_modifications(target_updates)

        # ========== 物理约束修正：防止生成非法IDF（如玻璃参数组合越界） ==========
        target_updates = self._enforce_physical_constraints(target_updates)

        # 约束修正后再次剔除“无实际变化”项，避免它们进入修改摘要与最终汇总
        if target_updates:
            filtered_updates = []
            post_constraint_noop = 0
            for upd in target_updates:
                if _values_equivalent(upd.get('old_value'), upd.get('value')):
                    post_constraint_noop += 1
                    continue
                filtered_updates.append(upd)
            target_updates = filtered_updates
            skipped_noop_count += post_constraint_noop
        
        if not target_updates:
            if skipped_noop_count > 0:
                self.logger.info(f"[无效修改过滤] 本轮共跳过{skipped_noop_count}项原值=目标值的无效修改")
            self.logger.warning("所有修改因参数冲突或无实际变化被过滤，跳过保存")
            return

        if skipped_noop_count > 0:
            self.logger.info(f"[无效修改过滤] 本轮共跳过{skipped_noop_count}项原值=目标值的无效修改")

        parameter_detail_lines = self._format_parameter_detail_lines(target_updates)
        if current_workflow_id and current_workflow_id in self.workflows:
            self.workflows[current_workflow_id]['last_parameter_detail_lines'] = list(parameter_detail_lines)
            self.workflows[current_workflow_id]['last_parameter_updates'] = [
                {
                    'type': upd.get('type'),
                    'name': upd.get('name'),
                    'field': upd.get('field'),
                    'old_value': upd.get('old_value'),
                    'value': upd.get('value'),
                    'coefficient': upd.get('coefficient'),
                    'expression': upd.get('expression'),
                }
                for upd in target_updates
            ]

        # ========== 【修改摘要】先于【计划修改】输出 ==========
        self.logger.info("\n" + "="*100)
        self.logger.info("【修改摘要】汇总 - 快速查看修改概览")
        self.logger.info("="*100)
        
        # 按对象型号和名称分组统计
        updates_by_obj = {}
        for update in target_updates:
            key = f"{update['type']} ({update['name']})"
            if key not in updates_by_obj:
                updates_by_obj[key] = []
            updates_by_obj[key].append(update)
        
        total_modifications = len(target_updates)
        self.logger.info(f"总修改数: {total_modifications}")
        self.logger.info("")

        def _format_change_info(old_value, new_value, coefficient):
            """格式化修改幅度，兼容乘除与加减表达式。"""
            try:
                old_num = float(old_value)
                new_num = float(new_value)
            except (ValueError, TypeError):
                return " [无法计算变化量: 非数值字段]"

            delta = new_num - old_num
            if abs(delta) < 1e-12:
                return " [不变]"

            if old_num != 0:
                ratio = delta / abs(old_num)
                if delta > 0:
                    return f" [增加 {ratio:.2%} ({delta:+.6g})]"
                return f" [降低 {abs(ratio):.2%} ({delta:+.6g})]"

            # old_num == 0 时，百分比无意义，使用绝对增减量展示
            if delta > 0:
                return f" [增加 {delta:+.6g} (基值为0，无法计算百分比)]"
            return f" [降低 {delta:+.6g} (基值为0，无法计算百分比)]"
        
        for obj_key, updates_list in sorted(updates_by_obj.items()):
            self.logger.info(f"▶ {obj_key}")
            for update in updates_list:
                old_val = update.get('old_value', '?')
                new_val = update['value']
                expression = update.get('expression', '')
                coef = update.get('coefficient')
                field = update['field']
                coef_info = _format_change_info(old_val, new_val, coef)
                
                self.logger.info(f"  • 字段: {field}")
                self.logger.info(f"    原值: {old_val} → 新值: {new_val}{coef_info}")
                if expression:
                    self.logger.info(f"    表达式: {expression}")
            self.logger.info("")
        
        self.logger.info("="*100)
        self.logger.info("【计划修改】详情 - 逐一修改具体信息")
        self.logger.info("="*100)
        for update in target_updates:
            obj_type = update['type']
            obj_name = update['name']
            field = update['field']
            old_value = update['old_value']
            new_value = update['value']
            self.logger.info(f"  [计划修改] {obj_type} ({obj_name}): {field}")
            self.logger.info(f"    原值: {old_value} → 新值: {new_value}")
        self.logger.info("="*100)
        self.logger.info("开始执行IDF文本替换...")
        self.logger.info("="*100 + "\n")
        # ========== END 修改摘要和计划修改输出 ==========

        try:
            with open(source_idf_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        except UnicodeDecodeError:
            with open(source_idf_path, 'r', encoding='latin-1') as f:
                lines = f.readlines()

        new_lines = []
        current_obj_type = None
        current_obj_name = None
        in_object = False
        
        updates_map = {}
        for item in target_updates:
            t = item['type'].upper()
            n = item['name'].upper()
            f = item['field'].upper()
            if t not in updates_map:
                updates_map[t] = {}
            if n not in updates_map[t]:
                updates_map[t][n] = {}
            updates_map[t][n][f] = item['value']

        # 记录都有哪些计划修改
        planned_modifications_count = sum(len(v) for u in updates_map.values() for v in u.values())
        self.logger.info(f"\n计划修改总数: {planned_modifications_count}")
        executed_modifications = set()
        locked_skipped = set()

        for line in lines:
            stripped = line.strip()
            
            if not in_object and stripped and not stripped.startswith('!'):
                parts = stripped.split('!')[0].strip().split(',')
                possible_type = parts[0].strip().replace(';', '')
                
                if possible_type.upper() in updates_map:
                    current_obj_type = possible_type.upper()
                    in_object = True
                    current_obj_name = "N/A"
                else:
                    if ',' in stripped or ';' in stripped:
                        in_object = True
                        current_obj_type = "UNKNOWN"
                        current_obj_name = "N/A"

            if in_object:
                if ';' in line.split('!')[0]:
                    in_object = False
                
                # 对象名识别：只识别精确的特定注释，避免子串误匹配
                # 大多数对象的第一个字段是 "!- Name"
                # 但某些对象的第一个字段不同，需要特殊处理
                if "!- Name" in line:
                    val_part = line.split('!')[0].strip()
                    val_part = val_part.replace(',', '').replace(';', '').strip()
                    current_obj_name = val_part.upper()
                elif "!- Zone or ZoneList Name" in line and current_obj_type == "SIZING:ZONE":
                    # Sizing:Zone特殊处理：第一个字段是Zone or ZoneList Name
                    val_part = line.split('!')[0].strip()
                    val_part = val_part.replace(',', '').replace(';', '').strip()
                    current_obj_name = val_part.upper()
                elif "!- AirLoop Name" in line and current_obj_type == "SIZING:SYSTEM":
                    # Sizing:System特殊处理：第一个字段是AirLoop Name
                    val_part = line.split('!')[0].strip()
                    val_part = val_part.replace(',', '').replace(';', '').strip()
                    current_obj_name = val_part.upper()
                elif "!- Plant or Condenser Loop Name" in line and current_obj_type == "SIZING:PLANT":
                    # Sizing:Plant特殊处理：第一个字段是Plant or Condenser Loop Name
                    val_part = line.split('!')[0].strip()
                    val_part = val_part.replace(',', '').replace(';', '').strip()
                    current_obj_name = val_part.upper()
                
                if current_obj_type in updates_map:
                    if '!' in line:
                        comment_part = line.split('!')[1].strip()
                        if comment_part.startswith('- '):
                            field_comment = comment_part[2:].strip().upper()
                        else:
                            field_comment = comment_part.upper()
                        
                        target_fields = updates_map[current_obj_type].get(current_obj_name, {})
                        
                        matched_val = None
                        matched_field_key = None
                        norm_comment = self._normalize_field_label(field_comment)
                        for target_field_key, target_val in target_fields.items():
                            norm_target = self._normalize_field_label(target_field_key)
                            if norm_target == norm_comment:
                                matched_val = target_val
                                matched_field_key = target_field_key
                                break
                        
                        if matched_val is not None:
                            # ITE 场景下硬锁 Lights.Return_Air_Fraction，禁止任何修改
                            if self._is_ite_return_air_fraction_locked(current_obj_type, matched_field_key):
                                self.logger.info(
                                    f"  [跳过修改-ITE锁定] {current_obj_type} ({current_obj_name}): {matched_field_key} - ITE 场景下该字段禁止修改"
                                )
                                new_lines.append(line)
                                continue

                            # 关键词限制检查：某些字段需要建议中包含特定关键词才能修改
                            if not self._check_modification_allowed(current_obj_type, matched_field_key):
                                self.logger.info(
                                    f"  [跳过修改] {current_obj_type} ({current_obj_name}): {matched_field_key} "
                                    f"- 建议中未包含必需的关键词，不允许修改此字段"
                                )
                                new_lines.append(line)
                                continue
                            # 检查字段锁（若字段被锁定则跳过修改）
                            lock_key_full = f"{current_obj_type}.{current_obj_name}.{matched_field_key.upper()}"
                            if lock_key_full in (getattr(self, 'field_locks', {}) or {}):
                                self.logger.info(
                                    f"  [跳过修改-已锁定] {current_obj_type} ({current_obj_name}): {matched_field_key} - 字段已锁定，禁止进一步修改"
                                )
                                new_lines.append(line)
                                # 记录被锁定跳过的计划修改，不计入未找到字段的警告
                                exec_key_locked = f"{current_obj_type}_{current_obj_name}_{matched_field_key}"
                                locked_skipped.add(exec_key_locked)
                                continue
                            
                            idx_bang = line.find('!')
                            if idx_bang == -1:
                                original_content = line
                                comment_full = ''
                            else:
                                original_content = line[:idx_bang]
                                comment_full = line[idx_bang:]

                            m = re.match(r"^(\s*)([-+]?\d*\.?\d+(?:[Ee][-+]?\d+)?)(\s*)([,;].*)$", original_content.rstrip('\r\n'))
                            if m:
                                leading = m.group(1)
                                spaces_after = m.group(3)
                                rest = m.group(4)
                                new_original_content = f"{leading}{matched_val}{spaces_after}{rest}"
                            else:
                                parts = original_content.rstrip('\r\n').split(',', 1)
                                sep = ','
                                if len(parts) == 1:
                                    parts = original_content.rstrip('\r\n').split(';', 1)
                                    sep = ';'
                                if len(parts) == 2:
                                    leading = parts[0][:len(parts[0]) - len(parts[0].lstrip())]
                                    tail = parts[1]
                                    new_original_content = f"{leading}{matched_val}{sep}{tail}"
                                else:
                                    new_original_content = original_content.rstrip('\r\n')

                            new_line = new_original_content + comment_full
                            line = new_line
                            exec_key = f"{current_obj_type}_{current_obj_name}_{matched_field_key}"
                            executed_modifications.add(exec_key)
                            self.logger.info(f"  [文本替换成功] {current_obj_type} ({current_obj_name}): {matched_field_key} -> {matched_val}")

            new_lines.append(line)

        # 检查是否有计划修改没有被执行
        self.logger.info(f"\n已执行修改数: {len(executed_modifications)}")
        # 计算真正未在 IDF 中找到的计划修改（排除被锁定跳过的项）
        effective_unmatched = planned_modifications_count - len(executed_modifications) - len(locked_skipped)
        if effective_unmatched > 0:
            self.logger.warning(f"⚠️ 警告：{effective_unmatched}个计划修改未在IDF中找到对应字段！")
            self.logger.warning("可能原因：")
            self.logger.warning("  1. LLM建议修改的字段在IDF中不存在")
            self.logger.warning("  2. 优化建议中提出的对象不符合当前支持的对象类型")
            self.logger.warning("  3. 字段名大小写或格式不匹配")

        with open(output_idf_path, 'w', encoding='utf-8') as f:
            f.writelines(new_lines)
        self.logger.info(f"算例已保存至: {output_idf_path}")
        
        # ========== 本轮修改统计（仅列出已执行的修改） ==========
        # 构造已执行修改的详细列表并传入打印函数，避免把计划修改直接当作已执行修改列出
        executed_updates = []
        try:
            for u in target_updates:
                key = f"{u.get('type','').upper()}_{u.get('name','').upper()}_{u.get('field','').upper()}"
                if key in executed_modifications:
                    executed_updates.append(u)
        except Exception:
            executed_updates = []

        self._print_modification_statistics(executed_updates)
        
        # ========== 更新字段修改频率统计 ==========
        self._update_field_modification_history(target_updates)

    def _execute_modifications(self, plan, output_idf_path, source_idf_path):
        """执行实际的 IDF 修改"""
        return self._do_modification_work(plan, output_idf_path, source_idf_path)
    
    def update_best_metrics(self, metrics, iteration):
        """更新最优指标"""
        if self.best_metrics is None:
            self.best_metrics = metrics
            self.best_iteration = iteration
            self.logger.info(f"【最优值】第{iteration}轮为新的最优方案")
        else:
            if metrics['total_site_energy_kwh'] < self.best_metrics['total_site_energy_kwh']:
                energy_saved = self.best_metrics['total_site_energy_kwh'] - metrics['total_site_energy_kwh']
                save_pct = (energy_saved / self.best_metrics['total_site_energy_kwh'] * 100)
                
                self.best_metrics = metrics
                self.best_iteration = iteration
                
                self.logger.info(f"【最优值更新】第{iteration}轮为新的最优方案！")
                self.logger.info(f"节能 {energy_saved:.2f} kWh ({save_pct:.1f}%)")
            else:
                energy_diff = metrics['total_site_energy_kwh'] - self.best_metrics['total_site_energy_kwh']
                self.logger.info(f"\n【对比最优值】本轮能耗增加 {energy_diff:.2f} kWh，未超过最优值")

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
    
    def _should_early_stop_workflow(self, workflow_id):
        """判断单条工作流是否应提前停止（达到目标或节能幅度收敛）。"""
        if not self.early_stop_enabled:
            return False, ""

        with self.workflows_lock:
            wf = self.workflows.get(workflow_id, {})
            iteration_history = list(wf.get('iteration_history', []) or [])

        if len(iteration_history) < max(2, int(self.early_stop_min_iterations)):
            return False, ""

        baseline = iteration_history[0].get('metrics', {}) if iteration_history else {}
        latest = iteration_history[-1].get('metrics', {}) if iteration_history else {}

        try:
            baseline_total = float(baseline.get('total_site_energy_kwh', 0) or 0)
            latest_total = float(latest.get('total_site_energy_kwh', 0) or 0)
        except Exception:
            return False, ""

        if baseline_total <= 0:
            return False, ""

        latest_saving_pct = (baseline_total - latest_total) / baseline_total * 100.0
        if bool(getattr(self, 'early_stop_target_enabled', True)):
            if latest_saving_pct >= float(self.early_stop_target_total_saving_pct):
                return True, f"已达到目标节能率 {latest_saving_pct:.2f}% (阈值 {self.early_stop_target_total_saving_pct:.2f}%)"

        saving_series = []
        for item in iteration_history[1:]:
            m = item.get('metrics', {})
            try:
                curr_total = float(m.get('total_site_energy_kwh', 0) or 0)
            except Exception:
                continue
            saving_series.append((baseline_total - curr_total) / baseline_total * 100.0)

        if not bool(getattr(self, 'early_stop_convergence_enabled', True)):
            return False, ""

        patience = max(1, int(self.early_stop_convergence_patience))
        if len(saving_series) < patience + 1:
            return False, ""

        recent = saving_series[-(patience + 1):]
        deltas = [recent[i] - recent[i - 1] for i in range(1, len(recent))]
        abs_deltas = [abs(d) for d in deltas]
        threshold = float(self.early_stop_min_delta_pct)
        if abs_deltas and all(delta <= threshold for delta in abs_deltas):
            return True, f"节能幅度收敛：最近{patience}轮节能率绝对变化均≤{threshold:.2f}个百分点"

        return False, ""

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
                future = executor.submit(
                    self._single_workflow_optimization_loop,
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
                                for l in lines:
                                    self.logger.info(l)
                                if wlogger:
                                    for l in lines:
                                        wlogger.info(l)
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
                                for l in lines:
                                    self.logger.info(l)
                                if wlogger:
                                    for l in lines:
                                        wlogger.info(l)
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
                    self.logger.info(f"【较基准节能汇总】")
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
                    self.logger.warning(f"⚠️ 全局最优方案所在工作流无迭代历史记录")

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
            self.logger.info(f"【Token使用统计】")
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
            self.logger.info(f"【并行优化循环完成】")
            self.logger.info(f"{'='*80}\n")
            
        except Exception as e:
            self.logger.error(f"最终报告汇总异常: {e}", exc_info=True)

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
    
    def _get_default_suggestions(self, iteration):
        """无法获得LLM建议时的默认优化方案"""
        defaults = {
            "clarification_needed": False,
            "reasoning": f"第{iteration}轮使用默认优化方案",
            "confidence": "low",
            "modifications": [
                {
                    "object_type": "Lights",
                    "name_filter": None,
                    "fields": {
                        "Watts_per_Floor_Area": "existing_value * coefficient"
                    }
                }
            ]
        }
        return defaults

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
    #                 
    #                 if isinstance(change_pct, str):
    #                     change_str = f"{baseline} → {optimal}"
    #                     self.logger.info(f"  • {obj_name}")
    #                     self.logger.info(f"    └─ {field}: {change_str}")
    #                 else:
    #                     change_str = f"{baseline:.4f} → {optimal:.4f}"
    #                     pct_str = f"({change_pct:+.2f}%)" if change_pct != 0 else ""
    #                     self.logger.info(f"  • {obj_name}")
    #                     self.logger.info(f"    └─ {field}: {change_str} {pct_str}")
    #         else:
    #             self.logger.info("未检测到参数修改（可能原始文件和优化文件相同）")
    #         
    #         self.logger.info(f"\n{'═'*80}\n")
    #         
    #     except Exception as e:
    #         self.logger.error(f"解析最优方案修改详情时出错: {e}")
    #         import traceback
    #         self.logger.error(traceback.format_exc())
    
    # def _print_final_report(self):
    #     """打印最终优化报告"""
    #     self.logger.info(f"\n{'█'*80}")
    #     self.logger.info(f"优化完成总结报告")
    #     self.logger.info(f"{'█'*80}\n")
        
        # 先打印最优参数修改细节
        #self._extract_and_print_optimal_parameters()
        
        #if not self.iteration_history:
            #self.logger.info("无优化数据")
            #return
        
        #initial_metrics = self.iteration_history[0]['metrics']
        
        #self.logger.info("【各轮能耗对比】\n")
        #self.logger.info(f"{'轮次':<8} {'总建筑能耗':<15} {'EUI':<15} {'冷却能耗':<15} {'供暖能耗':<15} {'状态'}")
        #self.logger.info("-" * 85)
        
        #for item in self.iteration_history:
            #iteration = item['iteration']
            #m = item['metrics']
            
            #if iteration == 1:
                #status = "基准"
            #elif iteration == self.best_iteration:
                #status = "最优 ✓"
            #else:
                #status = ""
            
            #self.logger.info(
                #f"{iteration:<8} {m['total_site_energy_kwh']:<15.2f} "
                #f"{m['eui_kwh_per_m2']:<15.2f} {m['total_cooling_kwh']:<15.2f} "
                #f"{m['total_heating_kwh']:<15.2f} {status}"
            #)
        
        # 计算最优值相比初始值的节能效果
        #if self.best_metrics:
            #total_savings = initial_metrics['total_site_energy_kwh'] - self.best_metrics['total_site_energy_kwh']
            #total_savings_pct = (total_savings / initial_metrics['total_site_energy_kwh'] * 100)
            
            #eui_savings = initial_metrics['eui_kwh_per_m2'] - self.best_metrics['eui_kwh_per_m2']
            #eui_savings_pct = (eui_savings / initial_metrics['eui_kwh_per_m2'] * 100)
            
            #cool_savings = initial_metrics['total_cooling_kwh'] - self.best_metrics['total_cooling_kwh']
            #cool_savings_pct = (cool_savings / initial_metrics['total_cooling_kwh'] * 100) if initial_metrics['total_cooling_kwh'] > 0 else 0
            
            #heat_savings = initial_metrics['total_heating_kwh'] - self.best_metrics['total_heating_kwh']
            #heat_savings_pct = (heat_savings / initial_metrics['total_heating_kwh'] * 100) if initial_metrics['total_heating_kwh'] > 0 else 0
            
            #self.logger.info(f"\n【优化效果】(第{self.best_iteration}轮最优)\n")
            #self.logger.info(f"总建筑能耗节能: {total_savings:.2f} kWh ({total_savings_pct:.1f}%)")
            #self.logger.info(f"单位面积总建筑能耗改善: {eui_savings:.2f} kWh/m² ({eui_savings_pct:.1f}%)")
            #self.logger.info(f"冷却能耗节能: {cool_savings:.2f} kWh ({cool_savings_pct:.1f}%)")
            #self.logger.info(f"供暖能耗节能: {heat_savings:.2f} kWh ({heat_savings_pct:.1f}%)")
            
            #self.logger.info(f"\n【最优参数】\n")
            #self.logger.info(f"最优方案来自: 第{self.best_iteration}轮优化")
            #self.logger.info(f"对应IDF: {self.iteration_history[self.best_iteration-1]['idf_path']}")
        
        # Token使用统计
        #self.logger.info(f"{'='*80}")
        #self.logger.info(f"【Token使用统计】")
        #self.logger.info(f"{'='*80}")
        #self.logger.info(f"LLM调用次数: {self.llm_calls_count}")
        #self.logger.info(f"总计消耗Token: {self.total_tokens_used:,}")
        #self.logger.info(f"  - Input Tokens: {getattr(self, 'total_input_tokens', 0):,}")
        #self.logger.info(f"  - Output Tokens: {getattr(self, 'total_output_tokens', 0):,}")
        #self.logger.info(f"  - Cached Input Tokens: {getattr(self, 'total_cached_input_tokens', 0):,}")

        # 变化曲线可视化
        #try:
            #import matplotlib.pyplot as plt
            #import matplotlib
            #import os
            # 设置中文字体（优先使用 SimHei、Microsoft YaHei）
            # 中英文混合字体，保证“²”等符号和中文都能显示
            #import matplotlib.font_manager as fm
            #font_candidates = ["Microsoft YaHei", "Arial Unicode MS", "DejaVu Sans", "SimHei", "STHeiti", "Arial"]
            #font_path = None
            #for font_name in font_candidates:
                #font_list = fm.findSystemFonts(fontpaths=None, fontext='ttf')
                #for f in font_list:
                    #if font_name.lower() in fm.FontProperties(fname=f).get_name().lower():
                        #font_path = f
                        #break
                #if font_path:
                    #break
            #if font_path:
                #font_prop = fm.FontProperties(fname=font_path)
                #matplotlib.rcParams['font.sans-serif'] = [font_prop.get_name()]
                #matplotlib.rcParams['axes.unicode_minus'] = False
            #else:
                #font_prop = None
                #self.logger.warning("未找到理想的中英文混合字体，可能仍有部分符号无法显示。建议安装 Microsoft YaHei 或 Arial Unicode MS 字体。")
            #plot_dir = "optimization_plot_并行"
            #os.makedirs(plot_dir, exist_ok=True)
            #cooling = [item['metrics']['total_cooling_kwh'] for item in self.iteration_history]
            #heating = [item['metrics']['total_heating_kwh'] for item in self.iteration_history]
            #x = list(range(1, len(cooling)+1))
            #plt.figure(figsize=(8,5))
            #plt.plot(x, cooling, marker='o', label='冷却能耗 (kWh/m²)')
            #plt.plot(x, heating, marker='o', label='供暖能耗 (kWh/m²)')
            #if font_prop:
                #plt.xlabel('优化轮次', fontproperties=font_prop)
                #plt.ylabel('能耗 (kWh/m²)', fontproperties=font_prop)
                #plt.title('供冷/供暖能耗优化变化曲线', fontproperties=font_prop)
                #plt.legend(prop=font_prop)
            #else:
                #plt.xlabel('优化轮次')
                #plt.ylabel('能耗 (kWh/m²)')
                #plt.title('供冷/供暖能耗优化变化曲线')
                #plt.legend()
            #plt.grid(True)
            #from datetime import datetime
            #timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            #plot_path = os.path.join(plot_dir, f'cooling_heating_curve_{timestamp}.png')
            #plt.savefig(plot_path, bbox_inches='tight')
            #plt.close()
            #self.logger.info(f"已保存供冷/供暖能耗变化曲线: {plot_path}")
        #except Exception as e:
            #self.logger.warning(f"保存能耗变化曲线失败: {e}")
        
        # 计算API剩余tokens（假设API总配额，这里需要根据实际情况调整）
        # GPT-5.4的常见配额范围，这里以一个示例值展示
        # 注意：实际配额需要从API账户查询，这里仅作演示
        #try:
            #with open("api_key.txt", 'r') as f:
                #api_key = f.read().strip()
            
            # 这里使用一个假设的总配额值（用户需根据实际情况调整）
            # 不同API key有不同的配额限制，可以从OpenAI dashboard查看
            # 这里假设总配额为 10,000,000 tokens（仅为示例）
            #assumed_total_quota = 10_000_000
            #remaining_tokens = assumed_total_quota - self.total_tokens_used
            
            #self.logger.info(f"估算剩余Token: {remaining_tokens:,} (基于假设总配额 {assumed_total_quota:,})")
            #self.logger.info(f"")
            #self.logger.info(f"⚠️  注意：剩余Token为估算值，实际配额请登录OpenAI账户查看")
            #self.logger.info(f"    不同API key配额不同，上述计算基于假设值 {assumed_total_quota:,} tokens")
        #except Exception as e:
            #self.logger.warning(f"无法读取API key文件: {e}")
        
        #self.logger.info(f"{'='*80}\n")
        
        #self.logger.info(f"\n{'█'*80}\n")
    
    # ========== 未使用方法注释结束 ==========


def _extract_iteration_from_label(call_label):
    """从 simulation call_label 解析迭代轮次。"""
    label = str(call_label or "").strip().lower()
    if label == "initial_baseline":
        return 0
    match = re.search(r"iteration_(\d+)", label)
    if match:
        try:
            return int(match.group(1))
        except Exception:
            return None
    return None


def _safe_pct(numerator, denominator):
    try:
        den = float(denominator or 0.0)
        num = float(numerator or 0.0)
        if den == 0:
            return 0.0
        return num / den * 100.0
    except Exception:
        return 0.0


def _collect_run_export_rows(city, run_tag, optimizer, run_status="success", error_message=""):
    """提取单次运行的导出数据（按工作流）。"""
    rows = {
        'run_summary': [],
        'round_details': [],
        'early_stop': [],
        'object_freq': [],
        'field_freq': [],
        'iteration_object_freq': [],
        'iteration_field_freq': [],
        'run_frequency_combined': [],
    }

    if optimizer is None:
        return rows

    with optimizer.workflows_lock:
        workflows_snapshot = dict(optimizer.workflows)

    for workflow_id, wf in workflows_snapshot.items():
        iteration_history = list(wf.get('iteration_history', []) or [])
        best_metrics = wf.get('best_metrics') or {}
        best_iteration = int(wf.get('best_iteration', 0) or 0)
        workflow_duration = float(wf.get('workflow_total_duration_sec', 0.0) or 0.0)
        llm_duration_total = float(wf.get('llm_total_duration_sec', 0.0) or 0.0)
        sim_duration_total = float(wf.get('sim_total_duration_sec', 0.0) or 0.0)

        baseline_metrics = iteration_history[0].get('metrics', {}) if iteration_history else {}
        baseline_total = float(baseline_metrics.get('total_site_energy_kwh', 0.0) or 0.0)

        best_total = float(best_metrics.get('total_site_energy_kwh', 0.0) or 0.0) if best_metrics else 0.0
        best_saving_pct = _safe_pct(baseline_total - best_total, baseline_total)

        per_round_saving_pct = []
        for item in iteration_history:
            m = item.get('metrics', {})
            current_total = float(m.get('total_site_energy_kwh', 0.0) or 0.0)
            per_round_saving_pct.append(_safe_pct(baseline_total - current_total, baseline_total))
        avg_saving_pct = sum(per_round_saving_pct) / len(per_round_saving_pct) if per_round_saving_pct else 0.0

        llm_records = list(wf.get('llm_call_records', []) or [])
        sim_records = list(wf.get('sim_call_records', []) or [])
        token_records = list(wf.get('llm_token_records', []) or [])

        total_tokens = sum(int(r.get('total_tokens', 0) or 0) for r in token_records)
        input_tokens = sum(int(r.get('input_tokens', 0) or 0) for r in token_records)
        output_tokens = sum(int(r.get('output_tokens', 0) or 0) for r in token_records)
        cached_input_tokens = sum(int(r.get('cached_input_tokens', 0) or 0) for r in token_records)

        avg_round_duration_sec = workflow_duration / len(iteration_history) if iteration_history else 0.0
        early_stop_iteration = len(iteration_history)
        early_stop_reason = ''
        if iteration_history:
            for item in reversed(iteration_history):
                if item.get('is_early_stop_trigger_iteration'):
                    early_stop_iteration = int(item.get('iteration', early_stop_iteration) or early_stop_iteration)
                    early_stop_reason = str(item.get('early_stop_reason', '') or '')
                    break

        rows['run_summary'].append({
            'city': city,
            'run_tag': run_tag,
            'workflow_id': workflow_id,
            'run_status': run_status,
            'error_message': str(error_message or ''),
            'iterations_executed': len(iteration_history),
            'best_iteration': best_iteration,
            'best_saving_pct_total_site': round(best_saving_pct, 4),
            'avg_saving_pct_total_site': round(avg_saving_pct, 4),
            'avg_round_duration_sec': round(avg_round_duration_sec, 4),
            'workflow_total_duration_sec': round(workflow_duration, 4),
            'llm_total_duration_sec': round(llm_duration_total, 4),
            'sim_total_duration_sec': round(sim_duration_total, 4),
            'llm_calls_count': len(llm_records),
            'sim_calls_count': len(sim_records),
            'total_tokens': total_tokens,
            'input_tokens': input_tokens,
            'output_tokens': output_tokens,
            'cached_input_tokens': cached_input_tokens,
        })

        rows['early_stop'].append({
            'city': city,
            'run_tag': run_tag,
            'workflow_id': workflow_id,
            'run_status': run_status,
            'error_message': str(error_message or ''),
            'early_stop_iteration': early_stop_iteration,
            'iterations_executed': len(iteration_history),
            'early_stop_reason': early_stop_reason,
        })

        llm_duration_by_iter = defaultdict(float)
        for rec in llm_records:
            iter_no = rec.get('extra', {}).get('iteration')
            if iter_no is None:
                continue
            try:
                llm_duration_by_iter[int(iter_no)] += float(rec.get('duration_sec', 0.0) or 0.0)
            except Exception:
                continue

        sim_duration_by_iter = defaultdict(float)
        for rec in sim_records:
            iter_no = _extract_iteration_from_label(rec.get('call_label', ''))
            if iter_no is None:
                continue
            sim_duration_by_iter[int(iter_no)] += float(rec.get('duration_sec', 0.0) or 0.0)

        tokens_by_iter = defaultdict(lambda: {'input': 0, 'output': 0, 'cached': 0, 'total': 0, 'calls': 0})
        for rec in token_records:
            iter_no = rec.get('iteration')
            if iter_no is None:
                continue
            try:
                i = int(iter_no)
            except Exception:
                continue
            tokens_by_iter[i]['input'] += int(rec.get('input_tokens', 0) or 0)
            tokens_by_iter[i]['output'] += int(rec.get('output_tokens', 0) or 0)
            tokens_by_iter[i]['cached'] += int(rec.get('cached_input_tokens', 0) or 0)
            tokens_by_iter[i]['total'] += int(rec.get('total_tokens', 0) or 0)
            tokens_by_iter[i]['calls'] += 1

        for item in iteration_history:
            iteration = int(item.get('iteration', 0) or 0)
            metrics = item.get('metrics', {})
            current_total = float(metrics.get('total_site_energy_kwh', 0.0) or 0.0)
            saving_pct_total = _safe_pct(baseline_total - current_total, baseline_total)
            iter_llm_sec = float(llm_duration_by_iter.get(iteration, 0.0) or 0.0)
            iter_sim_sec = float(sim_duration_by_iter.get(iteration, 0.0) or 0.0)
            iter_total_sec = iter_llm_sec + iter_sim_sec
            token_info = tokens_by_iter.get(iteration, {'input': 0, 'output': 0, 'cached': 0, 'total': 0, 'calls': 0})

            rows['round_details'].append({
                'city': city,
                'run_tag': run_tag,
                'workflow_id': workflow_id,
                'run_status': run_status,
                'error_message': str(error_message or ''),
                'iteration': iteration,
                'total_site_energy_kwh': float(metrics.get('total_site_energy_kwh', 0.0) or 0.0),
                'eui_kwh_per_m2': float(metrics.get('eui_kwh_per_m2', 0.0) or 0.0),
                'total_cooling_kwh_per_m2': float(metrics.get('total_cooling_kwh_per_m2', 0.0) or 0.0),
                'total_heating_kwh_per_m2': float(metrics.get('total_heating_kwh_per_m2', 0.0) or 0.0),
                'saving_pct_total_site_vs_baseline': round(saving_pct_total, 4),
                'iteration_llm_duration_sec': round(iter_llm_sec, 4),
                'iteration_sim_duration_sec': round(iter_sim_sec, 4),
                'iteration_total_duration_sec': round(iter_total_sec, 4),
                'iteration_llm_call_count': int(token_info.get('calls', 0) or 0),
                'iteration_input_tokens': int(token_info.get('input', 0) or 0),
                'iteration_output_tokens': int(token_info.get('output', 0) or 0),
                'iteration_cached_input_tokens': int(token_info.get('cached', 0) or 0),
                'iteration_total_tokens': int(token_info.get('total', 0) or 0),
                'is_early_stop_trigger_iteration': bool(item.get('is_early_stop_trigger_iteration', False)),
                'early_stop_reason': str(item.get('early_stop_reason', '') or ''),
            })

        obj_freq = wf.get('suggestion_object_frequency', {}) or {}
        for obj_key, count in sorted(obj_freq.items(), key=lambda x: (-x[1], x[0])):
            rows['object_freq'].append({
                'city': city,
                'run_tag': run_tag,
                'workflow_id': workflow_id,
                'run_status': run_status,
                'error_message': str(error_message or ''),
                'object_type': obj_key,
                'frequency': int(count or 0),
            })

        field_freq = wf.get('suggestion_field_frequency', {}) or {}
        for field_key, count in sorted(field_freq.items(), key=lambda x: (-x[1], x[0])):
            rows['field_freq'].append({
                'city': city,
                'run_tag': run_tag,
                'workflow_id': workflow_id,
                'run_status': run_status,
                'error_message': str(error_message or ''),
                'object_field': field_key,
                'frequency': int(count or 0),
            })

        obj_freq_by_iter = wf.get('suggestion_object_frequency_by_iteration', {}) or {}
        for iter_key, iter_map in sorted(obj_freq_by_iter.items(), key=lambda x: int(x[0]) if str(x[0]).isdigit() else 10**9):
            if not isinstance(iter_map, dict):
                continue
            for obj_key, count in sorted(iter_map.items(), key=lambda x: (-x[1], x[0])):
                rows['iteration_object_freq'].append({
                    'city': city,
                    'run_tag': run_tag,
                    'workflow_id': workflow_id,
                    'run_status': run_status,
                    'error_message': str(error_message or ''),
                    'iteration': int(iter_key) if str(iter_key).isdigit() else iter_key,
                    'object_type': obj_key,
                    'frequency': int(count or 0),
                })

        field_freq_by_iter = wf.get('suggestion_field_frequency_by_iteration', {}) or {}
        for iter_key, iter_map in sorted(field_freq_by_iter.items(), key=lambda x: int(x[0]) if str(x[0]).isdigit() else 10**9):
            if not isinstance(iter_map, dict):
                continue
            for field_key, count in sorted(iter_map.items(), key=lambda x: (-x[1], x[0])):
                rows['iteration_field_freq'].append({
                    'city': city,
                    'run_tag': run_tag,
                    'workflow_id': workflow_id,
                    'run_status': run_status,
                    'error_message': str(error_message or ''),
                    'iteration': int(iter_key) if str(iter_key).isdigit() else iter_key,
                    'object_field': field_key,
                    'frequency': int(count or 0),
                })

        # 单次执行频率合并视图：同一sheet同时包含“按轮次”和“全轮次总和”
        for obj_key, count in sorted(obj_freq.items(), key=lambda x: (-x[1], x[0])):
            rows['run_frequency_combined'].append({
                'city': city,
                'run_tag': run_tag,
                'workflow_id': workflow_id,
                'run_status': run_status,
                'error_message': str(error_message or ''),
                'entity_type': 'object',
                'scope': 'all_iterations',
                'iteration': '',
                'name': obj_key,
                'frequency': int(count or 0),
            })
        for field_key, count in sorted(field_freq.items(), key=lambda x: (-x[1], x[0])):
            rows['run_frequency_combined'].append({
                'city': city,
                'run_tag': run_tag,
                'workflow_id': workflow_id,
                'run_status': run_status,
                'error_message': str(error_message or ''),
                'entity_type': 'field',
                'scope': 'all_iterations',
                'iteration': '',
                'name': field_key,
                'frequency': int(count or 0),
            })
        for iter_key, iter_map in sorted(obj_freq_by_iter.items(), key=lambda x: int(x[0]) if str(x[0]).isdigit() else 10**9):
            if not isinstance(iter_map, dict):
                continue
            for obj_key, count in sorted(iter_map.items(), key=lambda x: (-x[1], x[0])):
                rows['run_frequency_combined'].append({
                    'city': city,
                    'run_tag': run_tag,
                    'workflow_id': workflow_id,
                    'run_status': run_status,
                    'error_message': str(error_message or ''),
                    'entity_type': 'object',
                    'scope': 'by_iteration',
                    'iteration': int(iter_key) if str(iter_key).isdigit() else iter_key,
                    'name': obj_key,
                    'frequency': int(count or 0),
                })
        for iter_key, iter_map in sorted(field_freq_by_iter.items(), key=lambda x: int(x[0]) if str(x[0]).isdigit() else 10**9):
            if not isinstance(iter_map, dict):
                continue
            for field_key, count in sorted(iter_map.items(), key=lambda x: (-x[1], x[0])):
                rows['run_frequency_combined'].append({
                    'city': city,
                    'run_tag': run_tag,
                    'workflow_id': workflow_id,
                    'run_status': run_status,
                    'error_message': str(error_message or ''),
                    'entity_type': 'field',
                    'scope': 'by_iteration',
                    'iteration': int(iter_key) if str(iter_key).isdigit() else iter_key,
                    'name': field_key,
                    'frequency': int(count or 0),
                })

    return rows


def _write_rows_to_sheet(workbook, sheet_name, rows, headers):
    ws = workbook.create_sheet(title=sheet_name)
    ws.append(headers)
    for row in rows:
        ws.append([row.get(col, "") for col in headers])


def _build_run_round_metric_rows(detail_rows):
    """从round_details提取按run/轮次的四指标数据（含第0轮基准）。"""
    rows = []
    carbon_factor = 0.5306
    for row in detail_rows or []:
        eui_value = float(row.get('eui_kwh_per_m2', 0.0) or 0.0)
        rows.append({
            'run_tag': row.get('run_tag', ''),
            'workflow_id': row.get('workflow_id', ''),
            'iteration': row.get('iteration', ''),
            'total_site_energy_kwh': row.get('total_site_energy_kwh', ''),
            'eui_kwh_per_m2': eui_value,
            'eui_kgco2_per_m2': round(eui_value * carbon_factor, 4),
            'total_cooling_kwh_per_m2': row.get('total_cooling_kwh_per_m2', ''),
            'total_heating_kwh_per_m2': row.get('total_heating_kwh_per_m2', ''),
            'run_status': row.get('run_status', ''),
            'error_message': row.get('error_message', ''),
        })

    def _sort_key(item):
        run_tag = str(item.get('run_tag', ''))
        workflow_id = str(item.get('workflow_id', ''))
        try:
            iteration = int(item.get('iteration', 0) or 0)
        except Exception:
            iteration = 0
        return (run_tag, workflow_id, iteration)

    return sorted(rows, key=_sort_key)


def _export_all_cities_run_round_metrics_xlsx(root_output_dir, city_metric_rows_map):
    """导出跨城市汇总xlsx：每个城市一个sheet，内容为run-iteration四指标。"""
    try:
        from openpyxl import Workbook
    except Exception as e:
        raise RuntimeError(f"导出跨城市汇总xlsx失败，缺少openpyxl依赖: {e}")

    wb = Workbook()
    default_sheet = wb.active
    wb.remove(default_sheet)

    headers = [
        'run_tag', 'workflow_id', 'iteration',
        'total_site_energy_kwh', 'eui_kwh_per_m2', 'eui_kgco2_per_m2',
        'total_cooling_kwh_per_m2', 'total_heating_kwh_per_m2',
        'run_status', 'error_message'
    ]

    used_sheet_names = set()
    for city, rows in sorted((city_metric_rows_map or {}).items(), key=lambda x: str(x[0])):
        base_name = str(city or 'city').strip() or 'city'
        sanitized = re.sub(r'[\\/*?:\[\]]', '_', base_name)[:31] or 'city'
        sheet_name = sanitized
        suffix = 1
        while sheet_name in used_sheet_names:
            tail = f"_{suffix}"
            sheet_name = f"{sanitized[:31-len(tail)]}{tail}"
            suffix += 1
        used_sheet_names.add(sheet_name)
        _write_rows_to_sheet(wb, sheet_name, rows, headers)

    output_path = os.path.join(root_output_dir, "各城市_各run各轮四指标汇总.xlsx")
    wb.save(output_path)
    return output_path


def _export_city_xlsx(city_root, city, city_rows):
    """导出城市级xlsx：汇总、轮次明细、早停、对象频率、字段频率。"""
    try:
        from openpyxl import Workbook
    except Exception as e:
        raise RuntimeError(f"导出xlsx失败，缺少openpyxl依赖: {e}")

    summary_rows = city_rows.get('run_summary', [])
    detail_rows = city_rows.get('round_details', [])
    early_rows = city_rows.get('early_stop', [])
    object_rows = city_rows.get('object_freq', [])
    field_rows = city_rows.get('field_freq', [])
    iteration_object_rows = city_rows.get('iteration_object_freq', [])
    iteration_field_rows = city_rows.get('iteration_field_freq', [])
    run_frequency_combined_rows = city_rows.get('run_frequency_combined', [])
    run_round_metric_rows = _build_run_round_metric_rows(detail_rows)

    wb = Workbook()
    default_sheet = wb.active
    wb.remove(default_sheet)

    summary_headers = [
        'city', 'run_tag', 'workflow_id', 'run_status', 'error_message',
        'iterations_executed', 'best_iteration',
        'best_saving_pct_total_site', 'avg_saving_pct_total_site', 'avg_round_duration_sec',
        'workflow_total_duration_sec', 'llm_total_duration_sec', 'sim_total_duration_sec',
        'llm_calls_count', 'sim_calls_count', 'total_tokens', 'input_tokens',
        'output_tokens', 'cached_input_tokens'
    ]
    detail_headers = [
        'city', 'run_tag', 'workflow_id', 'run_status', 'error_message', 'iteration',
        'total_site_energy_kwh', 'eui_kwh_per_m2', 'total_cooling_kwh_per_m2', 'total_heating_kwh_per_m2',
        'saving_pct_total_site_vs_baseline',
        'iteration_llm_duration_sec', 'iteration_sim_duration_sec', 'iteration_total_duration_sec',
        'iteration_llm_call_count', 'iteration_input_tokens', 'iteration_output_tokens',
        'iteration_cached_input_tokens', 'iteration_total_tokens',
        'is_early_stop_trigger_iteration', 'early_stop_reason'
    ]
    early_headers = [
        'city', 'run_tag', 'workflow_id', 'run_status', 'error_message',
        'early_stop_iteration', 'iterations_executed', 'early_stop_reason'
    ]
    object_headers = ['city', 'run_tag', 'workflow_id', 'run_status', 'error_message', 'object_type', 'frequency']
    field_headers = ['city', 'run_tag', 'workflow_id', 'run_status', 'error_message', 'object_field', 'frequency']
    iteration_object_headers = ['city', 'run_tag', 'workflow_id', 'run_status', 'error_message', 'iteration', 'object_type', 'frequency']
    iteration_field_headers = ['city', 'run_tag', 'workflow_id', 'run_status', 'error_message', 'iteration', 'object_field', 'frequency']
    run_frequency_combined_headers = [
        'city', 'run_tag', 'workflow_id', 'run_status', 'error_message',
        'entity_type', 'scope', 'iteration', 'name', 'frequency'
    ]
    run_round_metric_headers = [
        'run_tag', 'workflow_id', 'iteration',
        'total_site_energy_kwh', 'eui_kwh_per_m2', 'eui_kgco2_per_m2',
        'total_cooling_kwh_per_m2', 'total_heating_kwh_per_m2',
        'run_status', 'error_message'
    ]

    _write_rows_to_sheet(wb, 'run_summary', summary_rows, summary_headers)
    _write_rows_to_sheet(wb, 'round_details', detail_rows, detail_headers)
    _write_rows_to_sheet(wb, 'early_stop', early_rows, early_headers)
    _write_rows_to_sheet(wb, 'object_frequency', object_rows, object_headers)
    _write_rows_to_sheet(wb, 'field_frequency', field_rows, field_headers)
    _write_rows_to_sheet(wb, 'iteration_object_frequency', iteration_object_rows, iteration_object_headers)
    _write_rows_to_sheet(wb, 'iteration_field_frequency', iteration_field_rows, iteration_field_headers)
    _write_rows_to_sheet(wb, 'run_frequency_breakdown', run_frequency_combined_rows, run_frequency_combined_headers)
    _write_rows_to_sheet(wb, 'run_round_metrics', run_round_metric_rows, run_round_metric_headers)

    # 城市层聚合统计
    city_agg_rows = []
    if summary_rows:
        best_values = [float(r.get('best_saving_pct_total_site', 0.0) or 0.0) for r in summary_rows]
        avg_values = [float(r.get('avg_saving_pct_total_site', 0.0) or 0.0) for r in summary_rows]
        avg_time_values = [float(r.get('avg_round_duration_sec', 0.0) or 0.0) for r in summary_rows]
        token_values = [int(r.get('total_tokens', 0) or 0) for r in summary_rows]
        city_agg_rows.append({
            'city': city,
            'run_workflow_count': len(summary_rows),
            'best_saving_pct_max': round(max(best_values), 4) if best_values else 0.0,
            'best_saving_pct_mean': round(sum(best_values) / len(best_values), 4) if best_values else 0.0,
            'avg_saving_pct_mean': round(sum(avg_values) / len(avg_values), 4) if avg_values else 0.0,
            'avg_round_duration_sec_mean': round(sum(avg_time_values) / len(avg_time_values), 4) if avg_time_values else 0.0,
            'tokens_total': sum(token_values),
            'tokens_mean_per_run_workflow': round(sum(token_values) / len(token_values), 2) if token_values else 0.0,
        })
    city_agg_headers = [
        'city', 'run_workflow_count', 'best_saving_pct_max', 'best_saving_pct_mean',
        'avg_saving_pct_mean', 'avg_round_duration_sec_mean', 'tokens_total', 'tokens_mean_per_run_workflow'
    ]
    _write_rows_to_sheet(wb, 'city_aggregate', city_agg_rows, city_agg_headers)

    # 10次执行（城市内所有run）频率汇总：对象与字段分别统计
    city_freq_counter = defaultdict(int)
    for row in object_rows:
        key = f"object||{row.get('object_type', '')}"
        city_freq_counter[key] += int(row.get('frequency', 0) or 0)
    for row in field_rows:
        key = f"field||{row.get('object_field', '')}"
        city_freq_counter[key] += int(row.get('frequency', 0) or 0)

    city_freq_rows = []
    for combined_key, freq in sorted(city_freq_counter.items(), key=lambda x: (-x[1], x[0])):
        entity_type, name = combined_key.split('||', 1)
        city_freq_rows.append({
            'city': city,
            'entity_type': entity_type,
            'name': name,
            'total_frequency': int(freq or 0),
        })

    city_freq_headers = ['city', 'entity_type', 'name', 'total_frequency']
    _write_rows_to_sheet(wb, 'city_10runs_frequency', city_freq_rows, city_freq_headers)

    output_path = os.path.join(city_root, f"{city}_统计汇总.xlsx")
    wb.save(output_path)
    return output_path


if __name__ == "__main__":
    # 配置文件路径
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
                    optimizer = EnergyPlusOptimizer(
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
