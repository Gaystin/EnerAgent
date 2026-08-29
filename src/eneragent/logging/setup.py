from __future__ import annotations

import logging
import os
import re
import sys
from datetime import datetime


class LoggingSetup:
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
