"""
增量 JSON 事件解析器

从流式 API 响应中逐步检测完整的叙事事件对象。
用于流式渲染：一旦 national_events 或 family_events 中的
某个事件对象 {...} 完整闭合，立即提取并推送给前端。

设计原则：
- 不依赖完整 JSON，仅通过括号匹配检测完整对象
- 容错：解析失败静默跳过，不影响最终的完整 JSON 组装
- 轻量：纯字符串操作，无外部依赖
"""

import json
import re


class StreamingEventParser:
    """
    流式 JSON 事件解析器。
    
    用法：
        parser = StreamingEventParser()
        for chunk in api_stream:
            events = parser.feed(chunk)
            for field, event_data in events:
                # field: "national_events" | "family_events"
                # event_data: dict (解析后的事件对象)
                push_to_frontend(field, event_data)
        
        full_text = parser.get_full_text()
        full_json = json.loads(full_text)
    """
    
    # 我们感兴趣的、要逐条推送的字段
    STREAMABLE_FIELDS = {"national_events", "family_events"}
    
    def __init__(self):
        self._full_text = ""        # 完整响应文本
        
        # 状态机
        self._current_field = None  # 当前所在的 JSON 字段名
        self._in_array = False      # 是否在目标数组内
        self._obj_buffer = ""       # 当前事件对象的文本缓冲
        self._brace_depth = 0       # 当前对象的花括号深度
        self._in_string = False     # 是否在 JSON 字符串内
        self._escape_next = False   # 下一个字符是否被转义
        self._bracket_depth = 0     # 方括号深度（用于检测数组结束）
        
        # 扫描位置
        self._scan_pos = 0         # 已扫描到的全文位置
        
        # 已提取的事件数
        self._event_count = 0
    
    def feed(self, chunk: str) -> list[tuple[str, dict]]:
        """
        输入一个文本块，返回本次检测到的完整事件列表。
        
        返回: [(field_name, event_dict), ...]
        """
        self._full_text += chunk
        
        events = []
        text = self._full_text
        
        while self._scan_pos < len(text):
            ch = text[self._scan_pos]
            
            # 处理字符串内的转义
            if self._escape_next:
                self._escape_next = False
                if self._in_array and self._brace_depth > 0:
                    self._obj_buffer += ch
                self._scan_pos += 1
                continue
            
            if ch == '\\' and self._in_string:
                self._escape_next = True
                if self._in_array and self._brace_depth > 0:
                    self._obj_buffer += ch
                self._scan_pos += 1
                continue
            
            if ch == '"' and not self._escape_next:
                self._in_string = not self._in_string
            
            # 在字符串内部，不做结构解析
            if self._in_string:
                if self._in_array and self._brace_depth > 0:
                    self._obj_buffer += ch
                self._scan_pos += 1
                continue
            
            # ── 非字符串区域的结构解析 ──
            
            if not self._in_array:
                # 检测是否进入了感兴趣的数组字段
                # 当遇到 [ 时，回溯检查前面是否有目标字段名
                if ch == '[':
                    # 向前查找最近的字段名
                    preceding = text[max(0, self._scan_pos - 50):self._scan_pos]
                    for field_name in self.STREAMABLE_FIELDS:
                        pattern = f'"{field_name}"'
                        if pattern in preceding:
                            # 确认冒号在字段名和 [ 之间
                            after_field = preceding[preceding.rfind(pattern) + len(pattern):]
                            if ':' in after_field:
                                self._current_field = field_name
                                self._in_array = True
                                self._bracket_depth = 1
                                break
                
                self._scan_pos += 1
                continue
            
            # ── 在目标数组内 ──
            
            if ch == '[':
                self._bracket_depth += 1
                if self._brace_depth > 0:
                    self._obj_buffer += ch
            
            elif ch == ']':
                self._bracket_depth -= 1
                if self._brace_depth > 0:
                    self._obj_buffer += ch
                elif self._bracket_depth == 0:
                    # 数组结束
                    self._in_array = False
                    self._current_field = None
                    self._obj_buffer = ""
            
            elif ch == '{':
                self._brace_depth += 1
                self._obj_buffer += ch
            
            elif ch == '}':
                self._brace_depth -= 1
                self._obj_buffer += ch
                
                if self._brace_depth == 0:
                    # 事件对象闭合！尝试解析
                    evt = self._try_parse_event(self._obj_buffer)
                    if evt is not None:
                        events.append((self._current_field, evt))
                        self._event_count += 1
                    self._obj_buffer = ""
            
            elif self._brace_depth > 0:
                self._obj_buffer += ch
            
            self._scan_pos += 1
        
        return events
    
    def _try_parse_event(self, text: str) -> dict | None:
        """尝试将文本解析为 JSON 对象"""
        text = text.strip()
        if not text:
            return None
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        
        # 尝试基本修复：尾部逗号
        cleaned = re.sub(r',\s*}', '}', text)
        try:
            obj = json.loads(cleaned)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        
        return None
    
    def get_full_text(self) -> str:
        """获取完整的响应文本（用于最终的完整 JSON 解析）"""
        return self._full_text
    
    @property
    def event_count(self) -> int:
        return self._event_count
