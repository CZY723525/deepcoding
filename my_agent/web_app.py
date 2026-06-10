from flask import Flask, request, jsonify, redirect, session, render_template
import json
import os
import re
import time
import traceback
import requests
import base64
import hashlib
from functools import lru_cache
from threading import Lock
from io import BytesIO
from datetime import datetime, timedelta

# ========== 工具调用缓存机制 ==========
class ToolCache:
    def __init__(self, ttl=300):
        self.cache = {}
        self.ttl = ttl
    
    def get_key(self, tool_name, params):
        """生成缓存key"""
        params_str = json.dumps(params, sort_keys=True) if isinstance(params, dict) else str(params)
        return hashlib.md5(f"{tool_name}{params_str}".encode()).hexdigest()
    
    def get(self, tool_name, params):
        """获取缓存"""
        key = self.get_key(tool_name, params)
        if key in self.cache:
            entry = self.cache[key]
            if datetime.now() < entry['expire_time']:
                return entry['data']
            else:
                del self.cache[key]
        return None
    
    def set(self, tool_name, params, data):
        """设置缓存"""
        key = self.get_key(tool_name, params)
        self.cache[key] = {
            'data': data,
            'expire_time': datetime.now() + timedelta(seconds=self.ttl)
        }
    
    def clear(self):
        """清空缓存"""
        self.cache = {}
    
    def size(self):
        """获取缓存大小"""
        return len(self.cache)

# 全局缓存实例
tool_cache = ToolCache(ttl=300)  # 5分钟缓存

# ========== Token 监控优化 ==========
def estimate_tokens(messages):
    """估算消息的token数量"""
    total = 0
    for msg in messages:
        content = msg.get('content', '')
        # 粗略估算：1 token ≈ 4 字符
        total += len(content) // 4
        total += 4  # 每条消息的基础开销
    return total

def estimate_tokens_before_call(messages):
    """调用前预估token消耗"""
    # 计算历史消息token
    history_tokens = estimate_tokens(messages)
    # 预估响应token（保守估计）
    response_tokens = 1024
    # 工具调用开销
    tool_tokens = 256
    return history_tokens + response_tokens + tool_tokens

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET", "deepcoding_secret_key_change_me")

# ========== 日志系统 ==========
import logging
from logging.handlers import RotatingFileHandler

# 创建日志目录
LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
os.makedirs(LOG_DIR, exist_ok=True)

# 配置日志格式
log_format = logging.Formatter('%(asctime)s - %(levelname)s - %(module)s:%(lineno)d - %(message)s')

# 控制台日志
console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(log_format)

# 文件日志（自动轮换，保留最近5个日志文件，每个最大10MB）
file_handler = RotatingFileHandler(
    os.path.join(LOG_DIR, 'app.log'),
    maxBytes=10*1024*1024,  # 10MB
    backupCount=5,
    encoding='utf-8'
)
file_handler.setLevel(logging.DEBUG)
file_handler.setFormatter(log_format)

# 配置根日志记录器
logging.basicConfig(
    level=logging.DEBUG,
    handlers=[console_handler, file_handler]
)

logger = logging.getLogger(__name__)

# ========== API 限流 ==========
try:
    from flask_limiter import Limiter
    from flask_limiter.util import get_remote_address
    
    limiter = Limiter(
        get_remote_address,
        app=app,
        default_limits=["200 per minute", "5 per second"],
        storage_uri="memory://"
    )
    logger.info("API 限流已启用")
except ImportError:
    limiter = None
    logger.warning("flask-limiter 未安装，API限流功能已禁用")

# 条件限流装饰器
def limit_if_enabled(*args, **kwargs):
    def decorator(func):
        if limiter:
            return limiter.limit(*args, **kwargs)(func)
        return func
    return decorator

API_KEY = os.environ.get("DEEPSEEK_API_KEY") or "sk-f78578036542435aa14acc4b2729f669"
API_URL = "https://api.deepseek.com/v1/chat/completions"
MODEL = "deepseek-chat"
REQUEST_TIMEOUT = 60
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY") or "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"
UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

# ========== 历史记录存储 ==========
HISTORY_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat_history")
os.makedirs(HISTORY_DIR, exist_ok=True)

MAX_CONVERSATIONS = 100
MAX_HISTORY = 50
MAX_TOKENS = 16000
conversations = {}
conv_lock = Lock()


# ========== 上下文进度追踪 ==========
def estimate_tokens(text):
    """估算 token 数量（中文约 1.5 字/token，英文约 4 字符/token）"""
    if not text:
        return 0
    chinese_chars = len(re.findall(r'[\u4e00-\u9fff]', text))
    other_chars = len(text) - chinese_chars
    return int(chinese_chars * 1.5 + other_chars / 4)


def get_context_status(sid):
    """获取当前对话的上下文状态"""
    with conv_lock:
        if sid not in conversations:
            return {
                "exists": False,
                "msg_count": 0,
                "tokens_used": 0,
                "tokens_max": MAX_TOKENS,
                "usage_percent": 0,
                "remaining": MAX_TOKENS
            }
        conv = conversations[sid]
        msgs = conv["messages"]
        total_tokens = sum(estimate_tokens(m.get("content", "")) for m in msgs if m.get("content"))
        user_msgs = len([m for m in msgs if m.get("role") == "user"])
        bot_msgs = len([m for m in msgs if m.get("role") == "assistant"])
        usage = round(total_tokens / MAX_TOKENS * 100, 1)

        return {
            "exists": True,
            "title": conv.get("title", "新对话"),
            "msg_count": len(msgs) - 1,
            "user_msgs": user_msgs,
            "bot_msgs": bot_msgs,
            "tokens_used": total_tokens,
            "tokens_max": MAX_TOKENS,
            "usage_percent": min(usage, 100),
            "remaining": max(0, MAX_TOKENS - total_tokens),
            "status": "正常" if usage < 70 else "接近上限" if usage < 90 else "即将截断"
        }


# ========== 搜索 ==========
def web_search(query):
    try:
        from tavily import TavilyClient
        client = TavilyClient(api_key=TAVILY_API_KEY)
        response = client.search(query=query, max_results=4, search_depth="basic", include_answer=True)
        answer = response.get("answer", "")
        results = response.get("results", [])
        if not results:
            return "没有找到相关结果"
        output = []
        if answer:
            output.append("摘要: " + answer)
        for i, r in enumerate(results[:4], 1):
            output.append(str(i) + ". " + r.get("title", "") + "\n   " + r.get("content", "").replace("\n", " ")[:300] + "\n   来源: " + r.get("url", ""))
        return "\n\n".join(output)
    except Exception as e:
        return "搜索失败: " + str(e)


# ========== 图片识别 ==========
def analyze_image(image_path, question="请描述这张图片的内容"):
    """用 DeepSeek Vision 分析图片"""
    try:
        with open(image_path, "rb") as f:
            img_data = base64.b64encode(f.read()).decode("utf-8")

        # 获取文件类型
        ext = os.path.splitext(image_path)[1].lower()
        mime_map = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                    ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp"}
        mime = mime_map.get(ext, "image/jpeg")

        payload = {
            "model": MODEL,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": question},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{img_data}"}}
                    ]
                }
            ],
            "max_tokens": 2000
        }

        resp = requests.post(
            API_URL,
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + API_KEY},
            json=payload,
            timeout=30
        )

        if resp.status_code == 200:
            data = resp.json()
            if "choices" in data and data["choices"]:
                return data["choices"][0]["message"]["content"]
            return "AI 无法识别该图片"
        else:
            return f"图片识别失败 ({resp.status_code}): {resp.text[:200]}"
    except Exception as e:
        return f"图片识别出错: {str(e)}"


# ========== 网页解析 ==========
def parse_webpage(url):
    """解析网页内容，提取文本"""
    try:
        from bs4 import BeautifulSoup
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        resp = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
        resp.encoding = resp.apparent_encoding or "utf-8"

        if resp.status_code != 200:
            return f"网页获取失败 (状态码: {resp.status_code})"

        soup = BeautifulSoup(resp.text, "lxml")

        # 移除脚本和样式
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()

        # 提取标题
        title = soup.title.string if soup.title else "无标题"

        # 提取正文
        paragraphs = soup.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "th", "span", "div", "article", "section"])
        texts = []
        seen = set()
        for p in paragraphs:
            text = p.get_text(strip=True)
            if text and len(text) > 10 and text not in seen:
                seen.add(text)
                texts.append(text)
            if len(texts) >= 30:
                break

        content = "\n".join(texts)

        # 截断过长内容
        if len(content) > 5000:
            content = content[:5000] + "\n... (内容已截断)"

        if not content.strip():
            # 尝试提取 body
            body = soup.find("body")
            if body:
                content = body.get_text(strip=True)[:5000]

        return f"【网页标题】{title}\n\n【网页内容】\n{content}"
    except Exception as e:
        return f"网页解析失败: {str(e)}"


# ========== 文档解析 ==========
def read_document(filepath):
    """解析任意类型的文档"""
    ext = os.path.splitext(filepath)[1].lower()
    filename = os.path.basename(filepath)

    try:
        # PDF 文件
        if ext == '.pdf':
            from PyPDF2 import PdfReader
            reader = PdfReader(filepath)
            text_parts = []
            for i, page in enumerate(reader.pages[:50]):
                content = page.extract_text()
                if content:
                    text_parts.append(f"--- 第{i+1}页 ---\n{content}")
            full_text = "\n\n".join(text_parts)
            return f"【文档】{filename} (PDF, {len(reader.pages)}页)\n\n{full_text[:8000]}"

        # Word 文件
        elif ext in ('.docx', '.doc'):
            from docx import Document
            doc = Document(filepath)
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            full_text = "\n".join(paragraphs)

            # 提取表格
            tables_text = []
            for i, table in enumerate(doc.tables):
                rows = []
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    rows.append(" | ".join(cells))
                tables_text.append(f"表格{i+1}:\n" + "\n".join(rows))

            result = f"【文档】{filename} (Word)\n\n{full_text}"
            if tables_text:
                result += "\n\n【表格内容】\n" + "\n\n".join(tables_text)
            return result[:8000]

        # Excel 文件
        elif ext in ('.xlsx', '.xls'):
            from openpyxl import load_workbook
            wb = load_workbook(filepath, data_only=True)
            sheets_text = []
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                rows = []
                for row in ws.iter_rows(max_row=100, values_only=True):
                    cells = [str(c) if c is not None else "" for c in row]
                    if any(cells):
                        rows.append(" | ".join(cells))
                sheets_text.append(f"工作表 [{sheet_name}]:\n" + "\n".join(rows))
            return f"【文档】{filename} (Excel)\n\n" + "\n\n".join(sheets_text)[:8000]

        # PPT 文件
        elif ext in ('.pptx', '.ppt'):
            from pptx import Presentation
            prs = Presentation(filepath)
            slides_text = []
            for i, slide in enumerate(prs.slides):
                texts = []
                for shape in slide.shapes:
                    if hasattr(shape, "text") and shape.text.strip():
                        texts.append(shape.text.strip())
                if texts:
                    slides_text.append(f"幻灯片{i+1}:\n" + "\n".join(texts))
            return f"【文档】{filename} (PPT, {len(prs.slides)}页)\n\n" + "\n\n".join(slides_text)[:8000]

        # CSV 文件
        elif ext == '.csv':
            # 自动检测编码
            with open(filepath, 'rb') as f:
                raw = f.read(10000)
            detected = chardet.detect(raw)
            encoding = detected.get('encoding', 'utf-8')

            with open(filepath, 'r', encoding=encoding, errors='ignore') as f:
                reader = csv.reader(f)
                rows = []
                for i, row in enumerate(reader):
                    rows.append(" | ".join(row))
                    if i >= 100:
                        rows.append("... (已截断，共更多行)")
                        break
            return f"【文档】{filename} (CSV)\n\n" + "\n".join(rows)[:8000]

        # JSON 文件
        elif ext == '.json':
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            formatted = json.dumps(data, ensure_ascii=False, indent=2)
            return f"【文档】{filename} (JSON)\n\n{formatted[:8000]}"

        # 代码和文本文件
        elif ext in ('.txt', '.md', '.py', '.js', '.ts', '.html', '.css', '.java',
                     '.c', '.cpp', '.h', '.go', '.rs', '.rb', '.php', '.sql',
                     '.sh', '.bat', '.ps1', '.xml', '.yaml', '.yml', '.toml',
                     '.ini', '.cfg', '.conf', '.log', '.vue', '.jsx', '.tsx',
                     '.swift', '.kt', '.r', '.m', '.mm'):
            with open(filepath, 'rb') as f:
                raw = f.read(50000)
            detected = chardet.detect(raw)
            encoding = detected.get('encoding', 'utf-8')

            with open(filepath, 'r', encoding=encoding, errors='ignore') as f:
                content = f.read(8000)
            return f"【文件】{filename} ({ext})\n\n{content}"

        else:
            return f"不支持的文件格式: {ext}"

    except Exception as e:
        return f"文档解析失败: {str(e)}"


# ========== 创建代码文件 ==========
def create_code_file(filename, content, directory="."):
    """在本地创建代码文件"""
    try:
        # 安全检查
        base = os.path.abspath(".")
        target_dir = os.path.abspath(os.path.join(base, directory))

        if not target_dir.startswith(base):
            return "安全错误: 不能在项目目录外创建文件"

        os.makedirs(target_dir, exist_ok=True)

        filepath = os.path.join(target_dir, filename)
        if not os.path.abspath(filepath).startswith(base):
            return "安全错误: 路径无效"

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)

        return f"文件创建成功: {filepath}\n大小: {len(content.encode('utf-8'))} 字节\n行数: {len(content.splitlines())}"
    except Exception as e:
        return f"创建失败: {str(e)}"


# ========== 工具函数 ==========
def get_weather(city):
    try:
        resp = requests.get("https://wttr.in/" + city + "?format=j1", headers={"User-Agent": "curl/7.68.0"}, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            c = data["current_condition"][0]
            desc = c.get("lang_zh", [{}])[0].get("value", "") or c.get("weatherDesc", [{}])[0].get("value", "")
            forecasts = data.get("weather", [])
            forecast_lines = []
            for day in forecasts[:3]:
                date = day.get("date", "")
                max_t = day.get("maxtempC", "")
                min_t = day.get("mintempC", "")
                forecast_lines.append(date + ": " + min_t + "~" + max_t + "C")
            return (city + " 实时天气\n天气: " + desc + "\n温度: " + c["temp_C"] + "C (体感" + c["FeelsLikeC"] + "C)\n湿度: " + c["humidity"] + "%\n风速: " + c["windspeedKmph"] + "km/h\n预报:\n" + "\n".join(forecast_lines))
    except:
        pass
    return city + "天气查询失败"


def calculate(expression):
    try:
        if not re.match(r'^[\d\s\+\-\*/\.\(\)]+$', expression):
            return "不允许的字符"
        return str(eval(compile(expression, '<c>', 'eval'), {"__builtins__": {}}, {}))
    except Exception as e:
        return "计算错误: " + str(e)


def search_info(query):
    return web_search(query)


def analyze_url(url):
    """解析网页 URL"""
    return parse_webpage(url)


# ========== 工具 Schema ==========
tool_schemas = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询城市实时天气",
            "parameters": {"type": "object", "properties": {"city": {"type": "string", "description": "城市名"}}, "required": ["city"]}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "calculate",
            "description": "计算数学表达式",
            "parameters": {"type": "object", "properties": {"expression": {"type": "string", "description": "数学表达式"}}, "required": ["expression"]}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_info",
            "description": "联网搜索实时信息",
            "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "搜索关键词"}}, "required": ["query"]}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_url",
            "description": "解析网页内容",
            "parameters": {"type": "object", "properties": {"url": {"type": "string", "description": "URL地址"}}, "required": ["url"]}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_code_file",
            "description": "在本地创建代码文件，当用户要求生成代码文件、创建项目文件时使用",
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string", "description": "文件名，如 app.py, index.html"},
                    "content": {"type": "string", "description": "文件内容"},
                    "directory": {"type": "string", "description": "目录路径，默认当前目录"}
                },
                "required": ["filename", "content"]
            }
        }
    }
]

def call_tool_with_cache(tool_name, params):
    """带缓存的工具调用"""
    # 不缓存的工具
    no_cache_tools = ['create_code_file']
    
    if tool_name not in no_cache_tools:
        # 尝试获取缓存
        cached_result = tool_cache.get(tool_name, params)
        if cached_result is not None:
            print(f"[缓存命中] {tool_name}")
            return cached_result
    
    # 调用工具
    if tool_name in tool_map:
        result = tool_map[tool_name](**params)
        
        # 设置缓存
        if tool_name not in no_cache_tools:
            tool_cache.set(tool_name, params, result)
        
        return result
    return f"未知工具: {tool_name}"

tool_map = {
    "get_weather": get_weather,
    "calculate": calculate,
    "search_info": search_info,
    "analyze_url": analyze_url,
    "create_code_file": create_code_file,
}


# ========== 对话管理 ==========
def save_conversation(sid, conv):
    try:
        filepath = os.path.join(HISTORY_DIR, sid + ".json")
        data = {"id": sid, "title": conv.get("title", "新对话"), "messages": conv["messages"],
                "last_active": conv.get("last_active", time.time()), "created": conv.get("created", time.time())}
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print("[保存] " + filepath)
    except Exception as e:
        print("[保存失败] " + str(e))


def load_conversation(sid):
    try:
        filepath = os.path.join(HISTORY_DIR, sid + ".json")
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
    except:
        pass
    return None


def load_all_conversations():
    convs = []
    try:
        for filename in os.listdir(HISTORY_DIR):
            if filename.endswith(".json"):
                with open(os.path.join(HISTORY_DIR, filename), "r", encoding="utf-8") as f:
                    data = json.load(f)
                    convs.append({"id": data.get("id"), "title": data.get("title", "新对话"),
                                  "last_active": data.get("last_active", 0), "msg_count": len(data.get("messages", [])) - 1})
        convs.sort(key=lambda x: x["last_active"], reverse=True)
    except:
        pass
    return convs


def delete_conversation(sid):
    try:
        filepath = os.path.join(HISTORY_DIR, sid + ".json")
        if os.path.exists(filepath):
            os.remove(filepath)
            return True
    except:
        pass
    return False


def get_conversation(sid):
    with conv_lock:
        if sid in conversations:
            conv = conversations[sid]
            conv["last_active"] = time.time()
            msgs = conv["messages"]
            if len(msgs) > MAX_HISTORY:
                conv["messages"] = [msgs[0]] + msgs[-(MAX_HISTORY - 1):]
            return conv
        saved = load_conversation(sid)
        if saved:
            conv = {"title": saved.get("title", "新对话"), "messages": saved.get("messages", []),
                    "last_active": time.time(), "created": saved.get("created", time.time())}
            conversations[sid] = conv
            return conv
        conv = {
            "title": "新对话",
            "messages": [{"role": "system", "content": "你是DeepCoding AI助手，拥有以下能力:\n1. 联网搜索 - 用户问价格、新闻等用search_info\n2. 天气查询 - 用户问天气用get_weather\n3. 网页解析 - 用户给URL用analyze_url\n4. 数学计算 - 用户要计算用calculate\n5. 文件创建 - 用户要求创建代码文件、生成项目时用create_code_file\n6. 文档识别 - 用户上传文档时，根据文档内容回答\n7. 图片识别 - 用户上传图片时，根据图片内容回答\n规则:\n- 根据工具返回的数据回答，不要修改数据\n- 创建文件时，先确认需求再创建，代码要完整可用\n- 不要添加emoji\n- 回答详细，中文\n- 不要说无法获取信息，你有工具可以用"}],
            "last_active": time.time(), "created": time.time()
        }
        conversations[sid] = conv
        return conv


# ========== 路由 ==========
@app.route('/')
def index():
    if 'user' not in session:
        session['user'] = "用户"
    return render_template('index.html')

@app.route('/login')
def login_page():
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('user', None)
    return redirect('/login')

@app.route('/api/me')
def api_me():
    return jsonify({"ok": 'user' in session, "name": session.get('user', '用户')})

@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.json
    if data and data.get('phone', '').strip() and data.get('pwd', '').strip():
        session['user'] = data['phone']
        return jsonify({"ok": True})
    return jsonify({"ok": False, "err": "手机号和密码不能为空"})

@app.route('/api/send_code', methods=['POST'])
def api_send_code():
    return jsonify({"ok": True, "msg": "验证码已发送"})

@app.route('/api/login_code', methods=['POST'])
def api_login_code():
    data = request.json
    if data and data.get('phone', '').strip() and data.get('code', '').strip():
        session['user'] = data['phone']
        return jsonify({"ok": True})
    return jsonify({"ok": False, "err": "登录失败"})

@app.route('/api/register', methods=['POST'])
def api_register():
    data = request.json
    if data and data.get('phone', '').strip() and data.get('pwd', '').strip():
        session['user'] = data.get('name', '用户').strip() or '用户'
        return jsonify({"ok": True})
    return jsonify({"ok": False, "err": "注册失败"})

@app.route('/api/history')
def api_history():
    return jsonify({"ok": True, "conversations": load_all_conversations()})

@app.route('/api/history/<sid>')
def api_get_history(sid):
    conv = get_conversation(sid)
    msgs = [m for m in conv["messages"] if m.get("role") != "system"]
    return jsonify({"ok": True, "messages": msgs, "title": conv.get("title", "新对话")})

@app.route('/api/history/<sid>', methods=['DELETE'])
def api_delete_history(sid):
    delete_conversation(sid)
    with conv_lock:
        if sid in conversations:
            del conversations[sid]
    return jsonify({"ok": True})

@app.route('/api/context/<sid>')
def api_context(sid):
    """获取对话上下文进度"""
    return jsonify(get_context_status(sid))

@app.route('/api/upload', methods=['POST'])
@limit_if_enabled("20 per minute")
def api_upload():
    try:"""上传文件（图片和文档）"""
    if 'file' not in request.files:
        return jsonify({"ok": False, "err": "没有上传文件"})
    file = request.files['file']
    if not file.filename:
        return jsonify({"ok": False, "err": "文件名为空"})

    ext = os.path.splitext(file.filename)[1].lower()

    # 图片格式
    img_exts = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp'}
    # 文档格式
    doc_exts = {'.pdf', '.docx', '.doc', '.xlsx', '.xls', '.pptx', '.ppt',
                '.csv', '.json', '.txt', '.md', '.py', '.js', '.ts', '.html',
                '.css', '.java', '.c', '.cpp', '.h', '.go', '.rs', '.rb',
                '.php', '.sql', '.sh', '.bat', '.xml', '.yaml', '.yml',
                '.toml', '.ini', '.log', '.vue', '.jsx', '.tsx'}

    if ext not in img_exts and ext not in doc_exts:
        return jsonify({"ok": False, "err": f"不支持的格式: {ext}"})

    filename = f"file_{int(time.time())}_{file.filename}"
    filepath = os.path.join(UPLOAD_DIR, filename)
    file.save(filepath)

    file_type = "image" if ext in img_exts else "document"
    return jsonify({"ok": True, "filepath": filepath, "filename": file.filename, "file_type": file_type, "ext": ext})

@app.route('/api/parse_url', methods=['POST'])
def api_parse_url():
    """解析网页"""
    data = request.json
    url = data.get('url', '').strip() if data else ''
    if not url:
        return jsonify({"ok": False, "err": "URL不能为空"})
    result = parse_webpage(url)
    return jsonify({"ok": True, "content": result})


# ========== 聊天 API ==========
@app.route('/api/chat', methods=['POST'])
@limit_if_enabled("30 per minute")
def api_chat():
    try:
        if not request.is_json:
            return jsonify({"ok": False, "err": "请求格式错误"})
        if not API_KEY:
            return jsonify({"ok": False, "err": "API Key 未配置"})

        data = request.json
        sid = data.get('sid', 'default')
        msg = data.get('msg', '').strip()

        # 上传文件处理（图片和文档）
        image_path = data.get('image_path', '')
        doc_path = data.get('doc_path', '')

        if not msg and not image_path and not doc_path:
            return jsonify({"ok": False, "err": "消息不能为空"})

        conv = get_conversation(sid)
        messages = conv["messages"]

        if image_path and os.path.exists(image_path):
            user_msg = msg if msg else "请描述这张图片的内容"
            image_result = analyze_image(image_path, user_msg)
            messages.append({"role": "user", "content": f"[用户上传了图片]\n问题: {user_msg}\n识别结果: {image_result}"})
            if conv.get("title", "新对话") == "新对话":
                conv["title"] = f"图片: {user_msg[:20]}"

        elif doc_path and os.path.exists(doc_path):
            user_msg = msg if msg else "请分析这个文档的内容"
            doc_content = read_document(doc_path)
            messages.append({"role": "user", "content": f"[用户上传了文档]\n问题: {user_msg}\n文档内容:\n{doc_content}"})
            if conv.get("title", "新对话") == "新对话":
                conv["title"] = f"文档: {os.path.basename(doc_path)[:20]}"

        else:
            messages.append({"role": "user", "content": msg})
            if conv.get("title", "新对话") == "新对话":
                conv["title"] = msg[:30]

        # 工具调用循环
        for round_num in range(10):
            payload = {"model": MODEL, "messages": messages, "tools": tool_schemas, "tool_choice": "auto"}

            resp = requests.post(API_URL, headers={"Content-Type": "application/json", "Authorization": "Bearer " + API_KEY}, json=payload, timeout=REQUEST_TIMEOUT)

            if resp.status_code != 200:
                return jsonify({"ok": False, "err": f"API错误({resp.status_code})"})

            response_data = resp.json()
            if "choices" not in response_data or not response_data["choices"]:
                return jsonify({"ok": False, "err": "API响应异常"})

            msg_response = response_data["choices"][0]["message"]

            if msg_response.get("tool_calls"):
                messages.append(msg_response)
                for tc in msg_response["tool_calls"]:
                    func_name = tc["function"]["name"]
                    if func_name not in tool_map:
                        result = "未知工具"
                    else:
                        try:
                            args = json.loads(tc["function"]["arguments"])
                            print(f"[工具] {func_name}({args})")
                            result = call_tool_with_cache(func_name, args)
                        except Exception as e:
                            result = "错误: " + str(e)
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": str(result)})
                continue

            final = msg_response.get("content", "")
            messages.append(msg_response)
            save_conversation(sid, conv)
            ctx = get_context_status(sid)
            return jsonify({"ok": True, "reply": final, "sid": sid, "title": conv.get("title", "新对话"), "context": ctx})

        return jsonify({"ok": False, "err": "超出最大轮次"})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"ok": False, "err": str(e)})


if __name__ == '__main__':
    print("\n" + "=" * 50)
    print("  DeepCoding AI 助手 v2.0")
    print(f"  API Key: {'已配置' if API_KEY else '未配置'}")
    print(f"  功能: 对话/搜索/图片识别/网页解析/上下文监控")
    print(f"  端口: 5000")
    print("=" * 50 + "\n")
    app.run(debug=False, host='0.0.0.0', port=5000)
