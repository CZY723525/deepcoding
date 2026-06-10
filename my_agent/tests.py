"""DeepCoding AI 助手 - 单元测试"""
import pytest
import os
import sys
import tempfile
from unittest.mock import Mock, patch, MagicMock

# 添加项目路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from web_app import (
    app,
    tool_cache,
    call_tool_with_cache,
    read_document,
    create_code_file,
    estimate_tokens,
    estimate_tokens_before_call,
    get_weather,
    calculate,
    search_info
)


class TestToolCache:
    """测试工具调用缓存机制"""

    def test_cache_get_key(self):
        """测试缓存key生成"""
        key1 = tool_cache.get_key("test_tool", {"a": 1, "b": 2})
        key2 = tool_cache.get_key("test_tool", {"b": 2, "a": 1})  # 不同顺序相同内容
        key3 = tool_cache.get_key("test_tool", {"a": 1, "b": 3})  # 不同内容
        
        assert key1 == key2  # 相同参数应该生成相同key
        assert key1 != key3  # 不同参数应该生成不同key
        assert len(key1) == 32  # MD5 长度

    def test_cache_set_and_get(self):
        """测试缓存设置和获取"""
        tool_cache.set("test_tool", {"param": "value"}, "result")
        result = tool_cache.get("test_tool", {"param": "value"})
        
        assert result == "result"

    def test_cache_expiration(self):
        """测试缓存过期"""
        import time
        cache = tool_cache.__class__(ttl=1)  # 1秒过期
        cache.set("test", {"a": 1}, "value")
        
        result = cache.get("test", {"a": 1})
        assert result == "value"
        
        time.sleep(1.1)  # 等待过期
        result = cache.get("test", {"a": 1})
        assert result is None


class TestToolCalling:
    """测试工具调用循环逻辑"""

    def test_call_tool_with_cache(self):
        """测试带缓存的工具调用"""
        # 测试calculate工具
        result = call_tool_with_cache("calculate", {"expression": "2+2"})
        assert "4" in result or result == "4"

    def test_weather_tool(self):
        """测试天气查询工具"""
        with patch('web_app.requests.get') as mock_get:
            mock_response = Mock()
            mock_response.text = "Beijing: 25°C"
            mock_get.return_value = mock_response
            
            result = get_weather(city="Beijing")
            assert "Beijing" in result

    def test_calculate_tool(self):
        """测试数学计算工具"""
        result = calculate(expression="2 * (3 + 4)")
        assert result == "14"

    def test_create_code_file(self):
        """测试创建代码文件工具"""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = create_code_file("test.py", "print('hello')", directory=tmpdir)
            assert "创建成功" in result
            assert os.path.exists(os.path.join(tmpdir, "test.py"))


class TestDocumentParsing:
    """测试各格式文档解析"""

    def test_read_document_pdf(self):
        """测试PDF文档解析"""
        # 创建临时PDF文件
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            # 写入最小有效PDF内容
            f.write(b"%PDF-1.4\n1 0 obj\n<<>>\nstream\nendstream\nendobj\nxref\n0 1\n0000000000 65535 f \ntrailer\n<< /Size 1 >>\nstartxref\n0\n%%EOF")
            temp_path = f.name
        
        try:
            result = read_document(temp_path)
            assert "PDF" in result
        finally:
            os.unlink(temp_path)

    def test_read_document_txt(self):
        """测试文本文件解析"""
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
            f.write("Hello World\n测试内容".encode('utf-8'))
            temp_path = f.name
        
        try:
            result = read_document(temp_path)
            assert "Hello World" in result
        finally:
            os.unlink(temp_path)

    def test_read_document_docx(self):
        """测试Word文档解析"""
        try:
            from docx import Document
            with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as f:
                temp_path = f.name
            
            doc = Document()
            doc.add_paragraph("测试Word文档内容")
            doc.save(temp_path)
            
            result = read_document(temp_path)
            assert "测试Word文档内容" in result
        except ImportError:
            pytest.skip("python-docx not installed")
        finally:
            if 'temp_path' in locals():
                os.unlink(temp_path)


class TestTokenEstimation:
    """测试Token估算功能"""

    def test_estimate_tokens_empty(self):
        """测试空文本token估算"""
        assert estimate_tokens("") == 0

    def test_estimate_tokens_simple(self):
        """测试简单文本token估算"""
        tokens = estimate_tokens("Hello World")
        assert tokens > 0

    def test_estimate_tokens_chinese(self):
        """测试中文文本token估算"""
        tokens = estimate_tokens("你好世界")
        assert tokens > 0

    def test_estimate_tokens_before_call(self):
        """测试调用前token估算"""
        messages = [{"role": "user", "content": "Hello"}]
        tokens = estimate_tokens_before_call(messages)
        assert tokens > 0


class TestFlaskApp:
    """测试Flask应用"""

    def setup_method(self):
        """设置测试环境"""
        app.config['TESTING'] = True
        self.client = app.test_client()

    def test_chat_api_empty_message(self):
        """测试空消息返回错误"""
        response = self.client.post('/api/chat', json={"sid": "test", "msg": ""})
        data = response.get_json()
        assert not data['ok']
        assert "不能为空" in data['err']

    def test_upload_api_no_file(self):
        """测试无文件上传"""
        response = self.client.post('/api/upload')
        data = response.get_json()
        assert not data['ok']


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
