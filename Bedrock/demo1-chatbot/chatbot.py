import boto3, os

for line in open(os.path.join(os.path.dirname(__file__), '.env')):
    if '=' in line and not line.startswith('#'):
        k, v = line.strip().split('=', 1)
        os.environ.setdefault(k, v)

client = boto3.client('bedrock-runtime', region_name=os.environ.get('AWS_DEFAULT_REGION', 'us-west-2'))

MODELS = {
    '1': ('us.amazon.nova-micro-v1:0', 'Amazon Nova Micro (fastest)'),
    '2': ('us.amazon.nova-pro-v1:0', 'Amazon Nova Pro'),
    '3': ('us.anthropic.claude-haiku-4-5-20251001-v1:0', 'Claude 4.5 Haiku'),
    '4': ('us.anthropic.claude-sonnet-4-5-20250929-v1:0', 'Claude 4.5 Sonnet'),
    '5': ('us.anthropic.claude-opus-4-5-20251101-v1:0', 'Claude 4.5 Opus (most powerful)'),
    '6': ('openai.gpt-oss-120b-1:0', 'OpenAI GPT-OSS 120B'),
    '7': ('us.deepseek.r1-v1:0', 'DeepSeek R1 (reasoning)'),
    '8': ('us.meta.llama3-3-70b-instruct-v1:0', 'Meta Llama 3.3 70B'),
    '9': ('mistral.mistral-large-2407-v1:0', 'Mistral Large'),
}


def chat(history, model_id):
    chunks = []
    for event in client.converse_stream(
        modelId=model_id, messages=history,
        inferenceConfig={'maxTokens': 2048, 'temperature': 0.7}
    )['stream']:
        if 'contentBlockDelta' in event:
            text = event['contentBlockDelta']['delta'].get('text', '')
            print(text, end='', flush=True)
            chunks.append(text)
        elif 'metadata' in event:
            u = event['metadata'].get('usage', {})
            print(f"\n  [{u.get('inputTokens', 0)} in / {u.get('outputTokens', 0)} out tokens]")
    return ''.join(chunks)


print("=" * 60)
print("  AWS Bedrock AI Chatbot")
print("=" * 60)
for k, (_, name) in MODELS.items():
    print(f"  {k}. {name}")

choice = input("\nSelect model [1]: ").strip() or '1'
model_id, model_name = MODELS.get(choice, MODELS['1'])
print(f"\nUsing: {model_name}")
print("Commands: 'quit' to exit, 'clear' to reset, 'model' to switch\n" + "-" * 60)

history = []
while True:
    try:
        msg = input("\nYou: ").strip()
    except (KeyboardInterrupt, EOFError):
        break

    if not msg:
        continue
    if msg == 'quit':
        break
    if msg == 'clear':
        history = []
        print("Cleared.")
        continue
    if msg == 'model':
        for k, (_, name) in MODELS.items():
            print(f"  {k}. {name}")
        choice = input("Select [1]: ").strip() or '1'
        model_id, model_name = MODELS.get(choice, MODELS['1'])
        print(f"Switched to: {model_name}")
        continue

    history.append({'role': 'user', 'content': [{'text': msg}]})
    print(f"\n{model_name}: ", end='', flush=True)
    try:
        reply = chat(history, model_id)
        history.append({'role': 'assistant', 'content': [{'text': reply}]})
    except Exception as e:
        print(f"\nError: {e}")
        history.pop()
