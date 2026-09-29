from flask import Flask, render_template, request, jsonify
import boto3
import json
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

app = Flask(__name__)

# SageMaker endpoint name
ENDPOINT_NAME = 'pizza-delivery-endpoint'

# Create SageMaker runtime client
runtime = boto3.client(
    'sagemaker-runtime',
    region_name=os.getenv('AWS_DEFAULT_REGION'),
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY')
)

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/predict', methods=['POST'])
def predict():
    try:
        data = request.json
        
        # Get input features
        distance = float(data.get('distance', 0))
        num_pizzas = int(data.get('num_pizzas', 1))
        hour = int(data.get('hour', 12))
        traffic = int(data.get('traffic', 5))
        weather = int(data.get('weather', 1))
        
        # Validate inputs
        if distance <= 0 or distance > 20:
            return jsonify({'error': 'Distance must be between 0 and 20 km'}), 400
        if num_pizzas < 1 or num_pizzas > 10:
            return jsonify({'error': 'Number of pizzas must be between 1 and 10'}), 400
        if hour < 0 or hour > 23:
            return jsonify({'error': 'Hour must be between 0 and 23'}), 400
        if traffic < 1 or traffic > 10:
            return jsonify({'error': 'Traffic must be between 1 and 10'}), 400
        if weather not in [1, 2]:
            return jsonify({'error': 'Weather must be 1 (sunny) or 2 (rainy)'}), 400
        
        # Create CSV format for SageMaker
        # Format: distance_km,num_pizzas,hour_of_day,traffic_level,weather
        csv_input = f"{distance},{num_pizzas},{hour},{traffic},{weather}"
        
        print(f"Sending to SageMaker: {csv_input}")
        
        # Call SageMaker endpoint
        response = runtime.invoke_endpoint(
            EndpointName=ENDPOINT_NAME,
            ContentType='text/csv',
            Body=csv_input
        )
        
        # Parse prediction
        result = response['Body'].read().decode('utf-8')
        print(f"SageMaker response: {result}")
        
        predicted_time = float(result.strip())
        

        predicted_time = predicted_time * 15
        
        predicted_time = max(10, min(120, predicted_time))  # Clamp between 10-120 minutes
        
        return jsonify({
            'delivery_time': round(predicted_time, 0),
            'inputs': {
                'distance': distance,
                'num_pizzas': num_pizzas,
                'hour': hour,
                'traffic': traffic,
                'weather': 'Sunny' if weather == 1 else 'Rainy'
            }
        })
    
    except Exception as e:
        import traceback
        error_details = traceback.format_exc()
        print(f"Error: {error_details}")
        return jsonify({'error': str(e)}), 500

@app.route('/health')
def health():
    return jsonify({'status': 'healthy'})

if __name__ == '__main__':
    print("=" * 60)
    print("Pizza Delivery Time Predictor")
    print("=" * 60)
    print(f"SageMaker Endpoint: {ENDPOINT_NAME}")
    print(f"AWS Region: {os.getenv('AWS_DEFAULT_REGION')}")
    print("Business Value: Accurate delivery time predictions!")
    print("=" * 60)
    print("\nOpen your browser: http://localhost:5000")
    print("=" * 60)
    

    import sys
    
    class SuppressWarning:
        def write(self, msg):
            if 'WARNING' not in msg:
                sys.__stderr__.write(msg)
        def flush(self):
            sys.__stderr__.flush()
    
    sys.stderr = SuppressWarning()
    app.run(host='0.0.0.0', port=5000, debug=True)
