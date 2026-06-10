from flask import Flask, request, jsonify, render_template
import requests
import json

app = Flask(__name__)
app.secret_key = 'deepcoding_secret_key'

# OpenAI API配置
OPENAI_API_KEY = "你的OpenAI API密钥"
OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"
CODEX_MODEL = "gpt-4o"  # GPT-4o 可以处理代码任务

conversations = {}

def get_conversation(sid):
    if not sid or sid not in conversations:
        conversations[sid] = [{
            "role": "system", 
            "content": "你是一个精通编程的AI助手。你可以编写、解释和调试代码。使用专业的编程知识来回答问题。"
        }]
    return conversations[sid]

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/chat', methods=['POST'])
def api_chat():
    try:
        if not request.is_json:
            return jsonify({"ok": False, "err": "请求格式错误"})
        
        data = request.json
        sid = data.get('sid', 'default')
        msg = data.get('msg', '')
        
        if not msg:
            return jsonify({"ok": False, "err": "消息不能为空"})
        
        messages = get_conversation(sid)
        messages.append({"role": "user", "content": msg})
        
        payload = {
            "model": CODEX_MODEL,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": 2000
        }
        
        response = requests.post(
            OPENAI_API_URL,
            headers={
                'Content-Type': 'application/json',
                'Authorization': 'Bearer ' + OPENAI_API_KEY
            },
            json=payload
        )
        
        response_data = response.json()
        
        if 'choices' not in response_data or not response_data['choices']:
            return jsonify({"ok": False, "err": "API响应错误: " + str(response_data.get('error', {}).get('message', '未知错误'))})
        
        final = response_data['choices'][0]['message'].get('content', '')
        messages.append({"role": "assistant", "content": final})
        
        return jsonify({"ok": True, "reply": final})
    
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({"ok": False, "err": str(e)})

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)