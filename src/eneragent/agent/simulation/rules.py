from __future__ import annotations

import re

SIMULATION_TIMEOUT_SECONDS = 600
RESULT_COPY_ATTEMPTS = 8
TEMP_DIRECTORY_CLEANUP_ATTEMPTS = 5


class SimulationRules:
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
