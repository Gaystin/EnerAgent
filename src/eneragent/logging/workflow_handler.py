from __future__ import annotations

import logging
import os
import threading
from datetime import datetime


class WorkflowLogHandler:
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
