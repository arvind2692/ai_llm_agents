
from flask import Flask, render_template, request, jsonify, Response
import boto3
import json
import os

app = Flask(__name__)

# STEP 1: Load AWS credentials from .env file (same as terminal version)
env_path = os.path.join(os.path.dirname(__file__), '.env')
if os.path.exists(env_path):
    for line in open(env_path):
        if '=' in line and not line.startswith('#'):
            k, v = line.strip().split('=', 1)
            os.environ.setdefault(k, v)

# Create AWS Bedrock client
client = boto3.client('bedrock-runtime', region_name=os.environ.get('AWS_DEFAULT_REGION', 'us-west-2'))

# STEP 2: Available AI models (with extra metadata for the web UI)
MODELS = [
    {'id': 'us.amazon.nova-micro-v1:0', 'name': 'Nova Micro', 'provider': 'Amazon', 'tag': 'Fastest', 'color': '#ff9900'},
    {'id': 'us.amazon.nova-pro-v1:0', 'name': 'Nova Pro', 'provider': 'Amazon', 'tag': 'Balanced', 'color': '#ff9900'},
    {'id': 'us.anthropic.claude-haiku-4-5-20251001-v1:0', 'name': 'Claude 4.5 Haiku', 'provider': 'Anthropic', 'tag': 'Fast', 'color': '#d97706'},
    {'id': 'us.anthropic.claude-sonnet-4-5-20250929-v1:0', 'name': 'Claude 4.5 Sonnet', 'provider': 'Anthropic', 'tag': 'Smart', 'color': '#d97706'},
    {'id': 'us.anthropic.claude-opus-4-5-20251101-v1:0', 'name': 'Claude 4.5 Opus', 'provider': 'Anthropic', 'tag': 'Most Powerful', 'color': '#d97706'},
    {'id': 'openai.gpt-oss-120b-1:0', 'name': 'GPT-OSS 120B', 'provider': 'OpenAI', 'tag': 'Large', 'color': '#10a37f'},
    {'id': 'us.deepseek.r1-v1:0', 'name': 'DeepSeek R1', 'provider': 'DeepSeek', 'tag': 'Reasoning', 'color': '#6366f1'},
    {'id': 'us.meta.llama3-3-70b-instruct-v1:0', 'name': 'Llama 3.3 70B', 'provider': 'Meta', 'tag': 'Open Source', 'color': '#0668E1'},
    {'id': 'mistral.mistral-large-2407-v1:0', 'name': 'Mistral Large', 'provider': 'Mistral AI', 'tag': 'European', 'color': '#ff7000'},
]


# STEP 3: Home page route (serves the chat UI)
@app.route('/')
def index():
    """Renders the main chat page with model list"""
    return render_template('index.html', models=MODELS)


# STEP 4: Chat API endpoint (handles AI requests from browser)
@app.route('/api/chat', methods=['POST'])
def chat_stream():
    
    #Receives chat message from browser, calls Bedrock, streams response back.
    
    # Get data from browser
    data = request.json
    model_id = data.get('model')
    
    # Convert browser history format to Bedrock format
    messages = []
    for m in data.get('history', []):
        messages.append({'role': m['role'], 'content': [{'text': m['content']}]})
    
    # Generator function: streams response to browser piece-by-piece
    def generate():
        try:
            # Call Bedrock API with streaming
            resp = client.converse_stream(
                modelId=model_id,
                messages=messages,  # Full conversation history
                inferenceConfig={
                    'maxTokens': 2048,    # Max response length
                    'temperature': 0.7    # Creativity level
                }
            )
            
            # Loop through streaming events (same as terminal version)
            for event in resp['stream']:
                
                # Event 1: Text chunk from AI
                if 'contentBlockDelta' in event:
                    text = event['contentBlockDelta']['delta'].get('text', '')
                    if text:
                        # Send text to browser in SSE format
                        # SSE = Server-Sent Events (how browsers receive real-time streams)
                        yield f"data: {json.dumps({'t': text})}\n\n"
                
                # Event 2: Token usage metadata
                elif 'metadata' in event:
                    u = event['metadata'].get('usage', {})
                    # Send completion signal with token stats
                    yield f"data: {json.dumps({'done': True, 'in': u.get('inputTokens', 0), 'out': u.get('outputTokens', 0)})}\n\n"
        
        except Exception as e:
            # If API fails, send error to browser
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
    
    # Return streaming response (mimetype tells browser to expect a stream)
    return Response(generate(), mimetype='text/event-stream')


# STEP 5: Start the Flask web server
if __name__ == '__main__':
    print("Bedrock Chat running on http://localhost:5000")
    app.run(host='0.0.0.0', port=5000)  # Listen on all network interfaces

