from __future__ import annotations

import re


class IDDParser:
    def _parse_idd(self):
        """
        解析 IDD 文件，提取对象类型和字段元数据
        """
        try:
            with open(self.idd_path, 'r', encoding='utf-8') as f:
                content = f.read()
        except UnicodeDecodeError:
            with open(self.idd_path, 'r', encoding='latin-1') as f:
                content = f.read()
        
        # 按对象分割（以 \n 开头且不是注释的行为新对象）
        current_object = None
        current_fields = []
        current_desc = ""
        
        lines = content.split('\n')
        for line in lines:
            stripped = line.strip()
            
            # 跳过空行和注释行（以!开头的完整行）
            if not stripped or (stripped.startswith('!') and '\\' not in stripped):
                continue
            
            # 检测新对象（以大写字母或数字开头，包含冒号或逗号）
            if not line.startswith((' ', '\t')) and (',' in stripped or ';' in stripped):
                # 保存之前的对象
                if current_object:
                    self.objects_metadata[current_object] = {
                        'fields': current_fields,
                        'description': current_desc
                    }
                
                # 解析新对象名
                obj_match = re.match(r'^([A-Za-z0-9:_-]+)', stripped)
                if obj_match:
                    current_object = obj_match.group(1).rstrip(',;')
                    current_fields = []
                    current_desc = ""
            
            # 提取字段（以 \\field 或 A/N 开头）
            elif current_object:
                # 字段定义通常是 \field Name 或 A1, \field Name
                if '\\field' in line:
                    field_match = re.search(r'\\field\s+([^\n!]+)', line)
                    if field_match:
                        field_name = field_match.group(1).strip()
                        # 标准化字段名（用下划线替换空格）
                        field_name = field_name.replace(' ', '_')
                        current_fields.append(field_name)
                
                # 提取对象描述
                if '\\memo' in line and not current_desc:
                    desc_match = re.search(r'\\memo\s+([^\n]+)', line)
                    if desc_match:
                        current_desc = desc_match.group(1).strip()
        
        # 保存最后一个对象
        if current_object:
            self.objects_metadata[current_object] = {
                'fields': current_fields,
                'description': current_desc
            }
        
        print(f"[OK] 知识库已加载: {len(self.objects_metadata)} 个对象类型")
